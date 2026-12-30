"""Private S3 transport. No ACL, delete, presigning, or ambient credentials."""

import base64
import hashlib
import logging
import os
import re
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from .core import uid

CHUNK = 1024**2
# Single atomic conditional PUT. Never silently fall back to an unconditional write.
MAX_BYTES = 5_000_000_000
NAME = re.compile(r"urusov-\d{8}T\d{6}Z-[a-f0-9]{24}-(\d{1,10})-([a-f0-9]{64})\.gpg")
PREFIX = re.compile(r"(?:[a-zA-Z0-9_-]+/)+")


def digest(stream, output=None, limit=MAX_BYTES, *, transport_md5=None):
    h = hashlib.sha256()
    size = 0
    while part := stream.read(CHUNK):
        size += len(part)
        if size > limit:
            raise ValueError("object size")
        h.update(part)
        if transport_md5 is not None:
            transport_md5.update(part)
        if output is not None:
            output.write(part)
    if not size:
        raise ValueError("empty")
    return size, h.hexdigest()


def validate_endpoint(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or u.query
        or u.fragment
        or u.path not in ("", "/")
    ):
        raise ValueError("HTTPS origin required")


def connect_s3(settings, credentials=None):
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    validate_endpoint(settings["endpoint"])
    access = secret = None
    if credentials is not None:
        access, secret = credentials.read_text().splitlines()
        if not access.strip() or not secret.strip():
            raise ValueError("missing credentials")
    # Avoid per-host SDK debug/error logs, including signed requests.
    for logger in ("boto3", "botocore", "urllib3"):
        logging.getLogger(logger).setLevel(logging.CRITICAL + 1)
    cfg = Config(
        signature_version="s3v4" if credentials is not None else UNSIGNED,
        s3={"addressing_style": settings["style"]},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        connect_timeout=8,
        read_timeout=60,
        retries={"mode": "standard", "total_max_attempts": 4},
        ignore_configured_endpoint_urls=True,
    )
    return boto3.session.Session().client(
        "s3",
        endpoint_url=settings["endpoint"],
        region_name=settings["region"],
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        config=cfg,
    )


def settings():
    env = os.environ
    params = dict(
        endpoint=env["URUSOV_S3_ENDPOINT"],
        bucket=env["URUSOV_S3_BUCKET"],
        region=env["URUSOV_S3_REGION"],
        prefix=env["URUSOV_S3_PREFIX"],
        style=env["URUSOV_S3_STYLE"],
    )
    validate_endpoint(params["endpoint"])
    if (
        not PREFIX.fullmatch(params["prefix"])
        or len(params["prefix"]) > 512
        or params["style"] not in ("path", "virtual")
        or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", params["bucket"])
        or not re.fullmatch(r"[a-zA-Z0-9_-]+", params["region"])
    ):
        raise ValueError("configuration")
    return params


def get_verified(client, bucket, key, expected, output=None):
    """Retry broken streams as a whole; never trust ETag or caller-supplied metadata."""
    for attempt in range(3):
        try:
            if output is not None:
                output.seek(0)
                output.truncate()
            obj = client.get_object(Bucket=bucket, Key=key)
            with closing(obj["Body"]) as body:
                if (
                    obj["ContentLength"] != expected[0]
                    or digest(body, output, expected[0]) != expected
                ):
                    raise ValueError("checksum")
            return
        except ValueError:
            raise
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def _put_encrypted(client, bucket, key, path, expected):
    # Yandex default Object Lock requires Content-MD5. SHA-256 remains the
    # receipt and readback check. Compute both on the same encrypted stream.
    checksum = hashlib.md5(usedforsecurity=False)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        if digest(stream, transport_md5=checksum) != expected:
            raise ValueError("staged file changed")
        stream.seek(0)
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=stream,
            ContentLength=expected[0],
            ContentMD5=base64.b64encode(checksum.digest()).decode("ascii"),
            ContentType="application/octet-stream",
            IfNoneMatch="*",
        )


def check_trial(client, config, path, receipt):
    """Probe only the freshly generated synthetic object, never an old backup."""
    from botocore.exceptions import ClientError

    key = config["prefix"] + receipt["name"]
    # Reachable anonymous downloads and unconditional overwrites are unsafe.
    try:
        response = connect_s3(config).get_object(Bucket=config["bucket"], Key=key)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] not in (401, 403, 404):
            raise
    else:
        response["Body"].close()
        raise ValueError("public read")
    try:
        _put_encrypted(
            client, config["bucket"], key, path, (receipt["size"], receipt["sha256"])
        )
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
    else:
        raise ValueError("conditional writes unsupported")


