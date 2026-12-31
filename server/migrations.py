"""Reviewed SQLite formats. No automatic repair of an unknown existing database."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

VERSION = 2
# Version of the entire records.data contract. Historical payloads stay byte-exact.
# Reader 2 handles legacy rows, unpriced receipts and unsettled quantities.
RECORDS_VERSION = 2
READER = 2
SQL = Path(__file__).with_name("schema.sql").read_text()
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
CATALOG = """SELECT type,name,tbl_name,sql FROM sqlite_schema
             WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"""
# All four reviewed releases used user_version=1, with different SQL layouts.
LEGACY = {
    "7650ce2bec6666509f2abf5a9fdc260efd01e40cab8ef6de150bee1a060c40ba",  # 6425312
    "ed7c0c7f6c1c0b429715f3381d268b97ea4aba59cb3c5845b3579d3c84f65180",  # d80641f
    "72de7f9dca98021e454d6127520d60e50ad6b0b1b60a1c9083f02a198093b8a4",  # ebd68b7
    "2b8a907d891046fbaa622701f55930563752c5b5ab7e048ac34180b96b549816",  # a7fb981
}


def catalog(db):
    rows = [tuple(row) for row in db.execute(CATALOG)]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


with closing(sqlite3.connect(":memory:")) as reference:
    reference.executescript(SQL)
    CURRENT = catalog(reference)


def version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def validate(db, *, legacy=False, full=False):
    v = version(db)
    if legacy and v == 1 and catalog(db) in LEGACY:
        return
    if v != VERSION or (full and catalog(db) != CURRENT):
        raise RuntimeError("Неподдерживаемая версия или структура базы")
    rows = db.execute(
        "SELECT version,records_version,min_reader,checksum FROM migrations ORDER BY version"
    )
    if [tuple(row) for row in rows] != [(VERSION, RECORDS_VERSION, READER, CHECKSUM)]:
        raise RuntimeError("Несовместимый формат данных или журнал миграций")


def integrity(db):
    if (
        [r[0] for r in db.execute("PRAGMA integrity_check")] != ["ok"]
        or db.execute("PRAGMA foreign_key_check").fetchone()
        or db.execute(
            "SELECT 1 FROM records WHERE json_type(data)!='object' LIMIT 1"
        ).fetchone()
    ):
        raise ValueError("Проверка базы не пройдена")


def apply(db, *, fresh=False):
    """Caller owns BEGIN IMMEDIATE. executescript would commit it prematurely."""
    if not db.in_transaction:
        raise RuntimeError("Нужна транзакция миграции")
    if version(db) == VERSION:
        validate(db, full=True)
        return
    if fresh:
        if version(db) or db.execute("SELECT 1 FROM sqlite_schema").fetchone():
            raise RuntimeError("Нужна новая база")
    else:
        validate(db, legacy=True)
        integrity(db)
    statement = ""
    for line in SQL.splitlines(keepends=True):
        if not statement and (
            line.startswith("--") or line.strip() in ("BEGIN IMMEDIATE;", "COMMIT;")
        ):
            continue
        statement += line
        if not sqlite3.complete_statement(statement):
            continue
        db.execute(statement)
        statement = ""
    if statement.strip():
        raise ValueError("Незаконченная миграция")
    db.execute(
        "INSERT INTO migrations VALUES(?,?,?,?,?)",
        (VERSION, RECORDS_VERSION, READER, CHECKSUM, int(time.time())),
    )
    validate(db, full=True)
    integrity(db)
