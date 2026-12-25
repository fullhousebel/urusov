"""One physical pool. Reservations are derived, never copied between counters."""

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
    return w.lead or w.me in (b["owner"], b["approve"], b["dispatch"])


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
    require(w.lead or w.me == owner)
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


def balance(w, p):
    """Only non-overlapping buckets count against the holder."""
    key = p["id"]
    pending = sum(
        t["offered"]
        for t in w.of("transfer").values()
        if t.get("source") == key and t["state"] == "pending"
    )
    listed = held = ordered = active = 0
    for a in w.of("allocation").values():
        if a["position"] == key:
            listed += a["listed"]
            held += a["held"]
    for job in w.of("job").values():
        if job["state"] in ("sent", "cancelled"):
            continue
        for line in job["lines"]:
            if line["position"] == key:
                if job["mode"] == "fbs":
                    ordered += line["qty"]
                else:
                    active += line["qty"]
    free = p["physical"] - listed - held - ordered - active - pending
    conflict(free >= 0, "Недостаточно свободного товара. Проверь заказы и резервы")
    return dict(
        free=free,
        listed=listed,
        held=held,
        ordered=ordered,
        active=active,
        pending=pending,
    )


def own(w, key):
    p = w.get("position", key)
    require(w.trader and w.me == p["holder"])
    return p


def available(w, p, n):
    conflict(
        n <= balance(w, p)["free"],
        "Недостаточно свободного товара. Проверь заказы и резервы",
    )


@action
def request_goods(w: Work, owner: Id, market: Market, product: Item, qty: Qty):
    w.shop(w.me, market)
    require(w.me != owner)
    w.member(owner, TRADERS)
    return w.new(
        "transfer",
        owner=owner,
        recipient=w.me,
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
    require(w.feature("distribute") and p["owner"] == w.me and recipient != w.me)
    require(cost is None or w.feature("cost"))
    w.shop(recipient, market)
    available(w, p, qty)
    if request:
        t = w.get("transfer", request)
        require(
            (t["owner"], t["recipient"], t["market"]) == (w.me, recipient, market)
            and item(t) == item(p)
        )
        conflict(t["state"] == "requested" and t["requested"] >= qty)
    else:
        request = w.new(
            "transfer",
            owner=w.me,
            recipient=recipient,
            market=market,
            requested=0,
            taken=0,
            hidden=[],
            **item(p),
        )
        t = w.get("transfer", request)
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
    sender = w.me == t["owner"]
    require(sender or w.me == t["recipient"])
    state = t["state"]
    if decision == "hide":
        conflict(state in CLOSED)
        if w.me not in t["hidden"]:
            t["hidden"].append(w.me)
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
            require("distribute" in w.member(t["owner"])["flags"])
            n = t["offered"]
            if state == "declined":
                available(w, p, n)
            t.update(state="accepted", taken=n)
            p["physical"] -= n
            t["position"] = w.new(
                "position",
                owner=t["owner"],
                holder=w.me,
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
            w.me in (t["owner"], t["recipient"])
            and t["state"] in CLOSED
            and w.me not in t["hidden"]
        ):
            t["hidden"].append(w.me)
    return w.me


@action
def recall(w: Work, key: Id, qty: Qty):
    t = w.get("transfer", key)
    require(t["owner"] == w.me)
    conflict(
        t["state"] == "accepted" and qty <= w.get("position", t["position"])["physical"]
    )
    t.update(recall=qty)
    return key


def preview(w, owner):
    result = {}
    for p in w.of("position").values():
        if p["owner"] == owner and p["holder"] == w.me and owner != w.me:
            n = balance(w, p)["free"]
            if n:
                result[p["id"]] = n
    return result


@action
def give_back(
    w: Work, owner: Id, amounts: dict[Id, Qty], all_free: bool, verified: bool
):
    require(w.trader and owner != w.me)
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
    return w.new("back", holder=w.me, owner=owner, amounts=amounts)


def verify_lots(w):
    """Conservation across all holders, checked before committing inventory changes."""
    if (
        not {"position", "allocation", "job", "transfer", "back", "return"}
        & w.cache.keys()
    ):
        return
    positions = w.of("position")
    totals = {}
    for p in positions.values():
        key = p["lot"]
        source = positions[key]
        conflict(
            source["owner"] == p["owner"]
            and source["holder"] == p["owner"]
            and item(source) == item(p)
        )
        totals[key] = totals.get(key, 0) + p["physical"]
        if w.original.get(p["id"]) != dump(p):
            balance(w, p)
    for job in w.of("job").values():
        if job["state"] == "sent":
            for line in job["lines"]:
                totals[line["lot"]] += line["qty"] - line["returned"]
    for key, n in totals.items():
        p = positions[key]
        line = w.get("batch", p["batch"])["lines"][p["line"]]
        conflict(
            n == line["actual"] and line["lot"] == key,
            "Движения партии не сходятся с приёмкой",
        )
