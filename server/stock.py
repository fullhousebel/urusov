"""One physical pool. Reservations are derived, never copied between counters."""

import json
from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .accounts import Market
from .core import (
    TRADERS,
    Count,
    Day,
    Id,
    Money,
    Note,
    Qty,
    Text,
    Work,
    action,
    check,
    conflict,
    day,
    dump,
    require,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Item(Strict):
    sku: Text
    model: Text
    size: Annotated[str, Field(max_length=60)] = ""


class Line(Item):
    pieces: Qty | None = None
    boxes: Count = 0


Lines = Annotated[list[Line], Field(min_length=1, max_length=100)]


def item(p):
    return {k: p[k] for k in ("sku", "model", "size")}


def intake_allowed(w, b):
    return (w.lead and w.includes(b["owner"])) or w.me in (
        b["owner"],
        b["approve"],
        b["dispatch"],
    )


def contents(lines):
    check(all(x.pieces or x.boxes for x in lines), "Укажи штуки или короба")
    return [x.model_dump() for x in lines]


@action
def intake(
    w: Work,
    owner: Id,
    date: Day,
    lines: Lines,
    approve: Id | None = None,
    dispatch: Id | None = None,
):
    require(w.includes(owner) and (w.lead or w.me == owner))
    w.member(owner, TRADERS)
    day(date)
    if approve:
        w.member(approve, ("approve",))
    if dispatch:
        w.member(dispatch, ("dispatch",))
    return w.new(
        "batch",
        owner=owner,
        approve=approve,
        dispatch=dispatch,
        date=date,
        lines=contents(lines),
        history=[],
        state="pending" if approve else "approved" if dispatch else "transit",
        photos=[],
    )


STEPS = {
    "approve": ("pending", "approved", "approve"),
    "clarify": ("pending", "clarify", "approve"),
    "reject": ("pending", "rejected", "approve"),
    "revise": ("clarify", "pending", "owner"),
    "agree": ("approval", "approved", "owner"),
    "start": ("approved", "processing", "dispatch"),
    "prepare": ("processing", "ready", "dispatch"),
    "pickup": ("ready", "pickup", "lead"),
    "load": ("pickup", "transit", "dispatch"),
    "receive": ("transit", "received", "lead"),
}


@action
def advance(
    w: Work,
    key: Id,
    step: str,
    note: Note = "",
    lines: Lines | None = None,
    actual: list[Count] | None = None,
    window: Note = "",
):
    b = w.get("batch", key)
    require(w.includes(b["owner"]))
    check(step in STEPS)
    before, after, role = STEPS[step]
    require(w.lead or (role != "lead" and b[role] == w.me))
    conflict(b["state"] == before)
    if step in ("clarify", "reject"):
        check(note, "Укажи причину")
    check((actual is not None) == (step == "receive"))
    event = dict(step=step, by=w.me, at=w.now, note=note, window=window)
    if lines is not None:
        check(step in ("approve", "revise", "prepare", "load"))
        new = contents(lines)
        if new != b["lines"]:
            check(note, "Укажи причину изменения")
            event["previous"] = b["lines"]
            if step == "approve":
                after = "approval"
            if step in ("load", "prepare"):
                check([item(x) for x in new] == [item(x) for x in b["lines"]])
            b["lines"] = new
    if step == "receive":
        check(len(actual) == len(b["lines"]))
        for index, (line, n) in enumerate(zip(b["lines"], actual)):
            planned = line["pieces"]
            line.update(
                actual=n, difference=n - planned if planned is not None else None
            )
            if planned is not None and n != planned:
                check(note, "Укажи причину расхождения")
            if n:
                lot = w.new(
                    "position",
                    batch=key,
                    line=index,
                    owner=b["owner"],
                    holder=b["owner"],
                    physical=n,
                    **item(line),
                )
                line["lot"] = lot
                w.get("position", lot)["lot"] = lot
    if after == "approved" and not b["dispatch"]:
        after = "transit"
    b["state"] = after
    b["history"].append(event)
    w.details = event
    return key


def reserved_lines(w):
    for job in w.of("job").values():
        if job["state"] not in ("sent", "cancelled"):
            for line in job["lines"]:
                yield job, line


class StockIndex:
    """One read projection only. Never reuse across mutations of a Work."""

    def __init__(self, w):
        self.transfers = defaultdict(list)
        self.allocations = defaultdict(list)
        self.jobs = defaultdict(list)
        for t in w.of("transfer").values():
            if t.get("source"):
                self.transfers[t["source"]].append(t)
        for a in w.of("allocation").values():
            self.allocations[a["position"]].append(a)
        for job, line in reserved_lines(w):
            self.jobs[line["position"]].append((job, line))


def balance(w, p, *, display=False, index=None):
    """Only non-overlapping buckets count against the holder."""
    key = p["id"]
    if index is None:
        # Commands can change a reservation and check the same position again.
        transfers = w.of("transfer").values()
        allocations = w.of("allocation").values()
        lines = reserved_lines(w)
    else:
        transfers = index.transfers.get(key, ())
        allocations = index.allocations.get(key, ())
        lines = index.jobs.get(key, ())
    pending = sum(
        t["offered"]
        for t in transfers
        if t.get("source") == key and t["state"] == "pending"
    )
    listed = held = ordered = active = 0
    for a in allocations:
        if a["position"] == key:
            listed += a["listed"]
            held += a["held"]
    for job, line in lines:
        if line["position"] == key:
            if job["mode"] == "fbs":
                ordered += line["qty"]
            else:
                active += line["qty"]
    free = p["physical"] - listed - held - ordered - active - pending
    # A bad reservation must not make unrelated positions or alerts unreadable.
    if not display:
        conflict(free >= 0, "Недостаточно свободного товара. Проверь заказы и резервы")
    return dict(
        free=max(free, 0),
        **({"overreserved": -free} if free < 0 else {}),
        listed=listed,
        held=held,
        ordered=ordered,
        active=active,
        pending=pending,
    )


def own(w, key):
    p = w.get("position", key)
    require((w.trader or w.cabinet) and w.subject == p["holder"])
    return p


def available(w, p, n):
    conflict(
        n <= balance(w, p)["free"],
        "Недостаточно свободного товара. Проверь заказы и резервы",
    )


@action
def request_goods(w: Work, owner: Id, market: Market, product: Item, qty: Qty):
    w.shop(w.subject, market)
    require(w.subject != owner)
    person = w.member(owner, TRADERS)
    require(w.lead or not person["temporary"])
    return w.new(
        "transfer",
        owner=owner,
        recipient=w.subject,
        market=market,
        requested=qty,
        offered=0,
        taken=0,
        state="requested",
        hidden=[],
        **product.model_dump(),
    )


@action
def offer(
    w: Work,
    position: Id,
    recipient: Id,
    market: Market,
    qty: Qty,
    request: Id | None = None,
    cost: Money | None = None,
):
    p = own(w, position)
    require(
        (w.cabinet or w.feature("distribute"))
        and p["owner"] == w.subject
        and recipient != w.subject
    )
    require(cost is None or w.feature("cost"))
    w.shop(recipient, market)
    available(w, p, qty)
    if request:
        t = w.get("transfer", request)
        require(
            (t["owner"], t["recipient"], t["market"]) == (w.subject, recipient, market)
            and item(t) == item(p)
        )
        conflict(t["state"] == "requested" and t["requested"] >= qty)
    else:
        request = w.new(
            "transfer",
            owner=w.subject,
            recipient=recipient,
            market=market,
            requested=0,
            taken=0,
            hidden=[],
            **item(p),
        )
        t = w.get("transfer", request)
    if w.cabinet:
        t["authorizedBy"] = w.me
    t.update(state="pending", source=position, offered=qty, cost=cost, offeredAt=w.now)
    return request


CLOSED = ("cancelled", "declined", "short", "none")


@action
def decide(
    w: Work,
    key: Id,
    decision: Literal[
        "cancel", "short", "none", "accept", "decline", "reconsider", "hide"
    ],
):
    t = w.get("transfer", key)
    sender = w.subject == t["owner"]
    require(sender or w.subject == t["recipient"])
    state = t["state"]
    if decision == "hide":
        conflict(state in CLOSED)
        if w.subject not in t["hidden"]:
            t["hidden"].append(w.subject)
        return key
    if decision == "cancel":
        conflict(state == ("pending" if sender else "requested"))
        t.update(state="cancelled")
    elif decision in ("short", "none"):
        require(sender)
        conflict(state == "requested")
        t.update(state=decision)
    else:
        require(not sender)
        if decision == "reconsider":
            conflict(
                state == "declined" and w.now < t["decidedAt"] + 30,
                "Срок истёк. Нужна новая передача",
            )
        else:
            conflict(state == "pending")
        if decision == "decline":
            t.update(state="declined")
        else:
            p = w.get("position", t["source"])
            sender_flags = w.member(t["owner"])["flags"]
            if "authorizedBy" in t:
                w.member(t["authorizedBy"], ("lead",))
            else:
                require("distribute" in sender_flags)
            n = t["offered"]
            if state == "declined":
                available(w, p, n)
            t.update(state="accepted", taken=n)
            p["physical"] -= n
            t["position"] = w.new(
                "position",
                owner=t["owner"],
                holder=w.subject,
                lot=p["lot"],
                batch=p["batch"],
                transfer=key,
                physical=n,
                **item(p),
            )
            balance(w, p)
    t["decidedAt"] = w.now
    w.details = dict(decision=decision)
    return key


@action
def clear_closed(w: Work):
    require(w.trader)
    for t in w.of("transfer").values():
        if (
            w.subject in (t["owner"], t["recipient"])
            and t["state"] in CLOSED
            and w.subject not in t["hidden"]
        ):
            t["hidden"].append(w.subject)
    return w.subject


@action
def recall(w: Work, key: Id, qty: Qty):
    t = w.get("transfer", key)
    require(t["owner"] == w.subject)
    conflict(
        t["state"] == "accepted" and qty <= w.get("position", t["position"])["physical"]
    )
    t.update(recall=qty)
    return key


def preview(w, owner):
    result = {}
    for p in w.of("position").values():
        if p["owner"] == owner and p["holder"] == w.subject and owner != w.subject:
            n = balance(w, p)["free"]
            if n:
                result[p["id"]] = n
    return result


@action
def give_back(
    w: Work, owner: Id, amounts: dict[Id, Qty], all_free: bool, verified: bool
):
    require((w.trader or w.cabinet) and owner != w.subject)
    check(amounts and (all_free or len(amounts) == 1))
    check(verified, "Сверь карточки и новые заказы на обеих площадках")
    if all_free:
        conflict(amounts == preview(w, owner), "Остатки изменились. Проверь заново")
    for key, n in amounts.items():
        p = own(w, key)
        require(p["owner"] == owner)
        conflict(
            n <= balance(w, p)["free"],
            "Сними с продажи на площадке и проверь заказы. Занятое вернуть нельзя",
        )
        conflict(
            not any(
                a["position"] == key and a.get("reported", 0) > a["listed"]
                for a in w.of("allocation").values()
            ),
            "Сначала устрани расхождение с площадкой и запиши новую сверку",
        )
        t = w.get("transfer", p["transfer"])
        p["physical"] -= n
        w.get("position", p["lot"])["physical"] += n
        t["recall"] = max(0, t.get("recall", 0) - n)
    return w.new("back", holder=w.subject, owner=owner, amounts=amounts)


def verify_changes(w):
    """Check both ends of each modified stock record, including released reservations."""
    lots, keys = set(), set()
    for kind in (
        "batch",
        "position",
        "allocation",
        "job",
        "transfer",
        "back",
        "return",
    ):
        for key, row in w.cache.get(kind, {}).items():
            before = w.original.get(key)
            if before == dump(row):
                continue
            # Filling only a missing invoice on an already posted job has no
            # inventory delta. Any other difference still checks both lot versions.
            if (
                kind == "job"
                and row.get("state") == "sent"
                and row.get("invoice")
                and row["invoice"].get("decision")
                and before == dump(dict(row, invoice=None))
            ):
                continue
            for version in (row, json.loads(before) if before else {}):
                for part in (version, *version.get("lines", ())):
                    if part.get("lot"):
                        lots.add(part["lot"])
                    if part.get("position"):
                        keys.add(part["position"])
                if kind == "transfer" and version.get("source"):
                    keys.add(version["source"])
                keys.update(version.get("amounts", {}))
    for key in keys:
        lots.add(w.get("position", key)["lot"])
    if lots:
        verify_lots(w, lots)


def verify_lots(w, lots=None):
    """Without a scope, audit the entire warehouse. A lot includes all its holders."""
    positions = w.of("position")
    complete = lots is None
    if complete:
        lots = {p["lot"] for p in positions.values()}
    group = {k: p for k, p in positions.items() if p["lot"] in lots}
    totals, out, back = Counter(), Counter(), Counter()
    for key in lots:
        source = group.get(key)
        conflict(
            source and source["lot"] == key and source["holder"] == source["owner"]
        )
    for key, p in group.items():
        lot = p["lot"]
        source = group[lot]
        conflict(
            key == p["id"]
            and source["owner"] == p["owner"]
            and source["batch"] == p["batch"]
            and item(source) == item(p)
            and type(p["physical"]) is int
            and p["physical"] >= 0
        )
        totals[lot] += p["physical"]
        balance(w, p)

    seen = set()
    for a in w.of("allocation").values():
        if not complete and a["position"] not in group:
            continue
        pair = (a["position"], a["market"])
        conflict(
            a["position"] in group
            and pair not in seen
            and min(a["held"], a["listed"]) >= 0
        )
        seen.add(pair)
    for t in w.of("transfer").values():
        if t["state"] not in ("pending", "accepted"):
            continue
        if (
            not complete
            and t.get("source") not in group
            and t.get("position") not in group
        ):
            continue
        source = group.get(t.get("source"))
        conflict(
            source
            and source["holder"] == source["owner"] == t["owner"]
            and t["recipient"] != t["owner"]
            and t["offered"] > 0
            and item(t) == item(source)
        )
        if t["state"] == "pending":
            continue
        child = group.get(t["position"])
        conflict(
            child
            and child.get("transfer") == t["id"]
            and child["lot"] == t["source"]
            and child["holder"] == t["recipient"]
            and child["owner"] == t["owner"]
            and item(t) == item(child)
            and t["taken"] == t["offered"]
        )
    for row in w.of("back").values():
        for key, qty in row["amounts"].items():
            if complete or key in group:
                p = group.get(key)
                conflict(
                    p
                    and p.get("transfer")
                    and p["owner"] == row["owner"]
                    and p["holder"] == row["holder"]
                    and qty > 0
                )
                back[key] += qty
    for job in w.of("job").values():
        if job["state"] == "cancelled":
            continue
        for line in job["lines"]:
            key, lot = line["position"], line["lot"]
            if not complete and lot not in lots and key not in group:
                continue
            p = group.get(key)
            conflict(
                p
                and p["holder"] == job["shop"]
                and p["owner"] == line["owner"]
                and p["lot"] == lot
                and item(p) == item(line)
                and 0 <= line["returned"] <= line["qty"]
                and line["qty"] > 0
            )
            if job["state"] == "sent":
                totals[lot] += line["qty"] - line["returned"]
                # Customer returns go to the original owner, not the recipient.
                out[key] += line["qty"]
    for key, p in group.items():
        if key != p["lot"]:
            t = w.of("transfer").get(p.get("transfer"))
            conflict(
                t
                and t["state"] == "accepted"
                and t["position"] == key
                and p["physical"] + out[key] + back[key] == t["taken"],
                "Не сходится движение по передаче",
            )
    if complete:
        for batch in w.of("batch").values():
            if batch["state"] == "received":
                for index, line in enumerate(batch["lines"]):
                    if line["actual"]:
                        p = group.get(line.get("lot"))
                        conflict(
                            p and p["batch"] == batch["id"] and p.get("line") == index
                        )
    for key in lots:
        p = positions[key]
        batch = w.of("batch").get(p["batch"])
        conflict(
            batch
            and batch["owner"] == p["owner"]
            and batch["state"] == "received"
            and 0 <= p["line"] < len(batch["lines"])
        )
        line = batch["lines"][p["line"]]
        conflict(
            totals[key] == line["actual"]
            and line["lot"] == key
            and item(line) == item(p),
            "Движения партии не сходятся с приёмкой",
        )
