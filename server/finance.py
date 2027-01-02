import hmac
import secrets
from collections import defaultdict
from datetime import timedelta
from itertools import permutations
from typing import Annotated, Literal

from pydantic import Field

from .accounts import Market, digest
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
    dump,
    require,
    when,
)
from .market_coverage import source_problem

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
    require(w.includes(shop))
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
    require(w.includes(shop))
    w.shop(shop, market)
    return w.new("discount", shop=shop, market=market, unit=unit, box=box)


def price_options(rates, job, lines, service, box=None):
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
    # More specific scopes override their ancestors. Incomparable scopes need a decision.
    return [
        r
        for r in candidates
        if not any(other["scope"].items() > r["scope"].items() for other in candidates)
    ]


def charge(options, n, discount, choice=None):
    if not options:
        conflict(type(choice) is int, "Нет тарифа на дату сдачи")
        rate = dict(id=None, price=choice)
    elif len(options) > 1:
        rate = next((r for r in options if r["id"] == choice), None)
        conflict(rate, "Пересекаются условия тарифов")
    else:
        check(choice is None, "Нельзя менять определённую ставку")
        rate = options[0]
    amount = n * rate["price"] * (100 - discount)
    conflict(amount % 100 == 0, "Получилась доля копейки. Округление не согласовано")
    return dict(
        rate=rate["id"],
        price=rate["price"],
        discount=discount,
        qty=n,
        total=amount // 100,
    )


def historical_terms(w, job, accepted):
    # Row order breaks ties between edits within a single second.
    rates = {}
    for rate in w.of("rate").values():
        key = rate["service"], tuple(sorted(rate["scope"].items()))
        if rates.get(key, {}).get("at", 0) <= rate["at"] <= accepted:
            rates[key] = rate
    discount = {"unit": 0, "box": 0, "at": 0}
    for x in w.of("discount").values():
        if discount["at"] <= x["at"] <= accepted and (x["shop"], x["market"]) == (
            job["shop"],
            job["market"],
        ):
            discount = x
    return rates.values(), discount


