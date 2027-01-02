"""One-way logical projection. No SQLite pages, account secrets or free text."""

import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

from . import accounts, documents, migrations
from .contracts import MARKETS, check, require
from .core import dump, uid

MAX_BYTES = 64 * 1024 * 1024
LIFETIME = 86400
GRANT_TTL = 300
ROLES = ("lead", "seller", "owner", "approve", "dispatch")
EXCLUDED = {"message", "room", "feedback", "grant", "market_coverage"}
# A schema applies at one level only. No unfiltered nested dicts or arrays.
ITEM = dict(sku="label", model="label", size="label")
LINE = dict(
    ITEM,
    position="id",
    owner="id",
    lot="id",
    pieces=int,
    boxes=int,
    actual=int,
    difference=int,
    qty=int,
    returned=int,
    fromHeld=int,
)
CHARGE = dict(rate="id", price=int, qty=int, discount=int, total=int)
BILL = dict(services=[CHARGE], delivery=CHARGE, total=int, due="day", decision="id")
STATE = set(
    "pending approved clarify rejected approval processing ready pickup transit received requested accepted declined short none cancelled confirmed ordered packing delivery sent".split()
)
EVENT = dict(
    step=set(
        "approve clarify reject revise agree start prepare pickup load receive next plan request_cancel approve_cancel deny_cancel cancel accepted cancelled partial late_cancel local_cancel_conflict".split()
    ),
    by="actor",
    at=int,
    state=STATE,
    previous="previous",
)
MARKET = set(MARKETS)
MODE = {"fbs", "fbo"}
SCOPE = dict(shop="id", market=MARKET, model="label", size="label", box="label")
FIELDS = {
    "batch": dict(
        owner="id",
        approve="id",
        dispatch="id",
        date="day",
        lines=[LINE],
        history=[EVENT],
        state=STATE,
    ),
    "position": dict(
        ITEM,
        owner="id",
        holder="id",
        batch="id",
        line=int,
        lot="id",
        transfer="id",
        physical=int,
    ),
    "allocation": dict(
        position="id",
        market=MARKET,
        held=int,
        listed=int,
        reported=int,
        checked=int,
        status={"listed", "unknown", "missing", "unlisted", "exists", "absent"},
    ),
    "transfer": dict(
        ITEM,
        owner="id",
        recipient="id",
        authorizedBy="id",
        market=MARKET,
        requested=int,
        offered=int,
        taken=int,
        state=STATE,
        source="id",
        position="id",
        hidden=["id"],
        cost=int,
        offeredAt=int,
        decidedAt=int,
        recall=int,
    ),
    "back": dict(holder="id", owner="id", amounts="amounts"),
    "job": dict(
        shop="id",
        market=MARKET,
        mode=MODE,
        ref="ref",
        externalRef="ref",
        destination="label",
        state=STATE,
        lines=[LINE],
        billingItems=[LINE],
        cancellation=bool,
        history=[EVENT],
        internal=bool,
        partial=bool,
        parentJob="id",
        planned="day",
        sent=int,
        cancelled=int,
        lateCancel=int,
        cancelSeen=int,
        review=bool,
        received=bool,
        discovered=bool,
        box="label",
        boxes=int,
        source={"api", "manual"},
        invoice=BILL,
    ),
    "return": dict(
        ITEM,
        job="id",
        index=int,
        reference="ref",
        qty=int,
        owner="id",
        lot="id",
        shop="id",
        market=MARKET,
        mode=MODE,
    ),
    "receipt": dict(
        shop="id",
        market=MARKET,
        mode=MODE,
        seller="label",
        warehouse="warehouse",
        reference="ref",
        accepted=int,
        quantities="units",
        declared="units",
        boxes=["label"],
        job="id",
        posted="id",
        destination="label",
        cancelledJob="id",
        cancelSeen=int,
        items=[LINE],
        billingItems=[LINE],
        candidates=["id"],
        invoice=BILL,
        issues=[
            set(
                "product mapping reserve stock ambiguous lot_balance late_order tariff".split()
            )
        ],
        mappingBlocked=["external"],
        mappingVersions="versions",
        mappingHistory=[
            dict(
                external="external",
                revision=int,
                previous=ITEM,
                corrected=ITEM,
                effective_from="timestamp",
                decision=int,
                at=int,
            )
        ],
        decision="id",
    ),
    "rate": dict(service={"unit", "box"}, scope=SCOPE, price=int, active=bool),
    "discount": dict(shop="id", market=MARKET, unit=int, box=int),
    "payment": dict(
        shop="id", market=MARKET, announced=int, received=int, confirmed=int, by="id"
    ),
    "group": dict(ITEM, owner="id", name="label"),
    "price_decision": dict(
        author="id",
        receipt="id",
        before=dict(
            key="id",
            lines=[LINE],
            discount=int,
            discountId="id",
            effective=int,
            month="month",
            shop="id",
            market=MARKET,
            ref="ref",
            service={"unit"},
        ),
        after=BILL,
    ),
    "calculation": dict(
        capacity=int,
        truck=[int],
        box=[int],
        boxes=int,
        units=int,
        trips=int,
        total=int,
        transport=int,
        packaging=int,
        labels=int,
        tape=int,
        rent=int,
        other=int,
    ),
}


