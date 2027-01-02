"""Offline release rehearsal. Run explicitly from a full clone, never during deployment."""

import io
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

LIVE_CABINET = "a8de4d1a7f684cd59f3e360b3c98dd1feb3f35a3"
BASE = "6425312299a405f8bd0408b914d07660866f0f61"
OLD_FBS = "ebd68b782c8fd3378d2c1b57d6ef8f95309dcb20"
VISUAL = "e1886db35a9aaf76068416d7ee2a36ac6047963d"
PREVIOUS = "0a83343a03d8e2be71b90affa126e13f3c417a68"
ORIGIN = "https://warehouse.invalid"
TABLES = ("users", "records", "journal", "photos")


def legacy_run(revision):
    # Executed in a separate interpreter against the exact archived revision.
    from PIL import Image

    from server import accounts, core
    from tests.test_live import client

    assert Path(core.__file__).resolve().parent == Path.cwd() / "server"
    passwords = json.load(sys.stdin)
    a, b = client(), client()

    def post(c, method, **body):
        response = c.post(
            "/api/" + method, json=body, headers={"idempotency-key": core.uid()}
        )
        assert response.status_code == 200, (method, response.status_code)
        return response.json()

    def activate(c, login, secret, shops):
        post(c, "login", login=login, password=secret)
        post(
            c,
            "setup",
            name="Тест",
            surname="Миграция",
            phone="+70000000000",
            shops=shops,
            password=passwords[login],
            consent=accounts.policy()[1],
        )

    if revision == LIVE_CABINET:
        from server import documents
        from tests.legal_fixture import accept, bundle

        core.init()
        start = secrets.token_urlsafe(24)
        with core.transaction() as db:
            accounts.bootstrap(db, "issued-chief", start)
            documents.publish(db, bundle())
        post(a, "login", login="issued-chief", password=start)
        accept(a)
        post(
            a,
            "setup",
            surname="Демидов",
            name="Артём",
            phone="+70000000007",
            login="chief01",
            password=passwords["chief01"],
            repeat=passwords["chief01"],
        )
        seller = post(a, "invite", role="seller", markets=["Ozon", "Wildberries"])
        post(b, "login", login=seller["login"], password=seller["temporary"])
        accept(b)
        post(
            b,
            "setup",
            surname="Иванова",
            name="Дарья",
            phone="+70000000006",
            login="Seller01",
            password=passwords["Seller01"],
            repeat=passwords["Seller01"],
        )
        post(a, "access", target=seller["id"], enabled=True, flags=["distribute"])
        batch = post(
            a,
            "intake",
            owner=seller["id"],
            date="2027-01-02",
            lines=[dict(model="Миграция", sku="CT-01", pieces=60, boxes=5)],
        )["id"]
        post(a, "advance", step="receive", key=batch, actual=[60])
        return
    if revision == PREVIOUS:
        core.init()
    if revision == BASE:
        core.init()
        first = secrets.token_urlsafe(24)
        with core.transaction() as db:
            accounts.bootstrap(db, "old", first)
        activate(a, "old", first, {})
        shops = {"Ozon": "Склад A", "Wildberries": "Склад Б"}
        seller = post(a, "invite", login="shop", role="seller", shops=shops)
        activate(b, "shop", seller["temporary"], shops)
        post(
            a, "access", target=seller["id"], enabled=True, flags=["cost", "distribute"]
        )
        other = post(a, "invite", login="off", role="owner", shops={})
        post(a, "access", target=other["id"], enabled=False, flags=[])
        batch = post(
            b,
            "intake",
            owner=seller["id"],
            date="2026-12-25",
            lines=[dict(model="Проверка", sku="old-1", pieces=30, boxes=2)],
        )["id"]
        raw = io.BytesIO()
        Image.new("RGB", (4, 3)).save(raw, "PNG")
        assert a.post("/api/photo/" + batch, content=raw.getvalue()).status_code == 200
        post(a, "advance", step="receive", key=batch, actual=[29], note="пересчёт")
        pos = b.get("/api/state").json()["positions"][0]["id"]
        post(
            b,
            "allocate",
            position=pos,
            market="Ozon",
            bucket="listed",
            qty=10,
            previous=0,
            verified=True,
        )
        post(
            b,
            "shipment",
            shop=seller["id"],
            market="Ozon",
            mode="fbs",
            ref="test-order",
            lines=[dict(position=pos, qty=3)],
        )
    else:
        for c, login in [(a, "old"), (b, "shop")]:
            post(c, "login", login=login, password=passwords[login])
    if revision == PREVIOUS:
        from server import documents
        from tests.legal_fixture import accept, bundle, choice

        with core.transaction() as db:
            documents.publish(db, bundle())
        for c in (a, b):
            accept(c)
            docs = c.get("/api/agreements").json()
            assert "publication" in docs
            post(c, "agreements", publication=choice(docs["publication"], "granted"))
        publication = b.get("/api/agreements").json()["publication"]
        post(b, "agreements", publication=choice(publication, "revoked"))
    for c in (a, b):
        check_state(c.get("/api/state").json())


