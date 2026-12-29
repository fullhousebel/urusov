"""Off-host backup observer. Only the dedicated observer runs this module."""

import fcntl
import http.client
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from email.parser import BytesHeaderParser
from pathlib import Path
from urllib.parse import urlsplit

from . import archive, s3store

HOUR = 3600
DAY = 24 * HOUR
MAX_AGE = 26 * HOUR
MAX_DRILL = 30 * DAY
MAIL_GRACE = 15 * 60
ROOT = Path("/etc/urusov-watch")
STATE = Path("/var/lib/urusov-watch")
MAIL = Path("/var/lib/urusov-watch-mail")


def check(ok):
    if not ok:
        raise ValueError("unverified evidence")


def valid_time(value, now):
    check(type(value) is int and 0 < value <= now)
    return value


def remote():
    # The pinned SSH account can only print the fixed status document.
    reply = subprocess.run(
        [
            "/usr/bin/ssh",
            "-F",
            str(ROOT / "ssh.conf"),
            "-i",
            str(archive.credential("ssh")),
            "-T",
            "-oBatchMode=yes",
            "-oIdentitiesOnly=yes",
            "-oStrictHostKeyChecking=yes",
            "-oForwardAgent=no",
            "-oClearAllForwardings=yes",
            "backup-status",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        check=True,
    )
    check(len(reply.stdout) <= 4096)
    return json.loads(reply.stdout)


def delivered(reason, probe):
    # A successful local SMTP handoff is not a delivery receipt.
    check(re.fullmatch("[a-f0-9]{24}", probe))
    subject = f"URUSOV backup {reason} {probe}"
    for directory in ("new", "cur"):
        for path in (MAIL / directory).iterdir():
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as stream:
                msg = BytesHeaderParser().parsebytes(stream.read(16384))
            if " ".join(msg.get("Subject", "").split()) == subject:
                return True
    return False


def send(event):
    # A separate notification gateway, unrelated to the VPS and its mail.
    url, bearer = archive.credential("notify").read_text().splitlines()
    dest = urlsplit(url)
    check(
        dest.scheme == "https"
        and dest.hostname
        and dest.username is None
        and not dest.query
        and not dest.fragment
        and bearer.strip() == bearer
        and bearer
    )
    conn = http.client.HTTPSConnection(dest.hostname, dest.port, timeout=10)
    try:
        conn.request(
            "POST",
            dest.path or "/",
            json.dumps(event),
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + bearer,
                "Idempotency-Key": event["id"],
            },
        )
        response = conn.getresponse()
        check(
            response.status == 200
            and json.loads(response.read(4096)) == {"delivered": event["id"]}
        )
    finally:
        conn.close()


def evidence(name, scope, now):
    doc = json.loads((ROOT / name).read_bytes())
    check(doc["scope"] == scope)
    valid_time(doc["at"], now)
    return doc


def verify_daily(client, config, daily, previous, scope, now):
    check(daily["scope"] == scope)
    receipt = s3store.from_name(daily["name"])
    started = valid_time(daily["started"], now)
    verified = valid_time(daily["verified"], now)
    stamp = datetime.strptime(receipt["name"].split("-")[1], "%Y%m%dT%H%M%SZ")
    check(started <= stamp.replace(tzinfo=timezone.utc).timestamp() <= verified)
    key = config["prefix"] + receipt["name"]
    head = client.head_object(Bucket=config["bucket"], Key=key)
    modified = int(head["LastModified"].timestamp())
    check(
        started - 300 <= modified <= verified + 300
        and head["ContentLength"] == receipt["size"]
    )
    identity = [receipt["name"], modified, head.get("VersionId"), head.get("ETag")]
    if previous:
        check(started >= previous["started"] and verified >= previous["verified"])
        if receipt["name"] == previous["name"]:
            check(
                previous["identity"] == identity
                and started == previous["started"]
                and verified == previous["verified"]
            )
            return previous
    s3store.get_verified(
        client, config["bucket"], key, (receipt["size"], receipt["sha256"])
    )
    return dict(**receipt, identity=identity, started=started, verified=verified)


