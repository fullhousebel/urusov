"""Off-host observer tests. No server, mailbox, notification URL or live credentials."""

import hashlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from server import archive, s3store
from server import backup_watch as watch

NOW = 1770000000
TOKEN = "a" * 24
SCOPE = "1" * 64
DATA = b"synthetic ciphertext"
CONFIG = {"bucket": "private-test", "prefix": "test/"}


def name(stamp):
    day = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"urusov-{day}-{TOKEN}-{len(DATA)}-{hashlib.sha256(DATA).hexdigest()}.gpg"


class Observer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for sub in ("new", "cur"):
            (self.root / sub).mkdir()
        self.enterContext(patch.multiple(watch, ROOT=self.root, MAIL=self.root))
        self.vps = self.enterContext(patch.object(watch, "remote"))
        self.send_real = watch.send
        self.sender = self.enterContext(patch.object(watch, "send"))
        self.s3 = Mock(spec=["get_object", "head_object", "get_paginator"])
        self.inventory = self.enterContext(
            patch.object(s3store, "bucket_usage", return_value=dict(total=100))
        )
        self.last = NOW - 60
        self.backup(self.last)
        self.proof(NOW - 3600)
        self.bill(NOW)
        self.state = {}

    def backup(self, stamp):
        self.daily = dict(
            scope=SCOPE,
            started=stamp,
            verified=stamp + 5,
            name=name(stamp),
            probe=TOKEN,
        )
        self.vps.side_effect = None
        self.vps.return_value = dict(daily=self.daily, failure=None)
        self.s3.head_object.return_value = dict(
            LastModified=datetime.fromtimestamp(stamp, timezone.utc),
            ContentLength=len(DATA),
        )
        self.s3.get_object.side_effect = lambda **kw: dict(
            Body=io.BytesIO(DATA), ContentLength=len(DATA)
        )
        (self.root / "cur" / "probe").write_text(
            f"Subject: URUSOV backup probe {TOKEN}\n\n"
        )

    def proof(self, t):
        archive.atomic(
            self.root / "drill.json",
            dict(at=t, scope=SCOPE, restored=True, name=name(t - 1)),
        )

    def bill(self, t, n=100):
        archive.atomic(self.root / "billing.json", dict(at=t, scope=SCOPE, bytes=n))

    def observe(self, t=NOW):
        issues, metrics = watch.inspect(self.state, self.s3, CONFIG, SCOPE, t, 200)
        watch.publish(self.root, self.state, t, issues, metrics)
        return issues

    def test_dead_vps_replay_and_recovery(self):
        self.assertEqual(self.observe(), [])
        self.observe()
        self.s3.get_object.assert_called_once()
        self.vps.side_effect = TimeoutError("secret")
        self.assertEqual(
            self.observe(self.last + watch.MAX_AGE - 1), ["vps_unreachable"]
        )
        self.assertEqual(
            self.observe(self.last + watch.MAX_AGE),
            ["daily_overdue", "vps_unreachable"],
        )
        self.assertEqual(self.state["last"]["started"], self.last)
        self.backup(self.last + watch.MAX_AGE)
        self.assertEqual(self.observe(self.last + watch.MAX_AGE + 10), [])
        self.assertEqual(
            [c.args[0]["kind"] for c in self.sender.call_args_list],
            ["heartbeat", "alert", "alert", "recovered"],
        )
        for sensitive in (TOKEN, "private-test", "secret", DATA.decode(), SCOPE):
            self.assertNotIn(sensitive, str(self.sender.call_args_list))

    def test_off_host_inspection_survives_failure_of_both_vps_and_storage(self):
        self.assertEqual(self.observe(), [])
        self.vps.side_effect = TimeoutError()
        self.s3.head_object.side_effect = PermissionError()
        self.assertEqual(self.observe(), ["daily_unverified", "vps_unreachable"])
        self.assertEqual(self.state["last"]["started"], self.last)

    def test_stale_backup_even_with_live_machine(self):
        self.assertEqual(self.observe(self.last + watch.MAX_AGE), ["daily_overdue"])
        self.daily.update(verified=self.last + watch.MAX_AGE)
        self.assertIn("daily_unverified", self.observe(self.last + watch.MAX_AGE))
        self.assertIn("daily_overdue", self.state["issues"])

    def test_early_failure_and_mail_outage(self):
        self.vps.return_value["failure"] = dict(at=NOW - 1, probe="b" * 24)
        self.assertEqual(self.observe(), ["backup_failed"])
        self.assertEqual(
            self.observe(NOW + watch.MAIL_GRACE), ["backup_failed", "mail_missing"]
        )
        self.backup(NOW + watch.HOUR)
        self.vps.return_value["failure"] = dict(at=NOW - 1, probe="b" * 24)
        self.daily["probe"] = "c" * 24
        self.assertEqual(self.observe(NOW + 2 * watch.HOUR), ["mail_missing"])
        (self.root / "new" / "later").write_text(
            "Subject: URUSOV backup probe " + "c" * 24 + "\n\n"
        )
        self.assertEqual(self.observe(NOW + 2 * watch.HOUR), [])
        self.assertEqual(self.sender.call_args.args[0]["kind"], "recovered")

    def test_failure_written_before_smtp_error(self):
        with (
            patch.object(archive, "STATE", self.root),
            patch.object(archive, "notify", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            archive.run(["alert", "urusov-snapshot.service"])
        self.assertIsNotNone(archive.watch_status(self.root)["failure"])

    def test_capacity_provider_difference_gap_and_clear(self):
        self.inventory.return_value = dict(
            total=201, current=10, previous=90, pending=101
        )
        self.assertEqual(self.observe(), ["capacity", "provider_difference"])
        self.bill(NOW, 201)
        self.assertEqual(self.observe(), ["capacity"])
        self.inventory.side_effect = PermissionError()
        self.assertEqual(self.observe(), ["capacity", "inventory_incomplete"])
        self.inventory.side_effect = None
        self.inventory.return_value = dict(total=100)
        self.bill(NOW - watch.MAX_AGE)
        self.assertEqual(self.observe(), ["billing_unverified"])
        self.bill(NOW)
        self.assertEqual(self.observe(), [])
        self.assertEqual(self.sender.call_args.args[0]["kind"], "recovered")

    def test_wrong_recipient_scope_unknown_age_and_future_evidence(self):
        self.daily["scope"] = "2" * 64
        self.proof(NOW - watch.MAX_DRILL)
        self.assertEqual(
            self.observe(), ["daily_overdue", "daily_unverified", "drill_overdue"]
        )
        self.s3.get_object.assert_not_called()
        self.proof(NOW + 1)
        self.bill(NOW + 1)
        self.assertIn("drill_unverified", self.observe())
        self.assertIn("billing_unverified", self.state["issues"])
        (self.root / "drill.json").write_text("{}")
        self.assertIn("drill_unverified", self.observe())

    def test_readback_corruption_old_object_and_bad_receipt(self):
        self.s3.get_object.side_effect = lambda **kw: dict(
            Body=io.BytesIO(b"x" * len(DATA)), ContentLength=len(DATA)
        )
        self.assertIn("daily_unverified", self.observe())
        self.assertNotIn("last", self.state)
        self.backup(self.last)
        self.assertEqual(self.observe(), [])
        self.backup(self.last - 3600)
        self.assertIn("daily_unverified", self.observe())
        self.assertEqual(self.state["last"]["started"], self.last)
        self.daily["name"] = "../outside"
        self.assertIn("daily_unverified", self.observe())

    def test_failed_delivery_durable_retry_and_recovery_in_order(self):
        self.sender.side_effect = OSError("sensitive")
        self.vps.side_effect = OSError()
        with self.assertRaises(OSError):
            self.observe()
        self.state = json.loads((self.root / "watch.json").read_bytes())
        self.assertNotIn("confirmed", self.state)
        self.assertEqual(self.state["delivery_failed_since"], NOW)
        first = self.state["pending"][0]["id"]
        self.sender.side_effect = None
        self.backup(self.last)
        self.observe()
        sent = [c.args[0] for c in self.sender.call_args_list]
        self.assertEqual([e["kind"] for e in sent], ["alert", "alert", "recovered"])
        self.assertEqual(sent[1]["id"], first)
        self.assertFalse(self.state["pending"])

    def test_cycle_recovers_after_reader_failure_without_leaking_details(self):
        scope = archive.scope_id(CONFIG, "test")
        with (
            patch.dict(
                os.environ,
                URUSOV_WARN_BYTES="200",
                URUSOV_RECIPIENT="test",
                CREDENTIALS_DIRECTORY=str(self.root),
            ),
            patch.object(s3store, "settings", return_value=CONFIG),
            patch.object(s3store, "connect_s3", return_value=self.s3) as connect,
            patch.object(watch, "inspect") as inspect,
            patch("builtins.print"),
        ):
            inspect.return_value = ([], {})
            watch.cycle(self.root, NOW)
            self.assertEqual(
                json.loads((self.root / "watch.json").read_bytes())["scope"], scope
            )
            connect.side_effect = PermissionError("never log")
            watch.cycle(self.root, NOW + 1)
            self.assertEqual(
                self.sender.call_args.args[0]["issues"], ["monitor_failed"]
            )
            connect.side_effect = None
            watch.cycle(self.root, NOW + 2)
            self.assertEqual(self.sender.call_args.args[0]["kind"], "recovered")
            self.assertNotIn("never log", str(self.sender.call_args_list))

    def test_next_message_does_not_close_missing_mail_until_delivered(self):
        (self.root / "cur" / "probe").write_text("wrong")
        self.assertEqual(self.observe(NOW + watch.HOUR), ["mail_missing"])
        self.backup(NOW + watch.HOUR - 5)
        self.daily["probe"] = "f" * 24
        self.assertEqual(self.observe(NOW + watch.HOUR), ["mail_missing"])
        (self.root / "cur" / "probe").write_text(
            "Subject: URUSOV backup probe " + "f" * 24 + "\n"
        )
        self.assertEqual(self.observe(NOW + watch.HOUR), [])

    def test_cannot_use_preupdate_or_trial_as_daily_result(self):
        archive.atomic(
            self.root / "daily.json", dict(self.daily, trial=False, challenge="release")
        )
        with self.assertRaises(ValueError):
            archive.watch_status(self.root)
        archive.atomic(
            self.root / "daily.json", dict(self.daily, trial=True, challenge="daily")
        )
        with self.assertRaises(ValueError):
            archive.watch_status(self.root)

    def test_gateway_requires_explicit_ack_no_redirect(self):
        event = dict(id="id", kind="alert")
        (self.root / "notify").write_text("https://notify.invalid/push\nsynthetic")
        with (
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(self.root)),
            patch.object(watch.http.client, "HTTPSConnection") as https,
        ):
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"delivered":"wrong"}'
            with self.assertRaises(ValueError):
                self.send_real(event)
            response.read.return_value = b'{"delivered":"id"}'
            response.status = 302
            with self.assertRaises(ValueError):
                self.send_real(event)
            response.status = 200
            self.send_real(event)
            self.assertEqual(https.call_count, 3)