def check_state(state, *, hidden=False):
    assert not state["setup"]
    assert state["positions"][0]["free"] == 19
    if hidden:
        assert state["jobs"] == []
        assert state["positions"][0]["ordered"] == 3
        assert state["batches"][0]["photos"]
        return
    assert state["jobs"][0]["ref"] == "test-order"
    assert state["jobs"][0]["state"] == "ordered"
    assert state["jobs"][0]["lines"][0]["qty"] == 3
    assert state["batches"][0]["photos"]


def extract(revision, folder):
    folder.mkdir()
    with subprocess.Popen(
        ["git", "archive", revision, "server", "tests", "maket", "assets"],
        stdout=subprocess.PIPE,
    ) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as files:
            files.extractall(folder, filter="data")
    if git.returncode:
        raise RuntimeError("Нужна история 6425312, e1886db и 0a83343")


def archived(revision, folder, path, passwords):
    extract(revision, folder)
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import runpy,sys; runpy.run_path(sys.argv[1])['legacy_run'](sys.argv[2])",
            str(Path(__file__).resolve()),
            revision,
        ],
        cwd=folder,
        input=json.dumps(passwords).encode(),
        check=True,
        env=dict(
            PATH=os.environ["PATH"],
            HOME=str(folder),
            URUSOV_ORIGIN=ORIGIN,
            URUSOV_DB=str(path),
            URUSOV_CONSENT="migration-fixture",
        ),
    )


def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return {
            key: db.execute("SELECT * FROM " + key + " ORDER BY rowid").fetchall()
            for key in TABLES
        }


