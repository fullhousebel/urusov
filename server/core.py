"""Transactional unit of work. Records never cross the warehouse database boundary."""

import json
import os
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import ConfigDict, Field, StringConstraints, validate_call

MSK = ZoneInfo("Europe/Moscow")
Id = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{24}$")]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)]
Qty = Annotated[int, Field(ge=1, le=999999)]
Count = Annotated[int, Field(ge=0, le=999999)]
Money = Annotated[int, Field(ge=0, le=999999999)]
Day = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
MARKETS = ("Ozon", "Wildberries")
TRADERS = ("seller", "owner")
FACTORY = ("approve", "dispatch")
ACTIONS = {}


class Problem(Exception):
    def __init__(self, msg="Действие недоступно", status=403):
        self.msg, self.status = msg, status


def require(test, msg="Действие недоступно", status=403):
    if not test:
        raise Problem(msg, status)


def check(test, msg="Проверь данные"):
    require(test, msg, 422)


def conflict(test, msg="Состояние изменилось. Обнови данные"):
    require(test, msg, 409)


def day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Problem("Проверь дату", 422)


def when(ts):
    return datetime.fromtimestamp(ts, MSK)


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


def connect(create=False):
    p = database()
    if not create and not p.is_file():
        raise RuntimeError("Сначала выполни init")
    db = sqlite3.connect(p, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA user_version").fetchone()[0] not in (
        (0, 1) if create else (1,)
    ):
        db.close()
        raise RuntimeError("Проверь версию базы")
    return db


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
    database().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(connect(True)) as db:
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='records'"
        ).fetchone():
            conflict(
                not fbs_inventory(db)["conflicts"],
                "Конфликт записей ФБС. Выполни python -m server check-fbs",
            )
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(Path(__file__).with_name("schema.sql").read_text())


@contextmanager
def transaction(write=True):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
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
        self.cache = {}
        self.original = {}
        self.details = {}

    def member(self, key, roles=()):
        p = self.people.get(key)
        require(p and p["enabled"] and (not roles or p["role"] in roles))
        return p

    def shop(self, key, market):
        p = self.member(key, TRADERS)
        require(market in p["shops"] and not p["temporary"])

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
