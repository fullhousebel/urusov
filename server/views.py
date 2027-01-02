"""Server projections. Reports and downloads use the same permission checks as screens."""

import re
from collections import Counter, defaultdict
from hashlib import sha256

from . import shipments
from .accounts import revision, room_allowed, setup_needed, shared
from .core import (
    FACTORY,
    MARKETS,
    TRADERS,
    Id,
    Text,
    Work,
    action,
    check,
    conflict,
    day,
    dump,
    require,
    when,
)
from .finance import pricing_review, statements
from .market_coverage import source_problem
from .market_status import market_status
from .stock import StockIndex, balance, intake_allowed, item


@action
def size_group(w: Work, position: Id, name: Text | None):
    p = w.get("position", position)
    require((w.trader or w.cabinet) and w.subject == p["owner"])
    for g in w.of("group").values():
        if g["owner"] == w.subject and item(g) == item(p):
            g["name"] = name
            return g["id"]
    return w.new("group", owner=w.subject, name=name, **item(p))


def catalogue(w):
    bindings = defaultdict(dict)
    if w.lead:
        for uid, market, seller in w.db.execute(
            "SELECT uid,market,seller FROM shop_bindings"
        ):
            bindings[uid][market] = seller
    for p in w.people.values():
        if w.lead and w.includes(p["id"]):
            yield dict(
                revision=revision(p, bindings[p["id"]]),
                **{k: v for k, v in p.items() if k != "consent"},
                storeIds=bindings[p["id"]],
            )
        elif p["enabled"] and (not p["temporary"] or w.lead):
            yield dict(
                id=p["id"],
                role=p["role"],
                name=p["profile"].get("name", ""),
                surname=p["profile"].get("surname", ""),
                **(
                    {"patronymic": p["profile"].get("patronymic", "")} if w.lead else {}
                ),
                shops=p["shops"],
            )


def positions(w, *, free_only=False):
    index = StockIndex(w)
    for p in w.of("position").values():
        if (w.lead and w.includes(p["holder"])) or w.me == p["holder"]:
            buckets = balance(w, p, display=True, index=index)
            if free_only:
                yield p["holder"], buckets["free"]
                continue
            alloc = index.allocations.get(p["id"], ())
            yield dict(
                **p,
                **buckets,
                allocations=[
                    dict(
                        a,
                        status=(
                            a.get("status", "unknown")
                            if w.now - a.get("checked", 0) < 900
                            else "unknown"
                        ),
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
    index = StockIndex(w)
    rows = []
    for p in w.of("position").values():
        if p["holder"] != key:
            continue
        b = balance(w, p, display=True, index=index)
        data = item(p)
        if stock and any(b[k] for k in ("listed", "ordered", "held", "active")):
            data.update({k: b[k] for k in ("listed", "ordered", "held", "active")})
        if free and b["free"]:
            data["free"] = b["free"]
        if len(data) > 3:
            rows.append(data)
    return rows


def back_totals(w):
    totals = Counter()
    for r in w.of("back").values():
        totals.update(r["amounts"])
    return totals


def visible_transfers(w):
    for t in w.of("transfer").values():
        if (
            (w.lead and not w.cabinet) or w.subject in (t["owner"], t["recipient"])
        ) and w.subject not in t["hidden"]:
            yield t


def transfer_row(w, t, back):
    row = {
        k: v
        for k, v in t.items()
        if k not in ("hidden", "cost", "source", "authorizedBy")
    }
    if t["owner"] == w.me and w.feature("cost"):
        row["cost"] = t.get("cost")
    if t["state"] == "accepted":
        row["remaining"] = w.get("position", t["position"])["physical"]
        row["back"] = back[t["position"]]
    return row


def owner_report(w, back):
    sent = defaultdict(list)
    for j in w.of("job").values():
        if j["state"] == "sent":
            for line in j["lines"]:
                sent[line["position"]].append((j, line))
    groups = {
        (g["owner"], g["sku"], g["model"], g["size"]): g["name"]
        for g in w.of("group").values()
    }
    for p in w.of("position").values():
        if not ((w.lead and w.includes(p["owner"])) or p["owner"] == w.me):
            continue
        key = p["id"]
        events = [
            dict(
                market=j["market"],
                mode=j["mode"],
                at=j["sent"],
                qty=line["qty"],
                returned=line["returned"],
                ref=j["ref"],
            )
            for j, line in sent.get(key, ())
        ]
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
            back=back[key],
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


def visible_jobs(w, problems):
    changed = {
        r["posted"]
        for r in w.of("receipt").values()
        if r["mode"] == "fbo" and r["id"] in problems
    }
    jobs = []
    for j in w.of("job").values():
        if not w.includes(j["shop"]):
            continue
        if w.lead:
            jobs.append(dict(j, sourceReview=True) if j["id"] in changed else j)
        elif shipments.visible(w, j["shop"], j["market"]):
            if j["mode"] == "fbs" and j["state"] != "sent":
                continue
            visible = {
                k: v
                for k, v in j.items()
                if k not in ("history", "externalRef", "internal")
            }
            if "invoice" in visible:
                visible["invoice"] = shipments.public_invoice(visible["invoice"])
            if visible["state"] in ("packing", "ready"):
                visible["state"] = "confirmed"
            jobs.append(visible)
    return jobs


def fbs_reviews(w, problems):
    reviews = []
    for r in w.of("receipt").values() if w.lead else ():
        if r["mode"] != "fbs" or not (r.get("issues") or r["id"] in problems):
            continue
        issue = problems.get(r["id"])
        if "shop" not in r:
            r = dict(r, shop=w.get("job", r["job"])["shop"])
        qty = sum(n for _, n in r["quantities"])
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
                    ["changed" if issue == "changed" else "unverified"] if issue else []
                ),
                candidates=r.get("candidates", []),
                pricing=(
                    pricing_review(w, r) if "tariff" in r.get("issues", []) else None
                ),
                cancelled=bool(r.get("cancelSeen")),
            )
        )
    return reviews


