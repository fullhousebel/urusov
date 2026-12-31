"""Offline copy migration and the durable, fail-closed release interlock."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import core, documents, migrations
from .stock import verify_lots

# Captured by the serving process, never re-read from a moving "current" link.
RELEASE = Path(__file__).resolve().parents[1].name


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def create_gate():
    gate = core.gate_path()
    with gate.open("xb") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(secrets.token_bytes(32))
        file.flush()
        os.fsync(file.fileno())
    sync_directory(gate.parent)


def key():
    path = core.gate_path()
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Небезопасный файл блокировки")
    secret = path.read_bytes()
    if len(secret) != 32:
        raise ValueError("Повреждённая блокировка")
    return secret


@contextmanager
def source_lock():
    """For legacy builds with no gate. Hold during the entire final snapshot."""
    with closing(
        sqlite3.connect(
            core.database().as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )
    ) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            raise ValueError("Нужна база WAL")
        migrations.validate(db, legacy=True, full=True)
        migrations.integrity(db)
        yield


def freeze():
    # Wait for the last writer. Every writer checks the durable marker after
    # acquiring this same lock, including work queued before this transaction.
    with closing(core.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        migrations.validate(db, full=True)
        create_gate()


def inspect(db):
    from .views import snapshot

    migrations.validate(db, full=True)
    migrations.integrity(db)
    if core.fbs_inventory(db)["conflicts"]:
        raise ValueError("Конфликт ФБС")
    lead = db.execute("SELECT id FROM users WHERE role='lead' AND enabled").fetchone()
    if lead is None:
        if db.execute("SELECT 1 FROM users").fetchone():
            raise ValueError("Нет действующего руководителя")
        return
    work = core.Work(db, lead[0])
    verify_lots(work)
    if not set(documents.KINDS) <= documents.current(db).keys():
        raise ValueError("Нет утверждённых документов")
    # Service-only read. Never issue a user session or return cabinet data.
    snapshot(work)


def preserved_data(db):
    """Stream a digest of every pre-existing durable row without logging it."""
    tables = (
        "users",
        "records",
        "journal",
        "photos",
        "decisions",
        "avatars",
        "shop_bindings",
    )
    present = {
        row[0]
        for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
    }
    result = {}
    for table in tables:
        checksum = hashlib.sha256()
        if table in present:
            for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                for value in row:
                    raw = (
                        value
                        if isinstance(value, bytes)
                        else json.dumps(value).encode()
                    )
                    checksum.update(b"B" if isinstance(value, bytes) else b"J")
                    checksum.update(len(raw).to_bytes(8, "big"))
                    checksum.update(raw)
        result[table] = checksum.digest()
    return result


def migrate_copy(source, bundle=None):
    """The input is an isolated restored snapshot. No live in-place upgrade."""
    dest = core.database()
    if (
        not source.is_absolute()
        or source.is_symlink()
        or not source.is_file()
        or any(
            os.path.lexists(str(dest) + suffix)
            for suffix in ("", "-wal", "-shm", "-journal", ".maintenance")
        )
    ):
        raise ValueError("Нужны восстановленная копия и новый путь")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "database"
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(staged)) as dst,
        ):
            src.execute("BEGIN")
            migrations.validate(src, legacy=True, full=True)
            migrations.integrity(src)
            if (
                src.execute("SELECT count(*) FROM users WHERE role='lead'").fetchone()[
                    0
                ]
                != 1
            ):
                raise ValueError("Нет руководителя")
            before = preserved_data(src)
            src.backup(dst)
        with closing(sqlite3.connect(staged, isolation_level=None)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("WAL недоступен")
            db.execute("BEGIN IMMEDIATE")
            if core.fbs_inventory(db)["conflicts"]:
                raise ValueError("Конфликт ФБС")
            migrations.apply(db)
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM failures")
            if bundle is not None:
                # A changed portrait edition would erase avatars. A move may
                # add missing documents, never silently change an existing one.
                previous = documents.current(db, text=True)
                for kind, row in previous.items():
                    if bundle["documents"].get(kind) != {
                        field: row[field] for field in ("version", "title", "body")
                    }:
                        raise ValueError(
                            "Изменение редакций требует отдельного решения"
                        )
                documents.publish(db, bundle)
            inspect(db)
            if preserved_data(db) != before:
                raise ValueError("Постоянные данные изменились")
            db.commit()
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise ValueError("Не удалось завершить WAL")
        staged.chmod(0o600)
        create_gate()
        os.link(staged, dest)
        sync_directory(dest.parent)


def sign(secret, purpose, challenge):
    return hmac.digest(secret, (purpose + ":" + challenge).encode(), "sha256").hex()


def answer(challenge, signature):
    core.require(os.path.lexists(core.gate_path()), "Недоступно", 404)
    secret = key()
    core.require(
        re.fullmatch(r"[0-9]{10}-[a-f0-9]{32}", challenge)
        and abs(time.time() - int(challenge[:10])) <= 60
        and signature.isascii()
        and hmac.compare_digest(sign(secret, "request", challenge), signature)
    )
    with closing(core.connect(snapshot=True)) as db:
        db.execute("BEGIN")
        inspect(db)
    return dict(release=RELEASE, proof=sign(secret, RELEASE, challenge))


def fetch(path, headers):
    # Connect to the local proxy with production TLS verification and SNI.
    # No DNS, inherited proxies, shell, redirects or credentials in argv.
    return subprocess.run(
        [
            "/usr/bin/curl",
            "-q",
            "--fail",
            "--silent",
            "--max-time",
            "40",
            "--noproxy",
            "*",
            "--resolve",
            "ffurusov.ru:443:127.0.0.1",
            "--header",
            "@-",
            "https://ffurusov.ru" + path,
        ],
        input="".join(f"{name}: {value}\n" for name, value in headers.items()).encode(),
        capture_output=True,
        check=True,
        timeout=45,
    ).stdout


def open_verified(sha, request=fetch):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Нужен SHA")
    secret = key()
    challenge = f"{int(time.time())}-{secrets.token_hex(16)}"
    if request("/version.txt", {}).strip() != sha.encode():
        raise ValueError("Версия прокси не совпадает")
    response = json.loads(
        request(
            "/api/release-check",
            {
                "X-Urusov-Challenge": challenge,
                "X-Urusov-Proof": sign(secret, "request", challenge),
            },
        )
    )
    if response.get("release") != sha or not hmac.compare_digest(
        response["proof"], sign(secret, sha, challenge)
    ):
        raise ValueError("Версия процесса или ответ не совпадает")
    with closing(core.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not hmac.compare_digest(key(), secret):
            raise ValueError("Блокировка сменилась")
        migrations.validate(db, full=True)
        core.gate_path().unlink()
        sync_directory(core.database().parent)


def main(args):
    os.umask(0o077)
    if args == ["hold-source"] and sys.stdin.isatty():
        with source_lock():
            print("Запись SQLite остановлена до выхода из этой консоли.", flush=True)
            while (
                input("После остановки всех писателей и проверки копии введи STOP > ")
                != "STOP"
            ):
                pass
    elif args == ["freeze"]:
        freeze()
        print(hashlib.sha256(key()).hexdigest())
    elif len(args) == 2 and args[0] == "held":
        if not hmac.compare_digest(hashlib.sha256(key()).hexdigest(), args[1]):
            raise ValueError("Блокировка сменилась")
    elif len(args) == 2 and args[0] == "open":
        open_verified(args[1])
    elif len(args) in (2, 3) and args[0] == "migrate-copy":
        migrate_copy(Path(args[1]), documents.load(args[2]) if len(args) == 3 else None)
    else:
        sys.exit(
            "hold-source | freeze | held ID | open SHA | migrate-copy SOURCE [APPROVED_DOCUMENTS]"
        )


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit(
            "Проверка перехода не пройдена. Проверь блокировку и версию до продолжения."
        )