def inspect(state, client, config, scope, now, limit):
    issues = set()
    metrics = {}
    daily = failure = None
    try:
        status = remote()
        daily, failure = status["daily"], status["failure"]
        if not daily:
            issues.add("daily_missing")
        if failure:
            valid_time(failure["at"], now)
            if (
                not daily
                or failure["at"] >= daily["started"]
                or failure["probe"] != state.get("failure")
            ):
                issues.add("backup_failed")
            check(re.fullmatch("[a-f0-9]{24}", failure["probe"]))
            state["failure"] = failure["probe"]
    except Exception:
        issues.add("vps_unreachable")

    # A later verified end-to-end probe can close a prior mail outage.
    for reason, message, stamp in (
        ("probe", daily, "verified"),
        ("error", failure, "at"),
    ):
        if not message:
            continue
        try:
            if (
                reason == "error"
                and daily
                and daily["verified"] > message["at"]
                and state.get("probe")
                and state["probe"] == daily["probe"]
            ):
                continue
            token = message["probe"]
            check(re.fullmatch("[a-f0-9]{24}", token))
            if state.get(reason) != token:
                if delivered(reason, token):
                    state[reason] = token
                elif now - valid_time(message[stamp], now) >= MAIL_GRACE or {
                    "mail_missing",
                    "mail_unverified",
                }.intersection(state.get("issues", [])):
                    issues.add("mail_missing")
        except Exception:
            issues.add("mail_unverified")

    # A dead VPS must not also blind us to loss of its last known object.
    if daily or state.get("last"):
        try:
            candidate = daily or dict(state["last"], scope=scope)
            state["last"] = verify_daily(
                client, config, candidate, state.get("last"), scope, now
            )
        except Exception:
            issues.add("daily_unverified")
    last = state.get("last")
    if last:
        metrics["snapshot_age"] = now - last["started"]
    if not last or not 0 <= metrics["snapshot_age"] < MAX_AGE:
        issues.add("daily_overdue")

    try:
        drill = evidence("drill.json", scope, now)
        check(drill["restored"] is True)
        s3store.from_name(drill["name"])
        stamp = datetime.strptime(drill["name"].split("-")[1], "%Y%m%dT%H%M%SZ")
        check(stamp.replace(tzinfo=timezone.utc).timestamp() <= drill["at"])
        metrics["drill_age"] = now - drill["at"]
        if metrics["drill_age"] >= MAX_DRILL:
            issues.add("drill_overdue")
    except Exception:
        issues.add("drill_unverified")

    try:
        metrics.update(s3store.bucket_usage(client, config["bucket"]))
        if metrics["total"] >= limit:
            issues.add("capacity")
    except Exception:
        issues.add("inventory_incomplete")
    try:
        bill = evidence("billing.json", scope, now)
        check(
            now - bill["at"] < MAX_AGE
            and type(bill["bytes"]) is int
            and bill["bytes"] >= 0
        )
        metrics["provider"] = bill["bytes"]
        if bill["bytes"] >= limit:
            issues.add("capacity")
        if "total" in metrics:
            metrics["difference"] = bill["bytes"] - metrics["total"]
            if metrics["difference"]:
                issues.add("provider_difference")
    except Exception:
        issues.add("billing_unverified")
    return sorted(issues), metrics


def publish(folder, state, now, issues, metrics):
    # Save the transition before sending. A retry after a lost reply uses
    # the same ID. Do not lose the incident if it clears during the outage.
    path = folder / "watch.json"
    previous = state.get("issues")
    queue = state.setdefault("pending", [])
    if previous != issues or (not queue and now - state.get("confirmed", 0) >= DAY):
        kind = "alert" if issues else ("recovered" if previous else "heartbeat")
        queue.append(
            dict(
                id=secrets.token_hex(16),
                kind=kind,
                at=now,
                issues=issues,
                metrics=metrics,
            )
        )
    state.update(issues=issues, metrics=metrics, checked=now)
    archive.atomic(path, state)
    while queue:
        try:
            send(queue[0])
        except Exception:
            state.setdefault("delivery_failed_since", now)
            archive.atomic(path, state)
            raise
        queue.pop(0)
        state.pop("delivery_failed_since", None)
        state["confirmed"] = now
        archive.atomic(path, state)


def cycle(folder, now):
    path = folder / "watch.json"
    state = json.loads(path.read_bytes()) if path.exists() else {}
    try:
        config = s3store.settings()
        scope = archive.scope_id(config, os.environ["URUSOV_RECIPIENT"])
        if state.get("scope") != scope:
            state = dict(scope=scope, pending=state.get("pending", []))
        limit = int(os.environ["URUSOV_WARN_BYTES"])
        check(limit > 0)
        client = s3store.connect_s3(config, archive.credential("reader"))
        issues, metrics = inspect(state, client, config, scope, now, limit)
    except (Exception, WatchTimeout):
        issues, metrics = ["monitor_failed"], {}
    finally:
        signal.alarm(0)
    publish(folder, state, now, issues, metrics)
    print(json.dumps(dict(issues=issues, metrics=metrics)), flush=True)


class WatchTimeout(BaseException):
    """Escape SDK retries and leave time for the independent notification."""


def deadline(*_):
    raise WatchTimeout()


def main():
    os.umask(0o077)
    if sys.argv[1:] == ["scope"]:
        print(archive.scope_id(s3store.settings(), os.environ["URUSOV_RECIPIENT"]))
        return
    check(not sys.argv[1:])
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        signal.signal(signal.SIGALRM, deadline)
        signal.alarm(420)
        cycle(STATE, int(time.time()))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(
            "Backup observer failed. Check observer state and notification delivery."
        )