def access_directory(w, data):
    data["colleagues"] = [
        k
        for k in w.people
        if k != w.me and (shared(w, k, "stock") or shared(w, k, "free"))
    ]
    if w.lead:
        data.update(
            journal=[
                dict(r)
                for r in w.db.execute(
                    "SELECT uid,stamp,action,target,details FROM journal WHERE action IN ('invite','access','cabinet_settings','share','reset','revoke_sessions','lead_recovery_enrolled','lead_recovery_issued','password_recovered','login_changed','password_changed','setup') ORDER BY seq DESC LIMIT 200"
                )
            ],
        )


SCREENS = {
    "hub",
    "home",
    "profile",
    "users",
    "stock",
    "factory",
    "requests",
    "report",
    "chats",
    "money",
    "jobs",
    "orders",
    "returns",
    "fbs",
}
PAGE_SIZE = 50


def history(w, data, rows, cursor):
    """Only filtered projections reach this point. Reject pages from a different snapshot."""
    start = 0
    revision = None
    if cursor or len(rows) > PAGE_SIZE:
        context = [
            w.me,
            w.role,
            w.u["shops"],
            w.u["flags"],
            data["today"],
            data["screen"],
            data["market"],
            data["scope"],
            data.get("sources", {}).get("version"),
            rows,
        ]
        revision = sha256(dump(context).encode()).hexdigest()
    if cursor:
        check(re.fullmatch(r"[1-9][0-9]{0,8}\.[a-f0-9]{64}", cursor))
        raw, prior = cursor.split(".")
        start = int(raw)
        conflict(
            prior == revision and start % PAGE_SIZE == 0 and start < len(rows),
            "История изменилась. Обнови данные",
        )
    stop = start + PAGE_SIZE
    data["history"] = rows[start:stop]
    data["nextPage"] = f"{stop}.{revision}" if stop < len(rows) else None


def daily(rows, today, detailed):
    # The browser needs the last confirmed instant per shop to check coverage.
    # An entire Moscow day stays on one page, regardless of posting count.
    days = Counter()
    groups = {}
    cutoff = day(today).toordinal() - (30 if detailed else 0)
    for r in rows:
        if r["source"] != "api" or r["mode"] != "fbs" or not r["sent"]:
            continue
        date = when(r["sent"]).date()
        if date.isoformat() > today:
            continue
        if detailed:
            days[date.isoformat()] += r["qty"]
        if date.toordinal() < cutoff:
            continue
        key = r["shop"], r["market"], date
        group = groups.setdefault(
            key,
            dict(
                shop=r["shop"],
                market=r["market"],
                mode="fbs",
                state="sent",
                source="api",
                sent=r["sent"],
                qty=0,
            ),
        )
        group["qty"] += r["qty"]
        group["sent"] = max(group["sent"], r["sent"])
    return list(groups.values()), sorted(days.items(), reverse=True)


