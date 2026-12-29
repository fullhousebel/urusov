"""Server projections. Reports and downloads use the same permission checks as screens."""

from collections import defaultdict

from .accounts import room_allowed, setup_needed, shared
from .core import (
    FACTORY,
    MARKETS,
    TRADERS,
    Id,
    Text,
    Work,
    action,
    check,
    day,
    require,
    when,
)
from .finance import pricing_review, statements
from .market_coverage import source_problem
from .market_status import market_status
from .stock import balance, intake_allowed, item


@action
def size_group(w: Work, position: Id, name: Text | None):
    p = w.get("position", position)
    require(w.trader and w.me == p["owner"])
    for g in w.of("group").values():
        if g["owner"] == w.me and item(g) == item(p):
            g["name"] = name
            return g["id"]
    return w.new("group", owner=w.me, name=name, **item(p))


def catalogue(w):
    bindings = defaultdict(dict)
    if w.lead:
        for uid, market, seller in w.db.execute(
            "SELECT uid,market,seller FROM shop_bindings"
        ):
            bindings[uid][market] = seller
    for p in w.people.values():
        if w.lead:
            yield dict(
                {k: v for k, v in p.items() if k != "consent"},
                storeIds=bindings[p["id"]],
            )
        elif p["enabled"] and not p["temporary"]:
            yield dict(
                id=p["id"],
                role=p["role"],
                name=p["profile"].get("name", ""),
                surname=p["profile"].get("surname", ""),
                shops=p["shops"],
            )


def positions(w):
    for p in w.of("position").values():
        if w.lead or w.me == p["holder"]:
            buckets = balance(w, p, display=True)
            alloc = [a for a in w.of("allocation").values() if a["position"] == p["id"]]
            yield dict(
                **p,
                **buckets,
                allocations=[
                    dict(
                        a,
                        status=a.get("status", "unknown")
                        if w.now - a.get("checked", 0) < 900
                        else "unknown",
                        mismatch="reported" in a and a["reported"] != a["listed"],
                    )
                    for a in alloc
                ],
            )


def colleague(w, key):
    require(w.trader and key != w.me)
    w.member(key, TRADERS)
    stock = shared(w, key, "stock")
    free = shared(w, key, "free")
    require(stock or free)
    rows = []
    for p in w.of("position").values():
        if p["holder"] != key:
            continue
        b = balance(w, p, display=True)
        data = item(p)
        if stock and any(b[k] for k in ("listed", "ordered", "held", "active")):
            data.update({k: b[k] for k in ("listed", "ordered", "held", "active")})
        if free and b["free"]:
            data["free"] = b["free"]
        if len(data) > 3:
            rows.append(data)
    return rows


def transfers(w):
    for t in w.of("transfer").values():
        if not (w.lead or w.me in (t["owner"], t["recipient"])) or w.me in t["hidden"]:
            continue
        row = {k: v for k, v in t.items() if k not in ("hidden", "cost", "source")}
        if t["owner"] == w.me and w.feature("cost"):
            row["cost"] = t.get("cost")
        if t["state"] == "accepted":
            row["remaining"] = w.get("position", t["position"])["physical"]
            row["back"] = sum(
                r["amounts"].get(t["position"], 0) for r in w.of("back").values()
            )
        yield row


def owner_report(w):
    groups = {
        (g["owner"], g["sku"], g["model"], g["size"]): g["name"]
        for g in w.of("group").values()
    }
    for p in w.of("position").values():
        if not (w.lead or p["owner"] == w.me):
            continue
        key = p["id"]
        events = []
        for j in w.of("job").values():
            if j["state"] != "sent":
                continue
            for line in j["lines"]:
                if line["position"] == key:
                    events.append(
                        dict(
                            market=j["market"],
                            mode=j["mode"],
                            at=j["sent"],
                            qty=line["qty"],
                            returned=line["returned"],
                            ref=j["ref"],
                        )
                    )
        fbs = sum(e["qty"] for e in events if e["mode"] == "fbs")
        returns = sum(e["returned"] for e in events if e["mode"] == "fbs")
        t = w.of("transfer").get(p.get("transfer"), {})
        yield dict(
            position=key,
            lot=p["lot"],
            owner=p["owner"],
            holder=p["holder"],
            **item(p),
            at=p["at"],
            issued=t.get("taken", 0),
            market=t.get("market"),
            back=sum(r["amounts"].get(key, 0) for r in w.of("back").values()),
            remaining=p["physical"],
            events=events,
            fbs=fbs,
            returns=returns,
            net=fbs - returns,
            fbo=sum(e["qty"] for e in events if e["mode"] == "fbo"),
            group=groups.get((p["owner"], p["sku"], p["model"], p["size"])),
        )


