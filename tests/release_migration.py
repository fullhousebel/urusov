"""Offline release rehearsal. Run explicitly from a full clone, never during deployment."""

import io
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tarfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

BASE = "6425312299a405f8bd0408b914d07660866f0f61"
VISUAL = "e1886db35a9aaf76068416d7ee2a36ac6047963d"
ORIGIN = "https://warehouse.invalid"
TABLES = ("users", "records", "journal", "photos")


def legacy_run(seed):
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

    if seed:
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
    for c in (a, b):
        check_state(c.get("/api/state").json())


def check_state(state):
    assert not state["setup"]
    assert state["positions"][0]["free"] == 19
    assert state["jobs"][0]["ref"] == "test-order"
    assert state["jobs"][0]["state"] == "ordered"
    assert state["jobs"][0]["lines"][0]["qty"] == 3
    assert state["batches"][0]["photos"]


def archived(revision, folder, path, passwords):
    folder.mkdir()
    with subprocess.Popen(
        ["git", "archive", revision, "server", "tests", "maket", "assets"],
        stdout=subprocess.PIPE,
    ) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as files:
            files.extractall(folder, filter="data")
    if git.returncode:
        raise RuntimeError("Нужна полная история 6425312 и e1886db")
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import runpy,sys; runpy.run_path(sys.argv[1])['legacy_run'](sys.argv[2]=='seed')",
            str(Path(__file__).resolve()),
            "seed" if revision == BASE else "read",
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
    def test_from_published(self):
        from server import archive, core, documents, s3store
        from server.backup import restore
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
                check_state(state)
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
            restored = root / "after.db"
            roundtrip(restored)
            with (
                patch.dict(os.environ, URUSOV_DB=str(restored)),
                core.transaction(False) as db,
            ):
                for row in db.execute("SELECT id FROM users WHERE temporary=0"):
                    assert documents.ready(documents.current(db, row["id"]))
            print("Migration, old passwords, permissions, documents and restore OK")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    unittest.main()
