"""Release interlock. No external servers, user credentials or cloud services."""

import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from server import backup, core, documents, maintenance
from tests.legal_fixture import bundle
from tests.test_live import Base, client

SHA = "a" * 40


class Interlock(Base):
    def setUp(self):
        super().setUp()
        with core.transaction() as db:
            documents.publish(db, bundle())

    def request(self, path, headers):
        if path == "/version.txt":
            return SHA.encode()
        response = client().get(path, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"release", "proof"})
        self.assertNotIn("set-cookie", response.headers)
        return response.content

    def test_writer_waits_then_gate_survives_restart(self):
        started = threading.Event()
        locked = threading.Event()

        def lock():
            started.set()
            maintenance.freeze()
            locked.set()

        with ThreadPoolExecutor(1) as pool:
            with core.transaction() as db:
                db.execute("INSERT INTO records VALUES('test','sample','{}')")
                future = pool.submit(lock)
                self.assertTrue(started.wait(5))
                self.assertFalse(locked.wait(0.1))
            future.result(timeout=5)
        with closing(core.connect(snapshot=True)) as snap:
            self.assertEqual(
                snap.execute("SELECT id FROM records").fetchone()[0], "test"
            )
            with self.assertRaises(sqlite3.OperationalError):
                snap.execute("DELETE FROM records")
        with client() as c:
            self.assertEqual(c.get("/api/state").status_code, 503)
            self.assertEqual(c.post("/api/login", json={}).status_code, 503)
            self.assertEqual(c.get("/api/release-check").status_code, 403)
        with self.assertRaises(core.Problem):
            core.init()
        with self.assertRaises(core.Problem):
            self.member()
        with self.assertRaises(FileExistsError):
            maintenance.freeze()
        with patch.object(maintenance, "RELEASE", SHA):
            maintenance.open_verified(SHA, self.request)
        self.member()
        with self.assertRaises(FileNotFoundError):
            maintenance.open_verified(SHA, self.request)
        self.assertEqual(client().get("/api/release-check").status_code, 404)

    def test_queued_writer_and_locked_source(self):
        started = threading.Event()

        def queued():
            started.set()
            with core.transaction() as db:
                db.execute("DELETE FROM users")

        with ThreadPoolExecutor(1) as pool:
            with maintenance.source_lock():
                future = pool.submit(queued)
                self.assertTrue(started.wait(5))
                with closing(sqlite3.connect(core.database(), timeout=0.1)) as old:
                    with self.assertRaises(sqlite3.OperationalError):
                        old.execute("BEGIN IMMEDIATE")
                backup.checked(core.database())
                maintenance.create_gate()
            with self.assertRaises(core.Problem):
                future.result(timeout=5)
        backup.checked(core.database())

    def test_wrong_proxy_process_or_replay_stays_closed(self):
        maintenance.freeze()
        with self.assertRaises(ValueError):
            maintenance.open_verified(SHA, lambda *_: b"old")
        with (
            patch.object(maintenance, "RELEASE", "b" * 40),
            self.assertRaises(ValueError),
        ):
            maintenance.open_verified(SHA, self.request)
        responses = {}

        def replay(path, headers):
            if path not in responses:
                responses[path] = self.request(path, headers)
                if path == "/api/release-check":
                    raise TimeoutError
            return responses[path]

        with patch.object(maintenance, "RELEASE", SHA):
            with self.assertRaises(TimeoutError):
                maintenance.open_verified(SHA, replay)
            with self.assertRaises(ValueError):
                maintenance.open_verified(SHA, replay)
        self.assertTrue(core.gate_path().exists())

    def test_version_ledger_and_unknown_source(self):
        with core.transaction(False) as db:
            before = list(map(tuple, db.execute("SELECT * FROM migrations")))
        core.init()
        with core.transaction() as db:
            self.assertEqual(
                before, list(map(tuple, db.execute("SELECT * FROM migrations")))
            )
            self.assertEqual(len(before), 1)
        for column, value in [
            ("min_reader", 3),
            ("records_version", 42),
            ("checksum", "changed"),
            ("version", 4),
        ]:
            with (
                self.subTest(field=column),
                closing(sqlite3.connect(core.database())) as db,
            ):
                db.execute(f"UPDATE migrations SET {column}=?", (value,))
                db.commit()
                with self.assertRaises(RuntimeError):
                    core.init()
                with self.assertRaises(RuntimeError):
                    backup.checked(core.database())
                with self.assertRaises(RuntimeError), client():
                    pass
                db.execute("DELETE FROM migrations")
                db.execute("INSERT INTO migrations VALUES(?,?,?,?,?)", before[0])
                db.commit()
        with core.transaction() as db:
            db.execute("CREATE TABLE surprise(id)")
        with self.assertRaises(RuntimeError):
            maintenance.freeze()
        self.assertFalse(core.gate_path().exists())

    def test_migration_preserves_source_and_never_replaces_files(self):
        source = core.database()
        dest = source.with_name("new")
        before = source.read_bytes()
        with patch.dict(os.environ, URUSOV_DB=str(dest)):
            changed = bundle()
            changed["documents"]["portrait"]["version"] += 1
            with self.assertRaises(ValueError):
                maintenance.migrate_copy(source, changed)
            self.assertFalse(dest.exists())
            with self.assertRaises(ValueError):
                maintenance.migrate_copy(dest)
            maintenance.migrate_copy(source, bundle())
            backup.checked(dest)
            with self.assertRaises(ValueError):
                maintenance.migrate_copy(source)
            with self.assertRaises(core.Problem):
                self.member()
        self.assertEqual(before, source.read_bytes())
        with core.transaction(False) as db:
            self.assertEqual(
                db.execute("SELECT id FROM users").fetchone()[0], self.lead
            )