class Projection:
    def __init__(self):
        self.ids = {}
        self.labels = {}

    def ident(self, value):
        check(isinstance(value, str) and re.fullmatch("[0-9a-f]{24}", value))
        if value not in self.ids:
            self.ids[value] = uid()
        return self.ids[value]

    def value(self, spec, raw, name):
        if raw is None:
            return None
        if spec is int or spec is bool:
            check(type(raw) is spec)
            return raw
        if isinstance(spec, dict):
            check(type(raw) is dict)
            return {
                k: self.value(rule, raw[k], k) for k, rule in spec.items() if k in raw
            }
        if isinstance(spec, list):
            check(type(raw) is list)
            return [self.value(spec[0], x, name) for x in raw]
        if isinstance(spec, set):
            check(isinstance(raw, str) and raw in spec)
            return raw
        if spec == "previous":
            return self.value([LINE] if type(raw) is list else "id", raw, name)
        if spec == "actor" and raw == "api":
            return "api"
        if spec in ("id", "actor"):
            return self.ident(raw)
        if spec == "amounts":
            return {self.ident(k): self.value(int, v, name) for k, v in raw.items()}
        if spec == "versions":
            return {
                self.value("external", k, name): self.value(int, v, name)
                for k, v in raw.items()
            }
        if spec == "external":
            return self.value("label", raw, "external")
        if spec == "timestamp":
            check(re.fullmatch(r"[0-9T.:+Z-]+", raw))
            stamp = datetime.fromisoformat(raw)
            check(stamp.tzinfo)
            return stamp.isoformat()
        if spec == "units":
            check(type(raw) is list)
            return [
                [self.value("label", sku, "external"), self.value(int, n, name)]
                for sku, n in raw
            ]
        if spec in ("day", "month"):
            day = raw + "-01" if spec == "month" else raw
            check(date.fromisoformat(day).isoformat() == day)
            return raw
        check(spec in ("label", "ref", "warehouse"))
        check(type(raw) is (int if spec == "warehouse" else str))
        if raw == "":
            return ""
        key = (name if spec == "label" else spec, raw)
        number = self.labels.setdefault(key, len(self.labels) + 1)
        if spec == "warehouse":
            return number
        return ("R" if spec == "ref" else "T") + str(number)

    def record(self, kind, row):
        check(kind in FIELDS)
        clean = self.value(dict(id="id", at=int, **FIELDS[kind]), row, kind)
        if kind == "batch":
            clean["photos"] = []
        if kind == "price_decision":
            clean["reason"] = "Скрыто"
        return clean

    def user(self, row):
        check(row["role"] in ROLES and row["enabled"] in (0, 1))
        markets = json.loads(row["shops"])
        flags = json.loads(row["flags"])
        check(type(markets) is dict and set(markets) <= MARKET)
        check(type(flags) is list and set(flags) <= {"cost", "demand", "distribute"})
        return dict(
            id=self.ident(row["id"]),
            role=row["role"],
            enabled=row["enabled"],
            pending=bool(row["temporary"]),
            markets=list(markets),
            flags=flags,
        )


@contextmanager
def source(path):
    path = Path(path)
    check(path.is_absolute() and path.is_file() and not path.is_symlink())
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        check(db.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION)
        # Bookworm SQLite 3.40 does not mark JSON index expressions as
        # innocuous. Load and compare the schema catalogue in this pinned
        # read-only snapshot before disabling trust for every data query.
        catalog = """SELECT type,name,tbl_name,sql FROM sqlite_schema
                     WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"""
        actual = [tuple(row) for row in db.execute(catalog)]
        db.execute("PRAGMA trusted_schema=OFF")
        check(db.execute("PRAGMA trusted_schema").fetchone()[0] == 0)
        with closing(sqlite3.connect(":memory:")) as clean:
            clean.executescript(Path(__file__).with_name("schema.sql").read_text())
            check(
                actual == clean.execute(catalog).fetchall(),
                "Неизвестная схема источника",
            )
        migrations.validate(db)
        yield db


def export(path):
    projection = Projection()
    with source(path) as db:
        captured = int(time.time())
        users = [
            projection.user(row)
            for row in db.execute(
                "SELECT id,role,enabled,temporary,shops,flags FROM users ORDER BY rowid"
            )
        ]
        check(
            sum(
                u["role"] == "lead" and u["enabled"] and not u["pending"] for u in users
            )
            == 1
        )
        records = []
        for key, kind, data in db.execute(
            "SELECT id,kind,data FROM records ORDER BY rowid"
        ):
            if kind in EXCLUDED:
                continue
            row = json.loads(data, object_pairs_hook=documents.unique_fields)
            check(row["id"] == key)
            records.append([kind, projection.record(kind, row)])
    packet = dump(
        dict(version=1, captured=captured, users=users, records=records)
    ).encode()
    check(len(packet) <= MAX_BYTES)
    return packet


def authorize(path, login, password, generation):
    """Trusted side only. A single local attempt per operator-authorised invocation."""
    check(re.fullmatch("[a-f0-9]{64}", generation))
    with source(path) as db:
        row = db.execute("SELECT * FROM users WHERE role='lead'").fetchone()
        now = int(time.time())
        require(
            row
            and row["enabled"]
            and not row["temporary"]
            and (not row["expires"] or row["expires"] > now)
            and row["login"] == accounts.login_name(login, legacy=True)
            and accounts.matches(password, row["password"])
            and documents.ready(documents.current(db, row["id"]))
        )
    code = secrets.token_urlsafe(24)
    return code, dict(generation=generation, issued=now, proof=accounts.digest(code))