def inventory(client, config):
    count = total = 0
    pages = client.get_paginator("list_objects_v2").paginate(
        Bucket=config["bucket"], Prefix=config["prefix"]
    )
    for page in pages:
        if page.get("IsTruncated") and not page.get("NextContinuationToken"):
            raise ValueError("incomplete listing")
        for entry in page.get("Contents", []):
            total += entry["Size"]
            count += 1
    return dict(objects=count, bytes=total)


def upload(client, config, path, expected):
    bucket = config["bucket"]
    name = (
        time.strftime("urusov-%Y%m%dT%H%M%SZ-", time.gmtime())
        + uid()
        + f"-{expected[0]}-{expected[1]}.gpg"
    )
    key = config["prefix"] + name
    _put_encrypted(client, bucket, key, path, expected)
    get_verified(client, bucket, key, expected)
    usage = inventory(client, config)
    if usage["bytes"] < expected[0] or not usage["objects"]:
        raise ValueError("missing usage")
    return dict(name=name, size=expected[0], sha256=expected[1], **usage)


def from_name(name):
    match = NAME.fullmatch(name)
    if not match or not 0 < int(match[1]) <= MAX_BYTES:
        raise ValueError("invalid object name")
    return dict(name=name, size=int(match[1]), sha256=match[2])


def download(client, config, receipt, folder):
    name = receipt["name"]
    if not from_name(name).items() <= receipt.items():
        raise ValueError("invalid receipt")
    dest = Path(folder) / name
    with dest.open("xb") as f:
        try:
            get_verified(
                client,
                config["bucket"],
                config["prefix"] + name,
                (receipt["size"], receipt["sha256"]),
                f,
            )
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
    return dest


def _pages(client, operation, marker, **args):
    """Missing/unfinished pages cannot be interpreted as zero billable bytes."""
    more = True
    seen = set()
    for page in client.get_paginator(operation).paginate(**args):
        if not more or type(page.get("IsTruncated")) is not bool:
            raise ValueError("incomplete listing")
        more = page["IsTruncated"]
        if more:
            cursor = tuple(page.get(k) for k in marker)
            if not cursor[0] or cursor in seen:
                raise ValueError("invalid cursor")
            seen.add(cursor)
        yield page
    if more:
        raise ValueError("incomplete listing")


def bucket_usage(client, bucket):
    """Observer only. A dedicated bucket, all prefixes, no writes or ACL changes."""

    def size(row):
        n = row["Size"]
        if type(n) is not int or n < 0:
            raise ValueError("bad size")
        return n

    current = previous = markers = marker_bytes = 0
    pending = uploads = parts = objects = versions = 0
    for page in _pages(
        client,
        "list_object_versions",
        ("NextKeyMarker", "NextVersionIdMarker"),
        Bucket=bucket,
    ):
        for row in page.get("Versions", []):
            if type(row.get("IsLatest")) is not bool:
                raise ValueError("bad version")
            if row["IsLatest"]:
                current += size(row)
                objects += 1
            else:
                previous += size(row)
                versions += 1
        for row in page.get("DeleteMarkers", []):
            markers += 1
            marker_bytes += len(row["Key"].encode("utf-8"))
    # Catch providers which return an empty or partial versions response.
    if inventory(client, dict(bucket=bucket, prefix="")) != dict(
        objects=objects, bytes=current
    ):
        raise ValueError("inconsistent listings")

    for page in _pages(
        client,
        "list_multipart_uploads",
        ("NextKeyMarker", "NextUploadIdMarker"),
        Bucket=bucket,
    ):
        for upload in page.get("Uploads", []):
            uploads += 1
            for batch in _pages(
                client,
                "list_parts",
                ("NextPartNumberMarker",),
                Bucket=bucket,
                Key=upload["Key"],
                UploadId=upload["UploadId"],
            ):
                for part in batch.get("Parts", []):
                    parts += 1
                    pending += size(part)

    return dict(
        objects=objects,
        current=current,
        versions=versions,
        previous=previous,
        markers=markers,
        marker_bytes=marker_bytes,
        uploads=uploads,
        parts=parts,
        pending=pending,
        total=current + previous + pending + marker_bytes,
    )