def inventory(w, data, cursor):
    screen = data.get("screen")
    market, scope = data.get("market"), data.get("scope")
    if (
        not screen
        or screen in ("stock", "requests")
        or (screen == "jobs" and (not w.lead or w.cabinet))
    ):
        data["positions"] = list(positions(w))
    if screen in ("home", "fbs"):
        data["free"] = sum(
            q
            for holder, q in positions(w, free_only=True)
            if not scope or scope == holder
        )
    if not screen or screen in ("requests", "report"):
        back = back_totals(w)
        if screen != "requests":
            data["owners"] = list(owner_report(w, back))
        if not screen:
            data["backs"] = [
                b
                for b in w.of("back").values()
                if w.lead or w.me in (b["holder"], b["owner"])
            ]
            data["transfers"] = [transfer_row(w, t, back) for t in visible_transfers(w)]
    if screen in ("home", "fbs", "requests"):
        rows = (
            t
            for t in visible_transfers(w)
            if (not market or t["market"] == market or t["owner"] == w.subject)
            and (not scope or scope in (t["owner"], t["recipient"]))
        )
        if screen != "requests":
            data["awaiting"] = sum(t["state"] in ("pending", "requested") for t in rows)
            return
        projected = [transfer_row(w, t, back) for t in rows]
        active = {"pending", "requested", "accepted"}
        data["transfers"] = [r for r in projected if r["state"] in active]
        history(
            w,
            data,
            [r for r in reversed(projected) if r["state"] not in active],
            cursor,
        )


def evidence(w, data, selected):
    screen = data.get("screen")
    full = not screen
    if full or screen in ("home", "fbs", "jobs"):
        data["sources"] = market_status(w)
    problems = {}
    if w.lead and (full or screen in ("fbs", "money", "jobs")):
        problems = {
            r["id"]: problem
            for r in w.of("receipt").values()
            if r["accepted"] and (problem := source_problem(w, r))
        }
        if screen != "jobs":
            reviews = fbs_reviews(w, problems)
            data["fbsReviews"] = (
                reviews if full else [r for r in reviews if selected(r)]
            )
            if screen == "fbs":
                index = w.of("position")
                ids = dict.fromkeys(
                    k for r in data["fbsReviews"] for k in r["candidates"]
                )
                data["positions"] = [index[k] for k in ids if k in index]

    return problems


def operations(w, data, selected, cursor, problems):
    screen = data.get("screen")
    market = data.get("market")
    full = not screen
    if full or screen in ("jobs", "orders") or (screen == "returns" and w.lead):
        jobs = visible_jobs(w, problems)
        if full:
            data["jobs"] = jobs
        elif screen == "returns":
            data["jobs"] = [j for j in jobs if selected(j) and j["state"] == "sent"]
        else:
            mode = "fbo" if screen == "jobs" else "fbs"
            chosen = [j for j in jobs if selected(j) and j["mode"] == mode]
            closed = {"sent", "cancelled"}
            data["jobs"] = [j for j in chosen if j["state"] not in closed]
            history(
                w, data, [j for j in reversed(chosen) if j["state"] in closed], cursor
            )
        if w.lead and (full or screen == "orders"):
            data["picking"] = picking(jobs)
    if full or screen == "returns":
        returns = [
            r
            for r in w.of("return").values()
            if (w.lead and not w.cabinet) or w.subject in (r["owner"], r["shop"])
        ]
        if full:
            data["returns"] = returns
        else:
            history(
                w,
                data,
                [
                    r
                    for r in reversed(returns)
                    if not market or selected(r) or r["owner"] == w.subject
                ],
                cursor,
            )
    if screen == "jobs":
        last = {}
        for r in shipments.report(w):
            if selected(r) and r["mode"] == "fbo" and r["source"] == "api":
                last[r["shop"]] = {
                    k: r[k] for k in ("shop", "market", "mode", "source", "sent")
                }
        data["shipments"] = list(last.values())


