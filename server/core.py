"""Transactional unit of work. Records never cross the warehouse database boundary."""

import json
import os
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints, validate_call

from . import migrations
from .contracts import MARKETS as MARKETS
from .contracts import MSK as MSK
from .contracts import Count as Count
from .contracts import Id as Id
from .contracts import (
    Problem,
    require,
)
from .contracts import Qty as Qty
from .contracts import check as check
from .contracts import when as when

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)]
Money = Annotated[int, Field(ge=0, le=999999999)]
Day = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
TRADERS = ("seller", "owner")
FACTORY = ("approve", "dispatch")
ACTIONS = {}


def conflict(test, msg="Состояние изменилось. Обнови данные"):
    require(test, msg, 409)


def day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Problem("Проверь дату", 422)


def uid():
    return secrets.token_hex(12)


def dump(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def action(fn):
    ACTIONS[fn.__name__] = validate_call(
        config=ConfigDict(strict=True, arbitrary_types_allowed=True),
        validate_return=False,
    )(fn)
    return fn


def database():
    p = Path(os.environ["URUSOV_DB"])
    if not p.is_absolute() or p.resolve().is_relative_to(
        Path(__file__).resolve().parents[1]
    ):
        raise RuntimeError("Нужна абсолютная папка данных вне репозитория")
    return p


def connect(create=False, *, snapshot=False):
    path = database()
    if path.is_symlink() or (not create and not path.is_file()):
        raise RuntimeError("Проверь путь к базе")
    mode = "ro" if snapshot else ("rwc" if create else "rw")
    db = sqlite3.connect(
        path.as_uri() + "?mode=" + mode, uri=True, timeout=10, isolation_level=None
    )
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if not create:
            migrations.validate(db, legacy=snapshot)
        return db
    except BaseException:
        db.close()
        raise


def gate_path():
    path = database()
    return path.with_name(path.name + ".maintenance")


def require_open():
    if os.path.lexists(gate_path()):
        raise Problem("Идёт обновление. Повтори позже", 503)


def fbs_inventory(db):
    """Report only internal IDs, never external references or account credentials."""
    groups, opened, conflicts = {}, [], []
    for key, kind, raw in db.execute(
        "SELECT id,kind,data FROM records WHERE kind IN ('job','receipt') "
        "AND json_extract(data,'$.mode')='fbs' ORDER BY id"
    ):
        row = json.loads(raw)
        if kind == "receipt":
            identity = (row.get("market"), row.get("seller"), row.get("reference"))
        else:
            identity = (row.get("market"), row.get("shop"), row.get("ref"))
            if row["state"] not in ("sent", "cancelled"):
                opened.append(
                    dict(
                        id=key,
                        state=row["state"],
                        qty=sum(line["qty"] for line in row["lines"]),
                    )
                )
            # An imported movement may coexist with its cancelled reservation.
            if row["state"] == "cancelled":
                kind = "cancelled"
        if not all(isinstance(part, str) and part for part in identity):
            conflicts.append([key])
        else:
            groups.setdefault((kind, *identity), []).append(key)
    conflicts.extend(ids for ids in groups.values() if len(ids) > 1)
    return dict(openJobs=opened, conflicts=conflicts)


def init():
    os.umask(0o077)
    path = database()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_open()
    fresh = not path.exists()
    with closing(connect(fresh)) as db, db:
        if not fresh:
            migrations.validate(db)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        require_open()
        if not fresh:
            conflict(
                not fbs_inventory(db)["conflicts"],
                "Конфликт записей ФБС. Выполни python -m server check-fbs",
            )
        migrations.apply(db, fresh=fresh)


@contextmanager
def transaction(write=True):
    with closing(connect()) as db, db:
        if not write:
            db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        # A writer queued before the freeze must check after obtaining SQLite's lock.
        require_open()
        yield db


def user(row):
    u = dict(row)
    for k in ("shops", "profile", "flags"):
        u[k] = json.loads(u[k])
    # users.login remains the unique casefolded lookup key, including for old accounts.
    u["login"] = u["profile"].pop("loginDisplay", u["login"])
    del u["password"]
    return u


def audit(db, who, stamp, op, target=None, details=None, nonce=None, fingerprint=None):
    db.execute(
        "INSERT INTO journal(uid,stamp,action,target,details,nonce,fingerprint) VALUES(?,?,?,?,?,?,?)",
        (who, stamp, op, target, dump(details or {}), nonce, fingerprint),
    )


class Work:
    def __init__(self, db, me, now=None):
        self.db = db
        self.now = int(time.time()) if now is None else now
        self.people = {r["id"]: user(r) for r in db.execute("SELECT * FROM users")}
        self.me = me
        self.u = self.people[me]
        self.role = self.u["role"]
        self.lead = self.role == "lead"
        self.trader = self.role in TRADERS
        # me is always the authenticated actor, even for delegated operations.
        self.cabinet = ""
        self.cache = {}
        self.original = {}
        self.details = {}

    def member(self, key, roles=()):
        p = self.people.get(key)
        require(p and p["enabled"] and (not roles or p["role"] in roles))
        return p

    def select_cabinet(self, key, market=""):
        require(self.lead)
        seller = self.member(key, TRADERS)
        require(not market or market in seller["shops"])
        self.cabinet = key

    @property
    def subject(self):
        return self.cabinet or self.me

    def includes(self, *parties):
        return not self.cabinet or self.cabinet in parties

    def shop(self, key, market):
        p = self.member(key, TRADERS)
        require(market in p["shops"])
        # A service checks its own binding. A seller must not address an
        # unpublished account by guessing its ID, even in a private room.
        require(self.lead or key == self.me or not p["temporary"])

    def feature(self, flag):
        return self.trader and flag in self.u["flags"]

    def of(self, kind):
        if kind not in self.cache:
            group = {}
            cursor = self.db.execute(
                "SELECT id,data FROM records WHERE kind=? ORDER BY rowid", (kind,)
            )
            # Batch SQLite reads separately from JSON decoding, in the same transaction.
            while rows := cursor.fetchmany(256):
                for key, raw in rows:
                    group[key] = json.loads(raw)
                    self.original[key] = raw
            self.cache[kind] = group
        return self.cache[kind]

    def get(self, kind, key):
        obj = self.of(kind).get(key)
        require(obj)
        return obj

    def new(self, kind, **fields):
        key = uid()
        self.of(kind)[key] = dict(id=key, at=self.now, **fields)
        return key

    def save(self, op, key, nonce, fingerprint):
        if self.cabinet:
            # Some actions also use their event as the audit payload. Do not
            # add audit-only metadata to the shared warehouse history.
            self.details = {**self.details, "cabinet": self.cabinet}
        changes = []
        for kind, group in self.cache.items():
            for ident, record in group.items():
                data = dump(record)
                if self.original.get(ident) != data:
                    self.db.execute(
                        "INSERT INTO records VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                        (ident, kind, data),
                    )
                    if kind == "position":
                        before = json.loads(self.original.get(ident, "{}"))
                        changes.append(
                            [kind, ident, before.get("physical", 0), record["physical"]]
                        )
                    else:
                        changes.append([kind, ident])
        audit(
            self.db,
            self.me,
            self.now,
            op,
            key,
            dict(changes=changes, **self.details),
            nonce,
            fingerprint,
        )