def demand(w, start, end, market):
    require(w.feature("demand"))
    check(market in ("", *MARKETS) and day(start) <= day(end))

    def inside(ts):
        return ts and start <= str(when(ts).date()) <= end

    rows = defaultdict(lambda: dict(orders=0, cancelled=0, returns=0, physical=0))

    def row(p):
        return rows[p["model"], p["sku"], p["size"]]

    for p in w.of("position").values():
        if p["owner"] == w.me:
            row(p)["physical"] += p["physical"]
    for j in w.of("job").values():
        if j["mode"] != "fbs" or market and j["market"] != market:
            continue
        for line in j["lines"]:
            if line["owner"] != w.me:
                continue
            # Discovery confirms the handover date only, not the order date.
            if not j.get("discovered") and inside(j["at"]):
                row(line)["orders"] += line["qty"]
            if inside(j.get("cancelled") or j.get("lateCancel")):
                row(line)["cancelled"] += line["qty"]
    for r in w.of("return").values():
        if (
            r["mode"] == "fbs"
            and r["owner"] == w.me
            and inside(r["at"])
            and (not market or r["market"] == market)
        ):
            row(r)["returns"] += r["qty"]
    totals = defaultdict(int)
    for (model, sku, size), r in rows.items():
        totals[model] += r["orders"]
    total = sum(totals.values())
    return dict(
        total=total,
        models=[
            dict(
                model=m,
                orders=n,
                share=round(n * 100 / (total or 1), 2),
                sizes=[
                    dict(
                        sku=sku,
                        size=size,
                        **r,
                        share=round(r["orders"] * 100 / (n or 1), 2),
                    )
                    for (model, sku, size), r in rows.items()
                    if model == m
                ],
            )
            for m, n in totals.items()
        ],
    )


def picking(jobs):
    rows = defaultdict(list)
    for j in jobs:
        if (
            j["mode"] == "fbs"
            and not j.get("received")
            and j["state"] in ("ordered", "packing")
        ):
            for line in j["lines"]:
                rows[j["market"], line["sku"], line["model"], line["size"]].append(
                    dict(ref=j["ref"], shop=j["shop"], qty=line["qty"], lot=line["lot"])
                )
    return [
        dict(
            market=m,
            sku=s,
            model=model,
            size=size,
            orders=v,
            qty=sum(t["qty"] for t in v),
        )
        for (m, s, model, size), v in rows.items()
    ]