class Migration(unittest.TestCase):
    def test_recovery_drill(self):
        from tests.recovery_drill import rehearse

        report = rehearse(self)
        print("RECOVERY " + json.dumps(report, sort_keys=True), flush=True)

    def check_recovered_lead(self, path, secret):
        """Use only the new decrypted file, after a normal post-migration login."""
        from server import core, documents, lead_recovery
        from tests.legal_fixture import bundle
        from tests.test_live import client

        def post(c, method, status=200, **args):
            self.assertEqual(c.post("/api/" + method, json=args).status_code, status)

        def permanent():
            with core.transaction(False) as db:
                return {
                    table: [
                        tuple(r)
                        for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid")
                    ]
                    for table in ("avatars", "decisions", "editions", "shop_bindings")
                }

        with patch.dict(os.environ, URUSOV_DB=str(path), URUSOV_ORIGIN=ORIGIN):
            first, second = client(), client()
            before = snapshot(path)
            protected = permanent()
            with core.transaction(False) as db:
                lead = db.execute("SELECT id FROM users WHERE role='lead'").fetchone()[
                    0
                ]
                self.assertTrue(documents.ready(documents.current(db, lead)))
            post(first, "login", login="old", password=secret)
            self.assertEqual(first.get("/api/state").json()["me"]["id"], lead)
            reserve, new_code, temporary, personal = (
                secrets.token_urlsafe(32) for _ in range(4)
            )
            self.assertTrue(lead_recovery.change(bundle(), "old", secret, reserve))
            self.assertEqual(snapshot(path)["users"], before["users"])
            self.assertTrue(
                lead_recovery.change(bundle(), "old", reserve, new_code, temporary)
            )
            self.assertEqual(first.get("/api/state").status_code, 401)
            post(second, "login", login="old", password=temporary)
            self.assertTrue(second.get("/api/state").json()["recovery"])
            post(client(), "login", 401, login="old", password=temporary)
            post(second, "setup", password=personal, repeat=personal)
            post(client(), "login", 401, login="old", password=secret)
            post(first, "login", login="old", password=personal)
            self.assertEqual(first.get("/api/state").json()["me"]["id"], lead)
            after = snapshot(path)
            self.assertEqual(
                before["journal"], after["journal"][: len(before["journal"])]
            )
            for table in ("records", "photos"):
                self.assertEqual(before[table], after[table])
            self.assertEqual(protected, permanent())
            for original, changed in zip(before["users"], after["users"], strict=True):
                if original[0] == lead:
                    self.assertNotEqual(original[2], changed[2])
                    self.assertEqual(
                        original[:2] + original[3:], changed[:2] + changed[3:]
                    )
                else:
                    self.assertEqual(original, changed)
            with core.transaction(False) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM users WHERE role='lead'"
                    ).fetchone()[0],
                    1,
                )

    def test_from_live_cabinet(self):
        from server import core
        from tests.recovery_drill import content
        from tests.test_live import client

        # No production snapshot or keys. Old code creates users, decisions and
        # inventory, then both accounts sign in after a double start of new code.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "warehouse.sqlite3"
            passwords = {
                key: secrets.token_urlsafe(20) for key in ("chief01", "Seller01")
            }
            passwords["Seller01"] += "Я"
            archived(LIVE_CABINET, root / "old", db, passwords)
            before = content(db)
            with patch.dict(os.environ, URUSOV_DB=str(db), URUSOV_ORIGIN=ORIGIN):
                core.init()
                core.init()
                self.assertEqual(content(db), before)
                for login, role in (("chief01", "lead"), ("Seller01", "seller")):
                    c = client()
                    self.assertEqual(
                        c.post(
                            "/api/login",
                            json=dict(login=login.lower(), password=passwords[login]),
                        ).status_code,
                        200,
                    )
                    state = c.get("/api/state").json()
                    self.assertFalse(state.get("pending") or state["setup"])
                    self.assertEqual(state["me"]["role"], role)
                    self.assertEqual(state["positions"][0]["free"], 60)
                    if role == "seller":
                        self.assertEqual(state["me"]["flags"], ["distribute"])
                        self.assertEqual(state["me"]["profile"]["surname"], "Иванова")
                self.assertEqual(content(db)["decisions"], before["decisions"])

    def test_from_published(self):
        from server import archive, core, documents, s3store, migrations
        from server.backup import restore
        from server.stock import verify_lots
        from tests.legal_fixture import accept, bundle
        from tests.test_live import client
        from tests.test_s3 import S3

        storage = S3("test_full_cycle")
        self.addCleanup(storage.doCleanups)
        storage.setUp()
        root = storage.folder
        source = root / "source.db"
        assert core.database() == source
        passwords = {key: secrets.token_urlsafe(24) for key in ("old", "shop")}
        archived(BASE, root / "old", source, passwords)
        before = snapshot(source)
        print("6425312", {k: len(rows) for k, rows in before.items()})
        assert all(before.values())
        assert len(before["users"]) == 3

        def roundtrip(dest):
            challenge = root / "request"
            challenge.write_text(secrets.token_hex(16))
            archive.stage(storage.staging, challenge, storage.public)
            receipt = archive.publish(
                storage.staging, storage.state, storage.client, storage.config, 10**9
            )
            assert receipt["challenge"] == challenge.read_text()
            cipher = s3store.download(storage.client, storage.config, receipt, root)
            with patch.dict(os.environ, GNUPGHOME=str(storage.recovery)):
                restore(cipher, dest)
            assert snapshot(dest) == snapshot(source)
            with closing(sqlite3.connect(dest)) as db:
                assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)

        visual_db = root / "visual.db"
        roundtrip(visual_db)
        archived(VISUAL, root / "visual", visual_db, passwords)
        visual = snapshot(visual_db)
        assert visual["journal"][: len(before["journal"])] == before["journal"]
        assert all(visual[k] == before[k] for k in ("users", "records", "photos"))
        print("e1886db login and stock OK")

        with patch.dict(os.environ, URUSOV_ORIGIN=ORIGIN):
            with self.assertRaises(RuntimeError):
                core.init()

            # Low-level transaction rehearsal on this disposable legacy fixture.
            def upgrade(path):
                with closing(sqlite3.connect(path, isolation_level=None)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    migrations.apply(db)
                    migrations.apply(db)

            upgrade(source)
            core.init()
            core.init()
            assert snapshot(source) == before
            a, b = client(), client()
            for c, login in [(a, "old"), (b, "shop")]:
                assert (
                    c.post(
                        "/api/login",
                        json=dict(login=login.upper(), password=passwords[login]),
                    ).status_code
                    == 200
                )
                assert c.get("/api/state").json() == {"pending": {}}
            with core.transaction() as db:
                documents.publish(db, bundle())
            for c, role in [(a, "lead"), (b, "seller")]:
                assert set(c.get("/api/state").json()) == {"pending"}
                accept(c)
                state = c.get("/api/state").json()
                check_state(state, hidden=role == "seller")
                assert state["me"]["role"] == role
            assert set(state["me"]["flags"]) == {"cost", "distribute"}
            assert (
                b.post(
                    "/api/invite",
                    json=dict(role="owner", markets=[]),
                    headers={"idempotency-key": core.uid()},
                ).status_code
                == 403
            )
            after = snapshot(source)
            assert after["journal"][: len(before["journal"])] == before["journal"]
            assert all(after[k] == before[k] for k in ("users", "records", "photos"))
            # Exercise the previous six-document application on the same isolated
            # warehouse, with both a grant and a withdrawal in the historical log.
            # Build the six-document legacy database on its own v1 copy.
            archived(PREVIOUS, root / "previous", visual_db, passwords)
            with closing(sqlite3.connect(visual_db)) as historical:
                old_history = historical.execute(
                    "SELECT * FROM editions JOIN decisions ON editions.id=decisions.edition ORDER BY seq"
                ).fetchall()
            upgrade(visual_db)
            source = visual_db
            os.environ["URUSOV_DB"] = str(source)
            a, b = client(), client()
            for c, login in [(a, "old"), (b, "shop")]:
                assert (
                    c.post(
                        "/api/login", json=dict(login=login, password=passwords[login])
                    ).status_code
                    == 200
                )

            def history(db):
                return [
                    tuple(row)
                    for row in db.execute(
                        "SELECT * FROM editions JOIN decisions ON editions.id=decisions.edition ORDER BY seq"
                    )
                ]

            with core.transaction(False) as db:
                original = history(db)
                assert original == old_history
                assert [
                    row["status"]
                    for row in db.execute(
                        "SELECT status FROM editions JOIN decisions ON editions.id=decisions.edition WHERE kind='publication' ORDER BY seq"
                    )
                ] == ["granted", "granted", "revoked"]
            core.init()
            with core.transaction() as db:
                documents.publish(db, bundle())
                assert history(db) == original
            for c in (a, b):
                check_state(c.get("/api/state").json(), hidden=c is b)
                assert "publication" not in c.get("/api/agreements").json()
            restored = root / "after.db"
            roundtrip(restored)
            with (
                patch.dict(os.environ, URUSOV_DB=str(restored)),
                core.transaction(False) as db,
            ):
                assert history(db) == original
                lead = db.execute("SELECT id FROM users WHERE role='lead'").fetchone()
                verify_lots(core.Work(db, lead["id"]))
                for row in db.execute("SELECT id FROM users WHERE temporary=0"):
                    assert documents.ready(documents.current(db, row["id"]))
            live_fixture = snapshot(source)
            self.check_recovered_lead(restored, passwords["old"])
            self.assertEqual(snapshot(source), live_fixture)
            print(
                "Migration, old passwords, permissions, documents and isolated recovery OK"
            )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    unittest.main()
