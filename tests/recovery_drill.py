"""Synthetic whole-service disaster rehearsal. No deployment or production inputs."""

import hashlib
import json
import math
import os
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from botocore.exceptions import ClientError
from botocore.stub import Stubber

from server import archive, backup, documents, s3store, maintenance
from server.acceptance import Fact, import_fbs
from tests.drill_host import database, execute, fingerprint, git, release, serve, switch
from tests.legal_fixture import bundle, choice
from tests.release_migration import BASE, OLD_FBS, archived
from tests.sync_fixture import accept_job, setup
from tests.test_s3 import S3

# Hard stop between DDL statements in the real copy migrator.
INTERRUPT = """
import os, sys
from server import maintenance, migrations
apply = migrations.apply
def trace(sql):
    if 'CREATE TABLE IF NOT EXISTS decisions' in sql:
        os._exit(73)
def injected(db):
    db.set_trace_callback(trace)
    apply(db)
migrations.apply=injected
maintenance.main(sys.argv[1:])
"""


def content(path):
    """Compare every durable table, including images, decisions and exact journal."""
    backup.checked(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        tables = db.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"
        )
        result = {}
        for (name,) in tables:
            if name in ("sessions", "failures"):
                continue
            assert name.isidentifier()
            digest = hashlib.sha256()
            for row in db.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
                digest.update(repr(row).encode() + b"\n")
            result[name] = digest.hexdigest()
        result["journal_seq"] = db.execute("SELECT max(seq) FROM journal").fetchone()[0]
        return result


@contextmanager
def machine(storage):
    # Private disposable disk. Only synthetic configuration is reconstructed.
    with TemporaryDirectory(dir=storage.folder) as directory:
        root = Path(directory)
        for name, value in [
            ("cert", (storage.folder / "cert").read_bytes()),
            ("key", (storage.folder / "local-tls").read_bytes()),
            ("approved.json", json.dumps(bundle()).encode()),
        ]:
            path = root / name
            path.write_bytes(value)
            path.chmod(0o600)
        with patch.dict(os.environ, URUSOV_DB=str(database(root))):
            yield root
    assert not root.exists()


def save(storage, root, sha):
    # Both local spool and receipts disappear with the simulated VPS.
    challenge = root / "challenge"
    challenge.write_text(secrets.token_hex(16))
    with TemporaryDirectory(dir=root) as spool:
        folder = Path(spool)
        archive.stage(folder, challenge, storage.public)
        receipt = archive.publish(folder, folder, storage.client, storage.config, 10**9)
        assert not receipt["trial"] and receipt["challenge"] == challenge.read_text()
        # The controller holds the independent manifest, not an unencrypted DB.
        return dict(
            receipt=receipt,
            sha=sha,
            schema=fingerprint(root / sha / "server/schema.sql"),
            expected=content(database(root)),
            protected={
                f: fingerprint(root / f) for f in ("approved.json", "cert", "key")
            },
        )


def recover(storage, root, manifest, sha):
    receipt = manifest["receipt"]
    assert manifest["sha"] == sha and not receipt["trial"]
    assert receipt["scope"] == archive.scope_id(
        storage.config, os.environ["URUSOV_RECIPIENT"]
    )
    for name in ("approved.json", "cert", "key"):
        assert (
            fingerprint(root / name) == manifest["protected"][name]
            and (root / name).stat().st_mode & 0o077 == 0
        )
    cipher = s3store.download(storage.reader, storage.config, receipt, root)
    code = release(root, sha)
    assert fingerprint(code / "server/schema.sql") == manifest["schema"]
    path = database(root)
    with patch.dict(os.environ, GNUPGHOME=str(storage.recovery)):
        backup.restore(cipher, path)
    assert path.stat().st_mode & 0o077 == 0
    assert content(path) == manifest["expected"]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
    switch(root, code)
    execute(root, "-m", "server", "init")
    assert content(path) == manifest["expected"]


def login(client, passwords, *, approve=False):
    a, b = client(), client()
    for c, user, role in [(a, "old", "lead"), (b, "shop", "seller")]:
        c.request("/api/login", dict(login=user, password=passwords[user]))
        if approve:
            assert set(c.request("/api/state")) == {"pending"}
            docs = c.request("/api/agreements")
            c.request(
                "/api/agreements",
                {k: choice(docs[k], v) for k, v in documents.REQUIRED.items()},
            )
        state = c.request("/api/state")
        assert state["me"]["role"] == role
        if role == "seller":
            assert set(state["me"]["flags"]) == {"cost", "distribute"}
            assert "journal" not in state and "rates" not in state
            c.request(
                "/api/access",
                dict(target=state["me"]["id"], enabled=False, flags=[]),
                status=403,
            )
    return a, b