def snapshot(w):
    data = dict(
        me=w.u, now=w.now, today=str(when(w.now).date()), setup=bool(setup_needed(w))
    )
    if data["setup"]:
        return data
    data.update(
        batches=[b for b in w.of("batch").values() if intake_allowed(w, b)],
        feedback=[
            f for f in w.of("feedback").values() if w.lead or w.me == f["target"]
        ],
    )
    if w.role in FACTORY:
        return data
    problems = {
        r["id"]: problem
        for r in w.of("receipt").values()
        if w.lead and r["accepted"] and (problem := source_problem(w, r))
    }
    changed = {
        r["posted"]
        for r in w.of("receipt").values()
        if r["mode"] == "fbo" and r["id"] in problems
    }
    jobs = []
    for j in w.of("job").values():
        if w.lead:
            jobs.append(dict(j, sourceReview=True) if j["id"] in changed else j)
        elif j["shop"] == w.me and j["market"] in w.u["shops"]:
            if j["mode"] == "fbs" and j["state"] != "sent":
                continue
            visible = {
                k: v
                for k, v in j.items()
                if k not in ("history", "externalRef", "internal")
            }
            if visible["state"] in ("packing", "ready"):
                visible["state"] = "confirmed"
            jobs.append(visible)
    # A stock movement replaces this projection in the same commit. Never count both.
    unposted, reviews = [], []
    for r in w.of("receipt").values():
        if r["mode"] != "fbs" or not (r.get("issues") or r["id"] in problems):
            continue
        issue = problems.get(r["id"])
        if "shop" not in r:
            r = dict(r, shop=w.get("job", r["job"])["shop"])
        if not w.lead and (r["shop"] != w.me or r["market"] not in w.u["shops"]):
            continue
        qty = sum(n for _, n in r["quantities"])
        if w.lead:
            reviews.append(
                dict(
                    shop=r["shop"],
                    market=r["market"],
                    ref=r["reference"],
                    qty=qty,
                    sent=r["accepted"],
                    issues=(["local_cancel"] if r.get("cancelledJob") else [])
                    + r.get("issues", [])
                    + (
                        ["changed" if issue == "changed" else "unverified"]
                        if issue
                        else []
                    ),
                    candidates=r.get("candidates", []),
                    pricing=pricing_review(w, r)
                    if "tariff" in r.get("issues", [])
                    else None,
                    cancelled=bool(r.get("cancelSeen")),
                )
            )
        if not r["posted"]:
            unposted.append(
                dict(
                    id=r["id"],
                    shop=r["shop"],
                    market=r["market"],
                    ref=r["reference"],
                    mode="fbs",
                    state="sent",
                    source="api",
                    sent=r["accepted"],
                    boxes=0,
                    lines=r.get("items", [dict(qty=qty)]),
                    billingItems=r.get("billingItems"),
                    invoice=r.get("invoice"),
                )
            )
    shipments = jobs + unposted
    payments = [p for p in w.of("payment").values() if w.lead or p["shop"] == w.me]
    rooms = [r for r in w.of("room").values() if room_allowed(w, r)]
    channels = set(MARKETS if w.lead else w.u["shops"]) | {r["id"] for r in rooms}
    data.update(
        sources=market_status(w),
        people=list(catalogue(w)),
        positions=list(positions(w)),
        transfers=list(transfers(w)),
        jobs=jobs,
        unpostedFbs=unposted,
        payments=payments,
        statements=statements(w, shipments, payments),
        owners=list(owner_report(w)),
        returns=[
            r
            for r in w.of("return").values()
            if w.lead or w.me in (r["owner"], r["shop"])
        ],
        backs=[
            b
            for b in w.of("back").values()
            if w.lead or w.me in (b["holder"], b["owner"])
        ],
        grants=[g for g in w.of("grant").values() if g["owner"] == w.me],
        colleagues=[
            k
            for k in w.people
            if k != w.me and (shared(w, k, "stock") or shared(w, k, "free"))
        ],
        rooms=rooms,
        messages=[m for m in w.of("message").values() if m["channel"] in channels],
    )
    if w.lead:
        data.update(
            rates=[r for r in w.of("rate").values() if r["active"]],
            discounts=list(w.of("discount").values()),
            calculations=list(w.of("calculation").values()),
            users=sum(
                1 for p in w.people.values() if p["enabled"] and not p["temporary"]
            ),
            fbsReviews=reviews,
            priceDecisions=list(w.of("price_decision").values()),
            shipped=sum(
                line["qty"]
                for j in shipments
                if j["state"] == "sent"
                for line in j["lines"]
            ),
            picking=picking(jobs),
            journal=[
                dict(r)
                for r in w.db.execute(
                    "SELECT uid,stamp,action,target,details FROM journal WHERE action IN ('invite','access','share','reset','revoke_sessions','password_recovered','login_changed','password_changed','setup') ORDER BY seq DESC LIMIT 200"
                )
            ],
        )
    return data
