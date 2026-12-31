"""Private, replaceable mirror. No path to the origin and no warehouse DB fallback."""

import fcntl
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import accounts, documents, shipments
from .contracts import check, require
from .core import Work, conflict, dump, fbs_inventory
from .mirror_data import GRANT_TTL, LIFETIME, MAX_BYTES, Projection
from .stock import verify_lots

VERSION = 1901  # Deliberately incompatible with core.connect (production version 2).
SESSION_TTL = 1800
SIDECARS = ("-wal", "-shm", "-journal")


def _connect(path, mode="rw"):
    db = sqlite3.connect(
        path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None, timeout=10
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def _populate(db, packet, checksum, bundle):
    check(
        set(packet) == {"version", "captured", "users", "records"}
        and type(packet["version"]) is int
        and packet["version"] == 1
    )
    captured = packet["captured"]
    check(type(captured) is int and 0 <= time.time() - captured < LIFETIME)
    db.executescript(Path(__file__).with_name("schema.sql").read_text())
    db.execute(f"PRAGMA user_version={VERSION}")
    db.execute(
        "CREATE TABLE mirror(generation TEXT, captured INTEGER, lead TEXT, issued INTEGER DEFAULT 0, proof TEXT, attempts INTEGER DEFAULT 0)"
    )
    db.execute("BEGIN IMMEDIATE")
    # Repeat projection on ingress. Never load SQL, markup or profiles from the sender.
    projection = Projection()
    lead = None
    for i, raw in enumerate(packet["users"], 1):
        check(type(raw["pending"]) is bool and type(raw["enabled"]) is int)
        user = projection.user(
            dict(
                raw,
                temporary=raw["pending"],
                shops=dump(dict.fromkeys(raw["markets"])),
                flags=dump(raw["flags"]),
            )
        )
        ident = user["id"]
        if user["role"] == "lead":
            check(user["enabled"] and not user["pending"])
            lead = ident
        shops = {m: f"Магазин {i}" for m in user["markets"]}
        db.execute(
            """INSERT INTO users(id,login,password,role,enabled,temporary,profile,shops,flags)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                ident,
                f"mirror{i:05}",
                "!",
                user["role"],
                user["enabled"],
                int(user["pending"]),
                dump({"name": f"Участник {i}"}),
                dump(shops),
                dump(user["flags"]),
            ),
        )
    check(lead)
    for kind, row in packet["records"]:
        record = projection.record(kind, row)
        db.execute(
            "INSERT INTO records VALUES (?,?,?)", (record["id"], kind, dump(record))
        )
    db.execute(
        "INSERT INTO mirror(generation,captured,lead) VALUES(?,?,?)",
        (checksum, captured, lead),
    )
    documents.publish(db, bundle)
    w = Work(db, lead)
    verify_lots(w)
    list(shipments.report(w))
    check(not fbs_inventory(db)["conflicts"])
    check(not db.execute("PRAGMA foreign_key_check").fetchall())
    db.commit()
    check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")


class Mirror:
    def __init__(self, root, origin):
        # A separate host is mandatory. Do not accept a subdomain of the public app.
        check(
            re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+", origin)
            and not origin.endswith((".ffurusov.ru", "//ffurusov.ru"))
        )
        self.origin = origin
        self.root = Path(root)
        check(
            self.root.is_absolute()
            and self.root.resolve() == self.root
            and self.root.is_dir()
        )
        for unsafe in (
            Path("/var/lib/urusov"),
            Path("/etc/urusov"),
            Path(__file__).resolve().parents[1],
        ):
            check(not self.root.is_relative_to(unsafe))
        check(
            self.root.stat().st_uid == os.geteuid()
            and self.root.stat().st_mode & 0o077 == 0
        )
        self.path = self.root / "mirror.sqlite3"

    @contextmanager
    def lock(self, exclusive):
        with closing(
            os.fdopen(
                os.open(
                    self.root / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
                ),
                "r+b",
            )
        ) as handle:
            fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            if self.path.is_symlink() or self.path.exists():
                check(
                    not self.path.is_symlink()
                    and self.path.is_file()
                    and self.path.stat().st_nlink == 1
                )
            yield

    def metadata(self, db):
        check(db.execute("PRAGMA user_version").fetchone()[0] == VERSION)
        return db.execute("SELECT * FROM mirror").fetchone()

    @contextmanager
    def transaction(self, write=False):
        with self.lock(False), closing(_connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            row = self.metadata(db)
            require(
                0 <= time.time() - row["captured"] < LIFETIME, "Срок снимка истёк", 503
            )
            yield db

    def info(self):
        with self.transaction() as db:
            row = self.metadata(db)
            return row["generation"], row["captured"]

    def replace(self, raw, checksum, expected, bundle):
        require(
            len(raw) <= MAX_BYTES
            and secrets.compare_digest(accounts.digest(raw), checksum)
        )
        packet = json.loads(raw, object_pairs_hook=documents.unique_fields)
        with self.lock(True):
            if self.path.exists():
                with closing(_connect(self.path, "ro")) as old:
                    row = self.metadata(old)
                    conflict(
                        row["generation"] == expected
                        and packet["captured"] > row["captured"]
                    )
            else:
                conflict(expected == "empty")
            with tempfile.TemporaryDirectory(prefix="stage-", dir=self.root) as tmp:
                candidate = Path(tmp) / "candidate"
                with closing(_connect(candidate, "rwc")) as db:
                    _populate(db, packet, checksum, bundle)
                candidate.chmod(0o600)
                # No open transactions or SQLite sidecars may follow an inode switch.
                for path in (candidate, self.path):
                    check(
                        not any(
                            Path(str(path) + suffix).exists() for suffix in SIDECARS
                        )
                    )
                check(0 <= time.time() - packet["captured"] < LIFETIME)
                os.replace(candidate, self.path)

    def purge(self):
        with self.lock(True):
            # An interrupted import may leave a private scratch DB behind.
            # Only known candidate names are eligible, never follow links.
            for stage in self.root.glob("stage-*"):
                if (
                    not re.fullmatch("stage-[a-z0-9_]{8}", stage.name)
                    or stage.is_symlink()
                    or not stage.is_dir()
                ):
                    continue
                names = {"candidate" + suffix for suffix in ("", *SIDECARS)}
                files = list(stage.iterdir())
                if all(
                    f.name in names and f.is_file() and not f.is_symlink()
                    for f in files
                ):
                    for file in files:
                        file.unlink()
                    stage.rmdir()
            if not self.path.exists():
                return
            with closing(_connect(self.path)) as db:
                row = self.metadata(db)
                if time.time() < row["captured"] + LIFETIME:
                    return
            for suffix in SIDECARS:
                self.path.with_name(self.path.name + suffix).unlink(missing_ok=True)
            self.path.unlink()

    def grant(self, ticket):
        with self.transaction(True) as db:
            row = self.metadata(db)
            issued = ticket["issued"]
            check(
                type(issued) is int
                and 0 <= time.time() - issued < GRANT_TTL
                and issued >= row["captured"]
            )
            require(
                ticket["generation"] == row["generation"] and issued > row["issued"]
            )
            check(re.fullmatch("[a-f0-9]{64}", ticket["proof"]))
            db.execute(
                "UPDATE mirror SET issued=?,proof=?,attempts=0",
                (issued, ticket["proof"]),
            )
            db.execute("DELETE FROM sessions")

    def session_ttl(self, info, now):
        return min(SESSION_TTL, info["captured"] + LIFETIME - now)

    def login(self, db, args, now):
        row = self.metadata(db)
        code = args.get("code")
        if (
            not row["proof"]
            or not 0 <= now - row["issued"] < GRANT_TTL
            or row["attempts"] >= 5
        ):
            return None
        if not (
            set(args) == {"code"}
            and isinstance(code, str)
            and len(code) == 32
            and secrets.compare_digest(accounts.digest(code), row["proof"])
        ):
            db.execute("UPDATE mirror SET attempts=attempts+1")
            return None
        lead = row["lead"]
        require(
            db.execute(
                "SELECT 1 FROM users WHERE id=? AND role='lead' AND enabled AND NOT temporary",
                (lead,),
            ).fetchone()
        )
        db.execute("UPDATE mirror SET proof=NULL")
        db.execute("DELETE FROM sessions")
        # Only the mirror code can be used as the initial local re-authentication secret.
        db.execute(
            "UPDATE users SET password=? WHERE id=?",
            (accounts.password_hash(code), lead),
        )
        return accounts.session(db, lead, now)