def burst(seller, nonce):
    # A single real journal operation, including retries across the version switch.
    def worker(i):
        if i % 2:
            return seller.request(
                "/api/payment", dict(amount=1000, market="Ozon"), nonce
            )
        return seller.request("/api/state")["positions"][0]

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(worker, range(8)))
    assert all(r["physical"] == 29 for r in results[::2])
    return [r["id"] for r in results[1::2] if not r.get("repeated")]


def verify(a, b, photo, *, posted=False):
    for c in (a, b):
        state = c.request("/api/state")
        (pos,) = state["positions"]
        assert pos["physical"] == (24 if posted else 29)
        assert pos["free"] == 19
        key = state["batches"][0]["photos"][0]
        assert hashlib.sha256(c.request("/api/photo/" + key)).digest() == photo
        rows = state["statements"]
        assert sum(r["paid"] for r in rows) == 1000
        assert sum(r["billed"] for r in rows) == (6000 if posted else 0)
        if posted:
            assert sum(r["unpriced"] for r in rows) == 1
            assert sum(r["fbs"] for r in rows) == 5
            assert sum(r["qty"] for r in state["shipments"]) == 5
            assert documents.ready(c.request("/api/agreements"))
            assert "users" not in state or c is a
    return a.request("/api/state")


@contextmanager
def maintenance_pressure(seller):
    """Old authorised browser keeps retrying through Caddy across the switch."""
    done = Event()
    started = Event()

    def retry():
        count = 0
        while not done.is_set():
            seller.request(
                "/api/payment",
                dict(amount=1234, market="Ozon"),
                public=True,
                status=503,
            )
            count += 1
            started.set()
            done.wait(0.08)
        return count

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(retry)
        try:
            assert started.wait(10)
            yield
        finally:
            done.set()
            assert future.result() >= 2


def migration(root, sha):
    candidate = release(root, sha)
    legacy = database(root)
    initial = content(legacy)
    path = root / "next.db"
    os.environ["URUSOV_DB"] = str(path)
    args = ("migrate-copy", str(legacy), str(root / "approved.json"))
    switch(root, candidate)
    execute(root, "-c", INTERRUPT, *args, expected=73)
    assert not path.exists() and content(legacy) == initial
    # Return to the unmodified old file only before opening new writes.
    switch(root, root / BASE)
    os.environ["URUSOV_DB"] = str(legacy)
    execute(root, "-m", "server", "init")
    assert content(legacy) == initial
    os.environ["URUSOV_DB"] = str(path)
    switch(root, candidate)
    execute(root, "-m", "server.maintenance", *args)
    assert core_gate(root) and content(legacy) == initial
    once = content(path)
    execute(root, "-m", "server.maintenance", *args, expected=1)
    assert content(path) == once and initial.items() <= once.items()


def core_gate(root):
    return Path(str(database(root)) + ".maintenance").is_file()


def via_proxy(client):
    def request(path, headers):
        data = client().request(path, extra=headers)
        return data if isinstance(data, bytes) else json.dumps(data).encode()

    return request


def old_reader(root):
    # Both pre-v2 readers must reject the new DB before reaching calculations.
    release(root, OLD_FBS)
    with TemporaryDirectory(dir=root) as scratch:
        scratch = Path(scratch)
        with (
            closing(sqlite3.connect(database(root))) as db,
            closing(sqlite3.connect(scratch / "db")) as clone,
        ):
            db.backup(clone)
        for rev in (BASE, OLD_FBS):
            (scratch / rev).symlink_to(root / rev)
            (scratch / "pending").symlink_to(rev)
            (scratch / "pending").replace(scratch / "current")
            execute(
                scratch,
                "-c",
                """
from server.core import transaction
with_error = False
try:
    with transaction(False):
        raise AssertionError("legacy reader admitted")
except RuntimeError as err:
    assert "версию базы" in str(err)
    with_error = True
assert with_error
""",
            )


