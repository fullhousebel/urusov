from collections import defaultdict
from datetime import timedelta
from itertools import permutations
from typing import Annotated, Literal

from pydantic import Field

from .accounts import Market
from .core import (
    TRADERS,
    Id,
    Money,
    Qty,
    Text,
    Work,
    action,
    check,
    conflict,
    require,
    when,
)

Service = Literal["unit", "box"]
Percent = Annotated[int, Field(ge=0, le=100)]


@action
def tariff(
    w: Work,
    service: Service,
    price: Money | None,
    shop: Id | None = None,
    market: Market | None = None,
    model: Text | None = None,
    size: Text | None = None,
    box: Text | None = None,
):
    require(w.lead)
    if shop:
        w.member(shop, TRADERS)
        if market:
            w.shop(shop, market)
    check((not size or model) and (not box or service == "box"))
    scope = {
        k: v
        for k, v in dict(
            shop=shop, market=market, model=model, size=size, box=box
        ).items()
        if v is not None
    }
    for r in w.of("rate").values():
        if r["service"] == service and r["scope"] == scope and r["active"]:
            r.update(active=False)
    return w.new(
        "rate", service=service, scope=scope, price=price, active=price is not None
    )


@action
def discount(w: Work, shop: Id, market: Market, unit: Percent, box: Percent):
    require(w.lead)
    w.shop(shop, market)
    return w.new("discount", shop=shop, market=market, unit=unit, box=box)


def price(rates, job, lines, service, n, discount, box=None):
    candidates = []
    for r in rates:
        if r["price"] is None or r["service"] != service:
            continue
        for line in lines:
            values = dict(
                shop=job["shop"],
                market=job["market"],
                model=line["model"],
                size=line["size"],
                box=box,
            )
            if values.items() >= r["scope"].items():
                candidates.append(r)
                break
    # Nested scopes refine a rate. Never choose between intersecting exceptions.
    matches = [
        r
        for r in candidates
        if all(r["scope"].items() >= other["scope"].items() for other in candidates)
    ]
    conflict(
        len(matches) == 1, "Руководителю нужно указать однозначный тариф на услугу"
    )
    r = matches[0]
    amount = n * r["price"] * (100 - discount)
    conflict(
        amount % 100 == 0, "Сумма меньше точности копейки. Уточни тариф или скидку"
    )
    return dict(
        rate=r["id"], price=r["price"], discount=discount, qty=n, total=amount // 100
    )


def invoice(w, job, boxes, box, accepted):
    # Tariff revisions (including removal via price=None) are append-only.
    # Row order breaks ties between edits within a single second.
    rates = {}
    for rate in w.of("rate").values():
        if rate["at"] <= accepted:
            rates[rate["service"], tuple(sorted(rate["scope"].items()))] = rate

    d = {"unit": 0, "box": 0}
    for x in w.of("discount").values():
        if x["at"] <= accepted and (x["shop"], x["market"]) == (
            job["shop"],
            job["market"],
        ):
            d = x
    services = [
        price(rates.values(), job, [line], "unit", line["qty"], d["unit"])
        for line in job["lines"]
    ]
    delivery = (
        price(rates.values(), job, job["lines"], "box", boxes, d["box"], box)
        if boxes
        else None
    )
    total = sum(s["total"] for s in services) + (delivery["total"] if delivery else 0)
    actual = when(accepted).date()
    due = (
        actual
        if delivery
        else (actual.replace(day=28) + timedelta(days=4)).replace(day=1)
    )
    return dict(services=services, delivery=delivery, total=total, due=str(due))


@action
def payment(w: Work, market: Market, amount: Money):
    w.shop(w.me, market)
    check(amount > 0)
    return w.new("payment", shop=w.me, market=market, announced=amount)


@action
def confirm(w: Work, key: Id, received: Money):
    require(w.lead)
    p = w.get("payment", key)
    conflict("received" not in p)
    p.update(received=received, confirmed=w.now, by=w.me)
    return key


@action
def calculation(
    w: Work,
    capacity: Qty | None,
    truck: list[Qty],
    box: list[Qty],
    boxes: Qty,
    units: Qty,
    transport: Money,
    packaging: Money,
    labels: Money,
    tape: Money,
    rent: Money,
    other: Money,
):
    require(w.lead)
    if capacity is None:
        check(len(truck) == len(box) == 3)
        capacity = max(
            (truck[0] // a) * (truck[1] // b) * (truck[2] // c)
            for a, b, c in permutations(box)
        )
        check(0 < capacity <= 999999, "Проверь размеры и единицы измерения")
    else:
        check(not truck and not box)
    trips = (boxes + capacity - 1) // capacity
    total = trips * transport + packaging + labels + tape + rent + other
    return w.new(
        "calculation",
        capacity=capacity,
        truck=truck,
        box=box,
        boxes=boxes,
        units=units,
        trips=trips,
        total=total,
        transport=transport,
        packaging=packaging,
        labels=labels,
        tape=tape,
        rent=rent,
        other=other,
    )


def month(ts):
    return when(ts).strftime("%Y-%m")


def statements(w, jobs, payments):
    grouped = defaultdict(
        lambda: defaultdict(
            lambda: dict(
                billed=0, paid=0, fbs=0, fbo=0, boxes=0, shipments=[], payments=[]
            )
        )
    )
    for shop, p in w.people.items():
        if w.lead or shop == w.me:
            for market in p["shops"]:
                grouped[shop, market][month(w.now)]
    for j in jobs:
        if j["state"] != "sent":
            continue
        m = grouped[j["shop"], j["market"]][month(j["sent"])]
        if j["invoice"] is not None:
            m["billed"] += j["invoice"]["total"]
        m[j["mode"]] += sum(l["qty"] for l in j["lines"])
        m["boxes"] += j["boxes"]
        m["shipments"].append(j["id"])
    for p in payments:
        if "received" in p:
            m = grouped[p["shop"], p["market"]][month(p["confirmed"])]
            m["payments"].append(p["id"])
            m["paid"] += p["received"]
    rows = []
    for (shop, market), months in grouped.items():
        carry = 0
        for period, m in sorted(months.items()):
            m["opening"] = carry
            carry += m["billed"] - m["paid"]
            rows.append(
                dict(shop=shop, market=market, month=period, closing=carry, **m)
            )
    return rows
