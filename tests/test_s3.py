"""Loopback S3 over TLS, independent temporary GPG homes and a synthetic database."""

import base64
import contextlib
import hashlib
import io
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError
from moto.moto_server.werkzeug_app import create_backend_app
from werkzeug.serving import WSGIRequestHandler, make_server
from werkzeug.wrappers import Request, Response

from server import archive, backup_watch, s3store
from server.accounts import bootstrap, session
from server.backup import restore
from server.core import init, transaction


class Quiet(WSGIRequestHandler):
    def log(self, *args, **kwargs):
        pass


def strict_puts(app):
    """Check the actual TLS request before Moto handles conditional writes."""

    def handle(environ, start_response):
        req = Request(environ)
        if req.method == "PUT" and req.path.endswith(".gpg"):
            body = req.get_data()
            checksum = hashlib.md5(body, usedforsecurity=False).digest()
            if req.headers.get("Content-MD5") != base64.b64encode(checksum).decode():
                error = Response(
                    "<Error><Code>BadDigest</Code></Error>",
                    status=400,
                    content_type="application/xml",
                )
                return error(environ, start_response)
            if req.headers.get("If-None-Match") != "*":
                return Response(status=403)(environ, start_response)
            environ["wsgi.input"] = io.BytesIO(body)
        return app(environ, start_response)

    return handle


def call(*args, home=None):
    return subprocess.run(
        args,
        capture_output=True,
        check=True,
        env={**os.environ, "GNUPGHOME": str(home)} if home else None,
    ).stdout