class Listing(unittest.TestCase):
    def test_paged_versions_markers_and_parts(self):
        client = Mock(spec=["get_paginator"])
        pages = dict(
            list_objects_v2=[dict(Contents=[dict(Size=1)])],
            list_object_versions=[
                dict(
                    IsTruncated=True,
                    NextKeyMarker="a",
                    NextVersionIdMarker="2",
                    Versions=[dict(Size=1, IsLatest=True)],
                ),
                dict(
                    IsTruncated=False,
                    Versions=[dict(Size=3, IsLatest=False)],
                    DeleteMarkers=[dict(Key="я")],
                ),
            ],
            list_multipart_uploads=[
                dict(
                    IsTruncated=True,
                    NextKeyMarker="x",
                    NextUploadIdMarker="a",
                    Uploads=[dict(Key="x", UploadId="a")],
                ),
                dict(IsTruncated=False, Uploads=[dict(Key="x", UploadId="b")]),
            ],
            list_parts=[
                dict(IsTruncated=True, NextPartNumberMarker=1, Parts=[dict(Size=5)]),
                dict(IsTruncated=False, Parts=[dict(Size=4)]),
            ],
        )
        client.get_paginator.side_effect = lambda op: Mock(
            paginate=Mock(return_value=pages[op])
        )
        usage = s3store.bucket_usage(client, "test")
        self.assertEqual(
            usage,
            dict(
                objects=1,
                current=1,
                previous=3,
                versions=1,
                markers=1,
                marker_bytes=2,
                uploads=2,
                parts=4,
                pending=18,
                total=24,
            ),
        )
        pages["list_parts"].pop()
        with self.assertRaises(ValueError):
            s3store.bucket_usage(client, "test")
        pages["list_object_versions"][0].pop("NextKeyMarker")
        with self.assertRaises(ValueError):
            s3store.bucket_usage(client, "test")
