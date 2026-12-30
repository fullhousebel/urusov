"""Private temporary SQLite, disposable credentials and zero external connections."""

import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from starlette.testclient import TestClient

from server import accounts, core, documents, mirror_data, web
from server.core import Problem, Work, database, transaction
from server.mirror_store import Mirror
from tests import test_live, test_market_sync
from tests.legal_fixture import accept, bundle, choice
from tests.sync_fixture import accept_job

ORIGIN = "https://mirror.invalid"


def approve(db, lead):
    documents.publish(db, bundle())
    current = documents.current(db, lead)
    documents.record(
        Work(db, lead),
        {k: choice(current[k], v) for k, v in documents.REQUIRED.items()},
    )


def fingerprint():
    with transaction(False) as db:
        return accounts.digest("\n".join(db.iterdump()))


class OneWay(test_live.Base):
    receive = test_live.Stock.receive
    offer = test_live.Stock.offer

    def setUp(self):
        super().setUp()
        self.a = self.member()
        self.b = self.member()
        self.marker = secrets.token_urlsafe(27)
        self.position = self.receive(
            20, item=dict(sku=self.marker, model=self.marker, size="42")
        )
        self.job = self.call(
            "shipment",
            self.a,
            shop=self.a,
            market=test_live.O,
            mode="fbo",
            destination=self.marker,
            lines=[dict(position=self.position, qty=3)],
        )
        key = self.offer(self.position, 4)
        self.call("decide", self.b, key=key, decision="accept")
        with transaction() as db:
            approve(db, self.lead)
            self.password_hash = db.execute(
                "SELECT password FROM users WHERE role='lead'"
            ).fetchone()[0]
            self.source_session = accounts.session(db, self.lead, int(time.time()))
            self.seller_session = accounts.session(db, self.a, int(time.time()))
            db.execute(
                "UPDATE users SET profile=?",
                (core.dump({"phone": self.marker, "email": self.marker}),),
            )
            db.execute(
                "INSERT INTO avatars VALUES(?,?)", (self.lead, self.marker.encode())
            )
            w = Work(db, self.lead)
            batch = w.get("batch", w.get("position", self.position)["batch"])
            batch["history"][0]["note"] = self.marker
            batch["lines"][0]["extra"] = self.marker
            batch["photos"] = [core.uid()]
            db.execute(
                "INSERT INTO photos VALUES(?,?,?)",
                (batch["photos"][0], batch["id"], self.marker.encode()),
            )
            w.new("message", author=self.a, body=self.marker, channel=test_live.O)
            w.new(
                "market_coverage",
                scope={
                    "shop": self.a,
                    "seller": self.marker,
                    "market": test_live.O,
                    "mode": "fbs",
                    "warehouse": 777,
                },
                problems={},
            )
            w.save("sample", None, None, None)
        self.src = database()
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Mirror(self.root, ORIGIN)
        self.raw = mirror_data.export(self.src)
        self.gen = accounts.digest(self.raw)
        self.store.replace(self.raw, self.gen, "empty", bundle())
        self.app = web.make_app(self.store)
        self.c = self.client()

    def client(self):
        return TestClient(
            self.app,
            base_url=ORIGIN,
            headers={
                "origin": ORIGIN,
                "x-urusov": "1",
                "x-urusov-build": web.entry_metadata(self.store)[0],
            },
        )

    def ticket(self):
        return mirror_data.authorize(self.src, "chief", self.secret, self.gen)

    def signin(self):
        code, ticket = self.ticket()
        self.store.grant(ticket)
        result = self.c.post("/api/login", json=dict(code=code))
        self.assertEqual(result.status_code, 200)
        self.assertIn("__Host-urusov-mirror=", result.headers["set-cookie"])
        self.assertIn("Secure", result.headers["set-cookie"])
        self.assertIn("pending", self.c.get("/api/state").json())
        accept(self.c)
        return code

    def test_projection_and_no_writeback(self):
        for value in (
            self.marker,
            self.password_hash,
            self.source_session,
            self.seller_session,
            self.secret,
            self.lead,
            self.a,
            self.position,
            self.job,
        ):
            self.assertNotIn(value.encode(), self.raw)
            self.assertNotIn(value.encode(), self.store.path.read_bytes())
        with self.store.transaction() as db:
            for table in (
                "avatars",
                "photos",
                "sessions",
                "decisions",
                "shop_bindings",
                "journal",
                "failures",
            ):
                self.assertEqual(
                    db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0
                )
        with (
            mirror_data.source(self.src) as db,
            self.assertRaises(sqlite3.OperationalError),
        ):
            db.execute("DELETE FROM users")
        before = fingerprint()
        code = self.signin()
        state = self.c.get("/api/state").json()
        self.assertEqual(sum(p["physical"] for p in state["positions"]), 20)
        self.assertEqual(sorted(p["physical"] for p in state["positions"]), [4, 16])
        self.assertEqual(state["jobs"][0]["lines"][0]["qty"], 3)

        def change(op, **values):
            result = self.c.post(
                "/api/" + op, json=values, headers={"idempotency-key": core.uid()}
            )
            self.assertEqual(result.status_code, 200, result.text)
            return result.json()

        change("progress", key=state["jobs"][0]["id"], step="next", expected="pending")
        key = change(
            "intake",
            owner=state["jobs"][0]["shop"],
            date="2026-12-01",
            lines=[dict(test_live.ITEM, pieces=5)],
        )["id"]
        change("advance", key=key, step="receive", actual=[5])
        new = secrets.token_urlsafe(18)
        change("credentials", currentPassword=code, password=new, repeat=new)
        changed = self.c.get("/api/state").json()
        self.assertEqual(changed["jobs"][0]["state"], "confirmed")
        self.assertEqual(sum(p["physical"] for p in changed["positions"]), 25)
        self.assertEqual(fingerprint(), before)
        self.assertEqual(self.view()["jobs"][0]["state"], "pending")
        with (
            patch.dict(os.environ, URUSOV_DB=str(self.store.path)),
            self.assertRaises(RuntimeError),
        ):
            core.connect()

    def test_no_password_login_foreign_session_or_ticket_replay(self):
        self.assertEqual(
            self.c.get(
                "/api/state", headers={"cookie": "__Host-urusov=" + self.source_session}
            ).status_code,
            401,
        )
        self.assertEqual(
            self.c.post(
                "/api/login", json={"login": "chief", "password": self.secret}
            ).status_code,
            401,
        )
        with self.assertRaises(Problem):
            mirror_data.authorize(
                self.src, "chief", secrets.token_urlsafe(18), self.gen
            )
        with self.store.transaction(True) as db:
            for role in ("seller", "owner", "approve", "dispatch"):
                key = core.uid()
                db.execute(
                    "INSERT INTO users(id,role,login,password,profile,shops,flags,temporary) VALUES(?,?,?,'!','{}','{}','[]',0)",
                    (key, role, key),
                )
                token = accounts.session(db, key, int(time.time()))
                # These sessions are tested after the transaction commits.
                setattr(self, role, token)
        for role in ("seller", "owner", "approve", "dispatch"):
            self.assertEqual(
                self.c.get(
                    "/api/state",
                    headers={"cookie": "__Host-urusov-mirror=" + getattr(self, role)},
                ).status_code,
                401,
            )
        code, ticket = self.ticket()
        self.store.grant(ticket)

        def use_once(_):
            with self.client() as c:
                return c.post("/api/login", json=dict(code=code)).status_code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(use_once, range(2))), [200, 401])
        with self.assertRaises(Problem):
            self.store.grant(ticket)

    def test_atomic_refresh_and_expiry(self):
        self.signin()
        capture = self.store.info()[1]
        with patch("time.time", return_value=capture + 60):
            raw = mirror_data.export(self.src)
            gen = accounts.digest(raw)
            for data, checksum, expected in [
                (raw, self.gen, self.gen),
                (raw, gen, "empty"),
                (self.raw, self.gen, self.gen),
            ]:
                with self.assertRaises(Problem):
                    self.store.replace(data, checksum, expected, bundle())
            with (
                patch("server.mirror_store.os.replace", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                self.store.replace(raw, gen, self.gen, bundle())
            self.assertEqual(self.store.info()[0], self.gen)
            self.assertEqual(self.c.get("/api/state").status_code, 200)
            self.store.replace(raw, gen, self.gen, bundle())
            self.assertEqual(self.c.get("/api/state").status_code, 401)
            self.assertEqual(self.c.post("/api/login", json={}).status_code, 409)
            with self.assertRaises(Problem):
                self.store.grant(self.ticket()[1])
            fresh = self.client()
            code, ticket = mirror_data.authorize(self.src, "chief", self.secret, gen)
            self.store.grant(ticket)
            self.assertEqual(
                fresh.post("/api/login", json=dict(code=code)).status_code, 200
            )
            self.c.cookies = fresh.cookies
            self.assertEqual(self.c.get("/api/state").status_code, 409)
            self.assertEqual(fresh.get("/api/state").status_code, 200)
            stage = self.root / "stage-abcd0123"
            stage.mkdir()
            (stage / "candidate").write_bytes(self.raw)
            (stage / "candidate-journal").touch()
            self.store.purge()
            self.assertFalse(stage.exists())
            self.assertTrue(self.store.path.exists())
        with patch("time.time", return_value=capture + 60 + mirror_data.LIFETIME):
            self.assertEqual(self.c.get("/api/state").status_code, 503)
            self.store.purge()
            self.assertFalse(self.store.path.exists())

    def test_grant_expiry_and_limit(self):
        code, ticket = self.ticket()
        self.store.grant(ticket)
        with patch("time.time", return_value=ticket["issued"] + mirror_data.GRANT_TTL):
            self.assertEqual(
                self.c.post("/api/login", json=dict(code=code)).status_code, 401
            )
        for _ in range(5):
            self.assertEqual(
                self.c.post("/api/login", json=dict(code="x")).status_code, 401
            )
        self.assertEqual(
            self.c.post("/api/login", json=dict(code=code)).status_code, 401
        )

    def test_reject_foreign_schema_even_at_supported_version(self):
        with transaction() as db:
            db.execute("CREATE VIEW unexpected AS SELECT login FROM users")
        with self.assertRaises(Problem):
            mirror_data.export(self.src)
        with self.assertRaises(Problem):
            self.ticket()

    def test_unsupported_record_or_broken_lot_blocks_refresh(self):
        with transaction() as db:
            w = Work(db, self.lead)
            w.new("unreviewed", secret=self.marker)
            w.save("test", None, None, None)
        with self.assertRaises(Problem):
            mirror_data.export(self.src)
        packet = json.loads(self.raw)
        packet["captured"] += 1
        next(r for kind, r in packet["records"] if kind == "position")["physical"] = -1
        bad = core.dump(packet).encode()
        with (
            patch("time.time", return_value=packet["captured"]),
            self.assertRaises(Problem),
        ):
            self.store.replace(bad, accounts.digest(bad), self.gen, bundle())
        self.assertEqual(self.store.info()[0], self.gen)

    def test_refuse_network_and_unsafe_environment(self):
        for name in (
            "https://ffurusov.ru",
            "https://test.ffurusov.ru",
            "http://mirror.invalid",
        ):
            with self.assertRaises(Problem):
                Mirror(self.root, name)
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                """
import sys,socket
from server import mirror
from server.contracts import Problem
try: mirror.isolated()
except Problem: pass
else: raise AssertionError
for fn in (lambda:socket.getaddrinfo("blocked.invalid",443),lambda:socket.socket().connect(("127.0.0.1",1))):
    try: fn()
    except PermissionError: continue
    raise AssertionError
""",
            ],
            env={"URUSOV_DB": "forbidden"},
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_shipment_charge_and_history(self):
        self.call("tariff", service="unit", price=500)
        self.call("tariff", service="box", price=100)
        self.assertEqual(accept_job(self.job), "accepted")
        stamp = self.store.info()[1] + 10
        with patch("time.time", return_value=stamp):
            raw = mirror_data.export(self.src)
            self.store.replace(raw, accounts.digest(raw), self.gen, bundle())
        with patch("time.time", return_value=stamp), self.store.transaction() as db:
            report = web.views.snapshot(Work(db, self.store.metadata(db)["lead"]))
            self.assertEqual(report["shipped"], 3)
            self.assertEqual(report["shipments"][0]["invoice"]["total"], 1600)


class Transfer(unittest.TestCase):
    def test_only_the_expected_issuer_and_recipient(self):
        from server import mirror_transport as transport
        from tests.test_s3 import call

        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "s", Path(tmp) / "d"
            for root in (src, dst):
                (root / "keys").mkdir(mode=0o700, parents=True)
            for root, other, name, kind in (
                (src, dst, "sender", "sign"),
                (dst, src, "receiver", "encr"),
            ):
                args = ["gpg", "--batch", "--homedir", str(root / "keys")]
                call(
                    *args,
                    "--passphrase",
                    "",
                    "--quick-generate-key",
                    "Synthetic " + name,
                    "rsa2048",
                    kind,
                    "1d",
                )
                fp = next(
                    line.split(":")[9]
                    for line in call(*args, "--with-colons", "--list-secret-keys")
                    .decode()
                    .splitlines()
                    if line.startswith("fpr:")
                )
                (root / name).write_text(fp)
                (other / name).write_text(fp)
                public = call(*args, "--export", fp)
                subprocess.run(
                    ["gpg", "--homedir", str(other / "keys"), "--batch", "--import"],
                    input=public,
                    capture_output=True,
                    check=True,
                )
            with patch.object(transport, "CONFIG", src):
                data = secrets.token_urlsafe(36).encode()
                cipher = transport.seal(b"snapshot", data)
                self.assertNotIn(data, cipher)
                with self.assertRaises(subprocess.CalledProcessError):
                    transport.unseal(b"snapshot", cipher, 1000)
            with patch.object(transport, "CONFIG", dst):
                self.assertEqual(transport.unseal(b"snapshot", cipher, 1000), data)
                with self.assertRaises(Problem):
                    transport.unseal(b"admission", cipher, 1000)
                with self.assertRaises((Problem, subprocess.CalledProcessError)):
                    transport.unseal(b"snapshot", cipher[:-5], 1000)
                (dst / "sender").write_text("0" * 40)
                with self.assertRaises(Problem):
                    transport.unseal(b"snapshot", cipher, 1000)


class MirrorFBS(test_market_sync.MarketCase):
    def test_api_receipt_without_external_identifiers(self):
        self.discovery()
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        raw = mirror_data.export(database())
        self.assertNotIn(b"100-20-1", raw)
        store = Mirror(self.enterContext(TemporaryDirectory()), ORIGIN)
        store.replace(raw, accounts.digest(raw), "empty", bundle())
        with store.transaction() as db:
            report = web.views.snapshot(Work(db, store.metadata(db)["lead"]))
            self.assertEqual(report["shipped"], 6)
            self.assertEqual(report["shipments"][0]["invoice"]["total"], 18000)
            self.assertEqual(sum(p["physical"] for p in report["positions"]), 194)