def invoice(w, job, boxes, box, accepted, choices=None):
    rates, d = historical_terms(w, job, accepted)
    if choices is None:
        choices = [None] * len(job["lines"])
    check(len(choices) == len(job["lines"]))
    services = [
        charge(
            price_options(rates, job, [line], "unit"), line["qty"], d["unit"], choice
        )
        for line, choice in zip(job["lines"], choices, strict=True)
    ]
    delivery = (
        charge(price_options(rates, job, job["lines"], "box", box), boxes, d["box"])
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


def pricing_review(w, r):
    """Quote only the original FBS receipt. No caller-supplied shop, lines or time."""
    require(w.lead)
    if not (
        r["mode"] == "fbs"
        and r["accepted"]
        and "tariff" in r.get("issues", ())
        and r.get("items")
        and not source_problem(w, r)
        and not r.get("mappingBlocked")
        and not r.get("decision")
        and [line["qty"] for line in r["items"]] == [qty for _, qty in r["quantities"]]
    ):
        return None
    target = w.of("job").get(r["posted"]) if r["posted"] else r
    if not target or target.get("invoice") is not None:
        return None
    if r["posted"] and not (
        target["state"] == "sent"
        and target.get("source") == "api"
        and (
            target["shop"],
            target["market"],
            target["mode"],
            target["ref"],
            target["sent"],
        )
        == (r["shop"], r["market"], r["mode"], r["reference"], r["accepted"])
    ):
        return None
    rates, discount = historical_terms(w, r, r["accepted"])
    rows = []
    for line in r["items"]:
        options = price_options(rates, r, [line], "unit")
        if not options:
            status = "missing"
        elif len(options) > 1:
            status = "conflict"
        elif line["qty"] * options[0]["price"] * (100 - discount["unit"]) % 100:
            status = "fraction"
        else:
            status = "fixed"
        rows.append(
            dict(
                **line,
                status=status,
                options=[
                    dict(id=o["id"], scope=o["scope"], price=o["price"])
                    for o in options
                ],
            )
        )
    revision = digest(dump([w.me, r, target, rows, discount]))
    return dict(
        key=r["id"],
        revision=revision,
        lines=rows,
        discount=discount["unit"],
        discountId=discount.get("id"),
        effective=r["accepted"],
        month=month(r["accepted"]),
        shop=r["shop"],
        market=r["market"],
        ref=r["reference"],
        service="unit",
    )


Choices = list[Money | Id | None]
# A restart invalidates pending previews. Confirmed documents survive in SQLite.
_PREVIEW_KEY = secrets.token_bytes(32)


def _quote(w, key, revision, choices, reason):
    require(w.lead)
    r = w.get("receipt", key)
    require(w.includes(r.get("shop")))
    review = pricing_review(w, r)
    conflict(
        review and review["revision"] == revision, "Расчёт изменился. Открой его заново"
    )
    conflict(
        any(x["status"] in ("missing", "conflict") for x in review["lines"]),
        "Нет доступной корректировки. Проверь точность суммы или повтори сверку",
    )
    bill = invoice(
        w,
        dict(shop=r["shop"], market=r["market"], lines=r["items"]),
        0,
        None,
        r["accepted"],
        choices,
    )
    approval = hmac.digest(
        _PREVIEW_KEY, dump([review, reason, choices, bill]).encode(), "sha256"
    ).hex()
    return dict(before=review, after=bill, reason=reason, approval=approval)


@action
def preview_fbs_price(w: Work, key: Id, revision: Text, choices: Choices, reason: Text):
    return _quote(w, key, revision, choices, reason)


@action
def apply_fbs_price(
    w: Work, key: Id, revision: Text, choices: Choices, reason: Text, approval: Text
):
    proposal = _quote(w, key, revision, choices, reason)
    conflict(
        hmac.compare_digest(proposal.pop("approval").encode(), approval.encode()),
        "Проверь предварительный расчёт",
    )
    r = w.get("receipt", key)
    target = w.get("job", r["posted"]) if r["posted"] else r
    decision = w.new("price_decision", author=w.me, receipt=key, **proposal)
    target["invoice"] = dict(proposal["after"], decision=decision)
    if not r["posted"]:
        r["billingItems"] = r["items"]
    r["decision"] = decision
    r["issues"].remove("tariff")
    w.details = dict(
        receipt=key,
        revision=revision,
        decision=decision,
        effective=r["accepted"],
        total=target["invoice"]["total"],
    )
    return decision


@action
def payment(w: Work, market: Market, amount: Money):
    w.shop(w.subject, market)
    check(amount > 0)
    return w.new("payment", shop=w.subject, market=market, announced=amount)


@action
def confirm(w: Work, key: Id, received: Money):
    require(w.lead)
    p = w.get("payment", key)
    require(w.includes(p["shop"]))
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


def statements(w, shipments, payments):
    grouped = defaultdict(
        lambda: defaultdict(
            lambda: dict(
                unpriced=0,
                billed=0,
                paid=0,
                fbs=0,
                fbo=0,
                boxes=0,
                shipments=[],
                payments=[],
            )
        )
    )
    for shop, p in w.people.items():
        if w.lead or shop == w.me:
            for market in p["shops"]:
                grouped[shop, market][month(w.now)]
    for j in shipments:
        m = grouped[j["shop"], j["market"]][month(j["sent"])]
        if j["invoice"] is not None:
            m["billed"] += j["invoice"]["total"]
        else:
            m["unpriced"] += 1
        m[j["mode"]] += j["qty"]
        m["boxes"] += j["boxes"]
        m["shipments"].append(j["id"])
    for p in payments:
        if "received" in p:
            m = grouped[p["shop"], p["market"]][month(p["confirmed"])]
            m["payments"].append(p["id"])
            m["paid"] += p["received"]
    rows = []
    for (shop, market), months in grouped.items():
        carry = pending = 0
        for period, m in sorted(months.items()):
            m["opening"] = carry
            m["openingPending"] = pending
            pending += m["unpriced"]
            m["closingPending"] = pending
            carry += m["billed"] - m["paid"]
            rows.append(
                dict(shop=shop, market=market, month=period, closing=carry, **m)
            )
    return rows