def rehearse(case):
    sha = git("rev-parse", "HEAD").decode().strip()
    storage = S3("test_full_cycle")
    case.addCleanup(storage.doCleanups)
    storage.setUp()
    assert storage.config["endpoint"].startswith("https://127.0.0.1:")
    read_key = storage.folder / "independent-reader"
    read_key.write_text(secrets.token_hex(10) + "\n" + secrets.token_hex(25))
    read_key.chmod(0o600)
    storage.reader = s3store.connect_s3(storage.config, read_key)
    case.addCleanup(storage.reader.close)
    passwords = {k: secrets.token_urlsafe(24) for k in ("old", "shop")}
    nonce = secrets.token_hex(12)
    with machine(storage) as root:
        archived(BASE, root / BASE, database(root), passwords)
        switch(root, root / BASE)
        with serve(root, BASE) as (client, _):
            a, b = login(client, passwords)
            key = a.request("/api/state")["batches"][0]["photos"][0]
            photo = hashlib.sha256(a.request("/api/photo/" + key)).digest()
            (payment,) = burst(b, nonce)
            previous = save(storage, root, BASE)
            a.request("/api/confirm", dict(key=payment, received=1000))
            verify(a, b, photo)
            latest = save(storage, root, BASE)
            stale = a.cookie

    # Last object unavailable. Only a separate, explicitly quarantined restore.
    lost_at = time.time()
    with machine(storage) as quarantine:
        with Stubber(storage.reader) as stubs:
            for _ in range(3):
                stubs.add_client_error(
                    "get_object",
                    "NoSuchKey",
                    http_status_code=404,
                    expected_params=dict(
                        Bucket=storage.bucket,
                        Key=storage.config["prefix"] + latest["receipt"]["name"],
                    ),
                )
            with case.assertRaises(ClientError) as missing:
                recover(storage, quarantine, latest, BASE)
            assert missing.exception.response["Error"]["Code"] == "NoSuchKey"
            stubs.assert_no_pending_responses()
        assert (
            not (quarantine / "db").exists() and not (quarantine / "current").exists()
        )
        recover(storage, quarantine, previous, BASE)
        gap = (
            latest["expected"]["journal_seq"]
            - content(quarantine / "db")["journal_seq"]
        )
        with closing(sqlite3.connect(quarantine / "db")) as db:
            (payment_data,) = db.execute(
                "SELECT data FROM records WHERE kind='payment'"
            ).fetchone()
            assert "received" not in json.loads(payment_data)
        assert gap == 1 and not (quarantine / "Caddyfile").exists()

    with machine(storage) as root:
        with case.assertRaises(AssertionError):
            recover(
                storage,
                root,
                dict(latest, protected=dict(latest["protected"], cert="changed")),
                BASE,
            )
        assert not (database(root)).exists()
        recover(storage, root, latest, BASE)
        with serve(root, BASE) as (client, app):
            expired = client()
            expired.cookie = stale
            expired.request("/api/state", status=401)
            a, b = login(client, passwords)
            verify(a, b, photo)
            assert not burst(b, nonce)
            app.terminate()
            app.wait(timeout=10)
            with maintenance_pressure(b):
                before_update = save(storage, root, BASE)
                assert before_update["receipt"]["name"] != latest["receipt"]["name"]
                migration(root, sha)
        with serve(root, sha, bad_host=True) as (client, _):
            client().request("/api/login", {}, status=403)
            with case.assertRaises(AssertionError):
                maintenance.open_verified(sha, via_proxy(client))
            assert core_gate(root)
        assert (
            content(database(root))["journal_seq"]
            == before_update["expected"]["journal_seq"]
        )
        with serve(root, sha) as (client, _):
            client().request("/api/login", {}, status=503)
            client().request("/api/release-check", status=403)
            maintenance.open_verified(sha, via_proxy(client))
            assert not core_gate(root)
            pre = content(database(root))
            for _ in range(2):
                execute(root, "-m", "server", "init")
                execute(root, "-m", "server", "documents", str(root / "approved.json"))
                assert content(database(root)) == pre
            a, b = login(client, passwords, approve=True)
            assert not burst(b, nonce)
            state = verify(a, b, photo)
            (job,) = state["jobs"]
            assert accept_job(job["id"]) == "review"
            assert a.request("/api/state")["fbsReviews"][0]["issues"] == ["tariff"]
            preserved = content(database(root))
            old_reader(root)
            assert (
                content(database(root)) == preserved
                and (root / "current").resolve() == root / sha
            )
            a.request("/api/tariff", dict(service="unit", price=3000))
            account = setup(job)
            fact = Fact("drill-2", int(time.time()), (("1", 2),))
            assert import_fbs(account, fact) == "accepted"
            assert import_fbs(account, fact) == "duplicate"
            verify(a, b, photo, posted=True)
            current = save(storage, root, sha)
            stale = a.cookie
            final = content(database(root))
            assert final == current["expected"]

    # Full loss of the current application, including code, web settings and DB.
    start = time.monotonic()
    age = math.ceil(time.time() - current["receipt"]["started"])
    with machine(storage) as clean:
        recover(storage, clean, current, sha)
        loss = final["journal_seq"] - content(clean / "db")["journal_seq"]
        assert loss == 0
        execute(clean, "-m", "server", "check-stock")
        execute(clean, "-m", "server", "check-fbs")
        with serve(clean, sha) as (client, _):
            expired = client()
            expired.cookie = stale
            expired.request("/api/state", status=401)
            a, b = login(client, passwords)
            state = verify(a, b, photo, posted=True)
            unchanged = content(clean / "db")
            restored_account = setup(
                next(job for job in state["jobs"] if job["ref"] == "test-order")
            )
            assert import_fbs(restored_account, fact) == "duplicate"
            assert content(clean / "db") == unchanged
            elapsed = math.ceil((time.monotonic() - start) * 1000)
    return dict(
        restore_ms=elapsed,
        snapshot_age_s=age,
        lost_actions=loss,
        fallback_age_s=math.ceil(lost_at - previous["receipt"]["started"]),
        fallback_gap=gap,
    )