def financial_summary(w, data, selected, cursor, legacy):
    screen = data.get("screen")
    full = not screen
    rows = shipments.report(w)
    if w.lead and not w.cabinet and screen != "money":
        data.update(
            users=sum(
                1 for p in w.people.values() if p["enabled"] and not p["temporary"]
            ),
            shipped=sum(r["qty"] for r in rows),
        )
    payments = [p for p in w.of("payment").values() if w.lead or p["shop"] == w.me]
    if not full:
        rows = [r for r in rows if selected(r)]
        payments = [p for p in payments if selected(p)]
    bills = statements(w, rows, payments)
    if screen in ("home", "fbs"):
        data["statements"] = [
            {k: b[k] for k in ("month", "shop", "market", "closing", "closingPending")}
            for b in bills
            if selected(b) and b["month"] == data["today"][:7]
        ]
        data["shipments"], days = daily(rows, data["today"], screen == "fbs")
        if screen == "fbs":
            history(w, data, days, cursor)
    else:
        data["statements"] = bills if full else [b for b in bills if selected(b)]
        data["payments"] = payments
        if legacy and full:
            data["unpostedFbs"] = shipments.legacy_output(w, rows, bills)
        else:
            data["shipments"] = rows
        if w.lead:
            data.update(
                rates=[
                    r
                    for r in w.of("rate").values()
                    if r["active"] and w.includes(r["scope"].get("shop"))
                ],
                discounts=[
                    r for r in w.of("discount").values() if w.includes(r["shop"])
                ],
                calculations=[] if w.cabinet else list(w.of("calculation").values()),
                priceDecisions=[
                    r
                    for r in w.of("price_decision").values()
                    if w.includes(r["before"]["shop"])
                ],
            )


def snapshot(w, *, legacy=False, screen="", market="", scope="", cursor=""):
    """No screen is the complete, backwards-compatible read contract."""
    check(not screen or screen in SCREENS)
    check(market in ("", *MARKETS))
    check(
        not cursor
        or screen in ("jobs", "orders", "returns", "factory", "requests", "fbs")
    )
    full = not screen
    data = dict(
        me=w.u, now=w.now, today=str(when(w.now).date()), setup=bool(setup_needed(w))
    )
    if data["setup"]:
        return data
    if scope:
        require(screen and screen != "users")
        w.select_cabinet(scope, market)
        data["cabinet"] = next(p for p in catalogue(w) if p["id"] == scope)
    if not full:
        if w.role in FACTORY and screen != "profile":
            screen = "factory"
        elif screen == "hub" and w.trader and not w.u["shops"]:
            screen, market, scope = "home", "", ""
        elif market and not w.lead and market not in w.u["shops"]:
            screen, market, scope = ("hub" if w.u["shops"] else "home"), "", ""
        if screen == "orders":
            require(w.lead)
        data.update(screen=screen, market=market, scope=scope)

    def selected(row):
        return row["market"] == market and (not scope or row["shop"] == scope)

    if full or screen == "factory":
        batches = [b for b in w.of("batch").values() if intake_allowed(w, b)]
        if full:
            data["batches"] = batches
        else:
            closed = {"received", "rejected"}
            data["batches"] = [b for b in batches if b["state"] not in closed]
            history(
                w, data, [b for b in reversed(batches) if b["state"] in closed], cursor
            )
    if full or (screen == "profile" and not scope):
        data["feedback"] = [
            f for f in w.of("feedback").values() if w.lead or w.me == f["target"]
        ]
    if w.role in FACTORY:
        return data
    if screen == "hub":
        return data
    data["people"] = list(catalogue(w))
    if full or (screen == "profile" and not scope):
        data["grants"] = [g for g in w.of("grant").values() if g["owner"] == w.me]
    if full or screen == "users":
        access_directory(w, data)
    if full or screen == "chats":
        rooms = [r for r in w.of("room").values() if room_allowed(w, r)]
        channels = set(
            MARKETS if w.lead and not scope else w.people[w.subject]["shops"]
        ) | {r["id"] for r in rooms}
        if market:
            rooms = [r for r in rooms if r["market"] == market]
            channels &= {market, *(r["id"] for r in rooms)}
        data.update(
            rooms=rooms,
            messages=[m for m in w.of("message").values() if m["channel"] in channels],
        )

    inventory(w, data, cursor)
    problems = evidence(w, data, selected)
    if full or screen in ("jobs", "orders", "returns"):
        operations(w, data, selected, cursor, problems)
    if full or screen in ("home", "fbs", "money"):
        financial_summary(w, data, selected, cursor, legacy)
    return data
