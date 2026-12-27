from typing import Annotated, Literal

from pydantic import Field

from .accounts import Market
from .core import Count, Day, Id, Qty, Text, Work, action, check, conflict, day, require
from .stock import Strict, balance, item, own


def allocation(w, key, market):
    for a in w.of("allocation").values():
        if a["position"] == key and a["market"] == market:
            return a
    return w.get(
        "allocation", w.new("allocation", position=key, market=market, held=0, listed=0)
    )


@action
def allocate(
    w: Work,
    position: Id,
    market: Market,
    bucket: Literal["held", "listed"],
    qty: Count,
    previous: Count,
    verified: bool,
):
    p = own(w, position)
    w.shop(w.me, market)
    a = allocation(w, position, market)
    conflict(a[bucket] == previous)
    if bucket == "listed":
        check(verified, "Сверь продажу и новые заказы на площадке")
        a.update(checked=w.now, reported=qty, status="listed" if qty else "unknown")
    a[bucket] = qty
    balance(w, p)
    w.details = dict(previous=previous, qty=qty, bucket=bucket)
    return a["id"]


@action
def reconcile(
    w: Work,
    position: Id,
    market: Market,
    reported: Count,
    status: Literal["listed", "offline", "absent", "unknown"],
):
    own(w, position)
    w.shop(w.me, market)
    a = allocation(w, position, market)
    check(status == "unknown" or (reported > 0) == (status == "listed"))
    a.update(reported=reported, status=status, checked=w.now)
    return a["id"]


class Selection(Strict):
    position: Id
    qty: Qty
    held: Count = 0


@action
def shipment(
    w: Work,
    shop: Id,
    market: Market,
    mode: Literal["fbs", "fbo"],
    lines: Annotated[list[Selection], Field(min_length=1, max_length=100)],
    destination: Text | None = None,
    ref: Text | None = None,
):
    if mode == "fbs":
        require(w.lead)
        check(ref)
        conflict(
            not any(
                r["mode"] == mode
                and r["market"] == market
                and r.get("shop") == shop
                and r["reference"] == ref
                for r in w.of("receipt").values()
            ),
            "Отгрузка уже учтена",
        )
    else:
        require(w.me == shop)
        check(ref is None, "Номер заявки присвоит склад")
    w.shop(shop, market)
    check(len(set(x.position for x in lines)) == len(lines))
    check((mode == "fbo") == bool(destination), "Укажи направление ФБО")
    conflict(
        ref is None
        or not any(
            (j["shop"], j["market"], j["mode"], j["ref"]) == (shop, market, mode, ref)
            for j in w.of("job").values()
        ),
        "Этот номер уже записан. Сверь исходную заявку",
    )
    rows = []
    for x in lines:
        p = w.get("position", x.position)
        require(p["holder"] == shop)
        a = allocation(w, x.position, market)
        if mode == "fbs":
            conflict(not x.held and x.qty <= a["listed"], "Проверь выделенное на ФБС")
            a["listed"] -= x.qty
            a.pop("reported", None)
            a.pop("status", None)
        else:
            conflict(x.held <= min(a["held"], x.qty), "Проверь отложенное на ФБО")
            a["held"] -= x.held
        rows.append(
            dict(
                position=x.position,
                qty=x.qty,
                fromHeld=x.held,
                owner=p["owner"],
                lot=p["lot"],
                returned=0,
                **item(p),
            )
        )
    key = w.new(
        "job",
        shop=shop,
        market=market,
        ref=ref,
        destination=destination,
        mode=mode,
        state="ordered" if mode == "fbs" else "pending",
        lines=rows,
        cancellation=False,
        history=[],
    )
    if mode == "fbo":
        w.get("job", key).update(ref="ФБО-" + key[:12].upper(), internal=True)
    for x in lines:
        balance(w, w.get("position", x.position))
    return key


STAGES = {
    "fbs": ["ordered", "packing", "delivery"],
    "fbo": ["pending", "confirmed", "packing", "ready"],
}


@action
def progress(
    w: Work,
    key: Id,
    expected: str,
    step: Literal[
        "next",
        "plan",
        "request_cancel",
        "approve_cancel",
        "deny_cancel",
        "cancel",
    ],
    planned: Day | None = None,
    relist: bool = False,
):
    j = w.get("job", key)
    require(w.lead or (j["mode"] == "fbo" and j["shop"] == w.me))
    fbo = j["mode"] == "fbo"
    conflict(
        not j.get("received") and j["state"] == expected and expected != "cancelled"
    )
    check(not relist or step == "cancel")
    if expected == "sent":
        conflict(
            not fbo
            and step == "cancel"
            and "lateCancel" not in j
            and "cancelSeen" not in j
        )
        j["lateCancel"] = w.now
    elif j["cancellation"]:
        require(w.lead)
        conflict(step in ("approve_cancel", "deny_cancel"))
        if step == "approve_cancel":
            j.update(state="cancelled", cancelled=w.now)
        j["cancellation"] = False
    elif step == "request_cancel":
        require(fbo and j["shop"] == w.me)
        j["cancellation"] = True
    elif step == "cancel":
        require(not fbo)
        j.update(state="cancelled", cancelled=w.now)
        if relist:
            for line in j["lines"]:
                a = allocation(w, line["position"], j["market"])
                a["listed"] += line["qty"]
                a.pop("reported", None)
                a.pop("status", None)
    elif step == "plan":
        require(w.lead and fbo)
        check(planned)
        day(planned)
        j["planned"] = planned
    else:
        require(w.lead)
        stages = STAGES[j["mode"]]
        # Warehouse preparation can never post stock movements or invoices.
        require(step == "next")
        conflict(expected in stages[:-1], "Ожидаем фактическую приёмку площадки")
        j["state"] = stages[stages.index(expected) + 1]
    j["history"].append(dict(step=step, by=w.me, at=w.now, state=j["state"]))
    return key


@action
def returned(w: Work, key: Id, index: Count, qty: Qty, reference: Text, usable: bool):
    require(w.lead)
    j = w.get("job", key)
    conflict(j["state"] == "sent" and index < len(j["lines"]))
    check(usable, "Повреждённое и неопознанное требует отдельной сверки")
    line = j["lines"][index]
    conflict(qty + line["returned"] <= line["qty"], "Больше, чем сдано")
    conflict(
        not any(
            r["job"] == key and r["index"] == index and r["reference"] == reference
            for r in w.of("return").values()
        ),
        "Возврат уже принят",
    )
    line["returned"] += qty
    w.get("position", line["lot"])["physical"] += qty
    return w.new(
        "return",
        job=key,
        index=index,
        reference=reference,
        qty=qty,
        owner=line["owner"],
        lot=line["lot"],
        shop=j["shop"],
        market=j["market"],
        mode=j["mode"],
        **item(line),
    )