class S3(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = p = Path(tmp.name)
        self.recovery = p / "offline"
        self.recovery.mkdir(mode=0o700)
        call(
            "gpg",
            "--batch",
            "--passphrase",
            "",
            "--quick-generate-key",
            "Offline Restore Test",
            "rsa2048",
            "encr",
            "1d",
            home=self.recovery,
        )
        fp = next(
            line.split(":")[9]
            for line in call(
                "gpg", "--batch", "--list-keys", "--with-colons", home=self.recovery
            )
            .decode()
            .splitlines()
            if line.startswith("fpr:")
        )
        self.public = p / "public.asc"
        self.public.write_bytes(
            call("gpg", "--armor", "--export", fp, home=self.recovery)
        )
        cert, key = p / "cert", p / "local-tls"
        call(
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        )
        server = make_server(
            "127.0.0.1",
            0,
            strict_puts(create_backend_app("s3")),
            ssl_context=(str(cert), str(key)),
            request_handler=Quiet,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (p / "sdk").write_text("[profile local-test]\nregion=us-east-1\n")
        env = patch.dict(
            os.environ,
            AWS_CONFIG_FILE=str(p / "sdk"),
            AWS_SHARED_CREDENTIALS_FILE=str(p / "no-credentials"),
            AWS_PROFILE="local-test",
            AWS_DEFAULT_PROFILE="local-test",
            URUSOV_DB=str(p / "source.db"),
            URUSOV_RECIPIENT=fp,
            URUSOV_S3_ENDPOINT=f"https://127.0.0.1:{server.server_port}",
            URUSOV_S3_BUCKET="test-" + secrets.token_hex(8),
            URUSOV_S3_PREFIX="isolated/",
            URUSOV_S3_REGION="us-east-1",
            URUSOV_S3_STYLE="path",
            AWS_CA_BUNDLE=str(cert),
            AWS_EC2_METADATA_DISABLED="true",
            GNUPGHOME=str(p / "empty"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.config = s3store.settings()
        self.creds = p / "temporary"
        self.creds.write_text(secrets.token_hex(10) + "\n" + secrets.token_hex(25))
        self.client = s3store.connect_s3(self.config, self.creds)
        self.bucket = self.config["bucket"]
        self.client.create_bucket(Bucket=self.bucket)
        self.staging = p / "outbox"
        self.staging.mkdir()
        self.state = p / "state"
        self.state.mkdir()

    def test_full_cycle(self):
        init()
        with transaction() as db:
            bootstrap(db, "isolated", secrets.token_urlsafe(24))
            user = db.execute("SELECT id FROM users").fetchone()[0]
            session(db, user, 100)
            db.execute("INSERT INTO records VALUES('probe','batch','{}')")
            db.execute(
                "INSERT INTO photos VALUES('file','probe',?)", (b"isolated-photo",)
            )
        challenge = self.folder / "request"
        challenge.write_text(secrets.token_hex(16))
        archive.stage(self.staging, challenge, self.public)
        with patch("server.archive.notify") as notify:
            receipt = archive.publish(
                self.staging, self.state, self.client, self.config, 1
            )
            notify.assert_called_once_with("limit")
        self.assertEqual(receipt["challenge"], challenge.read_text())
        self.assertEqual(receipt["objects"], 1)
        self.assertEqual(
            s3store.from_name(receipt["name"])["sha256"], receipt["sha256"]
        )
        self.assertEqual(receipt["size"], receipt["bytes"])
        self.assertFalse(receipt["trial"])
        name = self.config["prefix"] + receipt["name"]
        with self.assertRaises(ClientError) as exists:
            self.client.put_object(
                Bucket=self.bucket,
                Key=name,
                Body=b"collision",
                ContentMD5=base64.b64encode(
                    hashlib.md5(b"collision", usedforsecurity=False).digest()
                ).decode(),
                IfNoneMatch="*",
            )
        self.assertEqual(
            exists.exception.response["ResponseMetadata"]["HTTPStatusCode"], 412
        )
        copy = self.folder / receipt["name"]
        archive.run(
            [
                "download",
                str(self.creds),
                str(self.state / "last.json"),
                str(self.folder),
            ]
        )
        self.assertEqual(
            copy.read_bytes(), (self.staging / "snapshot.gpg").read_bytes()
        )
        self.assertNotIn(b"isolated-photo", copy.read_bytes())
        self.assertNotIn(b"SQLite format", copy.read_bytes())
        dest = self.folder / "recovered.sqlite3"
        with self.assertRaises(subprocess.CalledProcessError):
            restore(copy, dest)
        self.assertFalse(dest.exists())
        with patch.dict(os.environ, GNUPGHOME=str(self.recovery)):
            restore(copy, dest)
            with self.assertRaises(ValueError):
                restore(copy, dest)
        with contextlib.closing(sqlite3.connect(dest)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT id FROM users").fetchall(), [(user,)])
            self.assertEqual(db.execute("SELECT * FROM sessions").fetchall(), [])
            self.assertEqual(
                db.execute("SELECT data FROM photos").fetchall(), [(b"isolated-photo",)]
            )
        self.assertEqual(receipt, json.loads((self.state / "last.json").read_text()))
        # Probe uses a new file regardless of the database configured above.
        probe = archive.trial(self.state, self.client, self.config, 10**9, self.public)
        self.assertTrue(probe["trial"])
        self.assertIsNone(archive.watch_status(self.state)["daily"])
        self.assertEqual(probe["objects"], 2)
        self.assertEqual(receipt, json.loads((self.state / "last.json").read_text()))
        downloaded = s3store.download(self.client, self.config, probe, self.folder)
        with patch.dict(os.environ, GNUPGHOME=str(self.recovery)):
            restored = self.folder / "test.db"
            restore(downloaded, restored)
        with contextlib.closing(sqlite3.connect(restored)) as db:
            self.assertEqual(
                db.execute("SELECT login FROM users").fetchall(), [("recovery-check",)]
            )
            self.assertEqual(db.execute("SELECT * FROM photos").fetchall(), [])

    def test_bad_digest_cannot_approve_either_trial_put(self):
        for fail_at in (1, 2):
            calls = 0

            def damage(params, **kwargs):
                nonlocal calls
                calls += 1
                if calls == fail_at:
                    if fail_at == 1:
                        params.pop("ContentMD5")
                    else:
                        params["ContentMD5"] = base64.b64encode(bytes(16)).decode()

            events = self.client.meta.events
            event = "before-parameter-build.s3.PutObject"
            events.register(event, damage)
            try:
                with self.assertRaises(ClientError) as error:
                    archive.trial(
                        self.state, self.client, self.config, 10**9, self.public
                    )
            finally:
                events.unregister(event, damage)
            self.assertEqual(calls, fail_at)
            self.assertEqual(error.exception.response["Error"]["Code"], "BadDigest")
            self.assertEqual(list(self.state.iterdir()), [])
            self.assertEqual(
                s3store.inventory(self.client, self.config)["objects"], fail_at - 1
            )

    def test_multiple_chunks_and_changed_staging_file(self):
        body = secrets.token_bytes(2 * s3store.CHUNK + 7)
        path = self.staging / "snapshot.gpg"
        path.write_bytes(body)
        expected = len(body), hashlib.sha256(body).hexdigest()
        receipt = s3store.upload(self.client, self.config, path, expected)
        self.assertEqual(receipt["sha256"], expected[1])
        with path.open("r+b") as stream:
            stream.seek(-1, os.SEEK_END)
            stream.write(bytes([body[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "staged file changed"):
            s3store.upload(self.client, self.config, path, expected)
        self.assertEqual(s3store.inventory(self.client, self.config)["objects"], 1)

    def test_external_daily_read_and_offline_restore_evidence(self):
        init()
        with transaction() as db:
            bootstrap(db, "isolated", secrets.token_urlsafe(24))
        archive.stage(self.staging, self.folder / "none", self.public)
        with (
            patch.dict(os.environ, URUSOV_WATCH_MAIL="1"),
            patch.object(archive, "notify") as mail,
        ):
            result = archive.publish(
                self.staging, self.state, self.client, self.config, 10**9
            )
        daily = archive.watch_status(self.state)["daily"]
        mail.assert_called_once_with("probe", daily["probe"])
        self.assertNotIn("recipient", daily)
        checked = backup_watch.verify_daily(
            self.client, self.config, daily, None, result["scope"], int(time.time())
        )
        self.assertEqual(checked["name"], result["name"])
        copy = s3store.download(self.client, self.config, result, self.folder)
        dest = self.folder / "isolated.sqlite3"
        proof = self.folder / "proof.json"
        args = [
            "drill",
            str(self.state / "daily.json"),
            str(copy),
            str(dest),
            str(proof),
        ]
        with self.assertRaises(subprocess.CalledProcessError):
            archive.run(args)
        self.assertFalse(proof.exists())
        with patch.dict(os.environ, GNUPGHOME=str(self.recovery)):
            archive.run(args)
            with self.assertRaises(ValueError):
                archive.run(args)
        doc = json.loads(proof.read_bytes())
        self.assertTrue(doc["restored"])
        self.assertEqual(doc["name"], result["name"])
        self.assertEqual(doc["scope"], result["scope"])
        self.assertTrue(dest.is_file())

    def test_observer_counts_live_versions_and_unfinished_uploads(self):
        bucket = self.bucket
        self.client.put_bucket_versioning(
            Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
        )
        for value in (b"old", b"data"):
            self.client.put_object(Bucket=bucket, Key="elsewhere/key", Body=value)
        upload = self.client.create_multipart_upload(Bucket=bucket, Key="upload")[
            "UploadId"
        ]
        self.client.upload_part(
            Bucket=bucket, Key="upload", PartNumber=1, UploadId=upload, Body=b"hold"
        )
        metrics = s3store.bucket_usage(self.client, bucket)
        self.assertEqual(
            (
                metrics["current"],
                metrics["previous"],
                metrics["pending"],
                metrics["total"],
            ),
            (4, 3, 4, 11),
        )

    def test_failed_readback(self):
        with patch.object(
            self.client,
            "get_object",
            return_value={"ContentLength": 3, "Body": io.BytesIO(b"bad")},
        ):
            with self.assertRaises(ValueError):
                archive.trial(self.state, self.client, self.config, 10**6, self.public)
        self.assertFalse((self.state / "trial.json").exists())
        with (
            patch.dict(os.environ, URUSOV_RECIPIENT="0" * 40),
            self.assertRaises(ValueError),
        ):
            archive.trial(self.state, self.client, self.config, 10**6, self.public)
        self.assertEqual(s3store.inventory(self.client, self.config)["objects"], 1)


class Transport(unittest.TestCase):
    def test_require_operator_approval(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=tmp),
        ):
            p = Path(tmp)
            (p / "backup.env").write_text("destination")
            (p / "recipient.asc").write_text("public")
            (p / "approval").write_bytes(
                subprocess.check_output(
                    ["sha256sum", "backup.env", "recipient.asc"], cwd=tmp
                )
            )
            (p / "backup.env").rename(p / "settings")
            (p / "recipient.asc").rename(p / "recipient")
            archive.check_approval()
            (p / "settings").write_text("replacement")
            with self.assertRaises(ValueError):
                archive.check_approval()

    def test_upload_error_does_not_log_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            marker = secrets.token_urlsafe(16)
            (p / "s3").write_text(marker)
            # Even a malformed credential must not produce a traceback.
            env = dict(
                os.environ,
                CREDENTIALS_DIRECTORY=tmp,
                URUSOV_S3_BUCKET="private-test",
                URUSOV_S3_ENDPOINT="https://invalid.invalid",
                URUSOV_S3_REGION="test",
                URUSOV_S3_STYLE="path",
                URUSOV_S3_PREFIX="tmp/",
            )
            result = subprocess.run(
                [sys.executable, "-m", "server.backup", "trial"],
                capture_output=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(marker.encode(), result.stderr + result.stdout)
            self.assertNotIn(b"Traceback", result.stderr)

    def test_protocol(self):
        for url in (
            "http://example.test",
            "https://user:pass@example.test",
            "https://example.test/?query",
        ):
            with self.assertRaises(ValueError):
                s3store.validate_endpoint(url)

    def test_pagination(self):
        client = Mock()
        client.get_paginator.return_value.paginate.return_value = [
            {"Contents": [{"Size": 30}]},
            {"Contents": [{"Size": 20}]},
        ]
        self.assertEqual(
            s3store.inventory(client, dict(bucket="bucket", prefix="folder/")),
            dict(bytes=50, objects=2),
        )

    def test_same_size_corruption(self):
        client = Mock()
        client.get_object.return_value = {
            "ContentLength": 3,
            "Body": io.BytesIO(b"bad"),
        }
        with self.assertRaises(ValueError):
            s3store.get_verified(
                client, "bucket", "key", s3store.digest(io.BytesIO(b"abc"))
            )

    def test_alert(self):
        with patch("server.archive.smtplib.SMTP") as smtp:
            archive.run(["alert"])
            call = smtp.return_value.__enter__.return_value.sendmail.call_args
            self.assertIn("failed", call.args[-1])
