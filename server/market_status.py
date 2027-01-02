"""Public, permission-scoped coverage. Never send seller IDs or source references."""

import json
from collections import defaultdict
from hashlib import sha256

from .core import TRADERS, dump, require, when
from .market_channels import MODES

STALE_AFTER = 35 * 60


def state_of(row, now):
    if not row.get("enabled"):
        return "off"
    if row.get("running"):
        return "interrupted" if now - row["checked"] >= STALE_AFTER else "checking"
    if row.get("needsCheck"):
        return "waiting"
    if row.get("gaps") and row["gaps"][0]["reason"] == "idle":
        return "idle"
    if row.get("gaps"):
        return "partial"
    through = row.get("through")
    if through is None or not row.get("since") or through > now:
        return "waiting"
    if now - through >= STALE_AFTER:
        return "stale"
    return "current"


def market_status(w, *, clock=False):
    require(w.lead or w.trader)
    visible = {
        (u["id"], m)
        for u in w.people.values()
        if u["role"] in TRADERS
        and u["enabled"]
        and w.includes(u["id"])
        and (w.lead or w.me == u["id"])
        for m in u["shops"]
    }
    bindings = {
        (u, m): seller
        for u, m, seller in w.db.execute("SELECT uid,market,seller FROM shop_bindings")
        if (u, m) in visible
    }
    sources = defaultdict(list)
    # Do not materialize potentially large lists of private posting numbers
    # to determine whether the open page is stale.
    if clock:
        records = (
            json.loads(row[0])
            for row in w.db.execute(
                """SELECT json_remove(data,'$.problems') FROM records
               WHERE kind='market_coverage' AND (? OR json_extract(data,'$.scope.shop')=?)
               ORDER BY rowid""",
                (w.lead and not w.cabinet, w.subject),
            )
        )
    else:
        records = w.of("market_coverage").values()
    for r in records:
        s = r["scope"]
        key = (s["shop"], s["market"])
        if bindings.get(key) == s["seller"]:
            sources[(*key, s["mode"])].append(r)

    # Read only coverage for a clock request. The session, current bindings,
    # revision and ageing must all describe the same SQLite snapshot.
    version = [w.me, w.role, str(when(w.now).date())]
    latest = {}
    if not clock:
        for r in w.of("receipt").values():
            if not r["accepted"]:
                continue
            shop = r.get("shop") or w.of("job").get(r.get("job"), {}).get("shop")
            if bindings.get((shop, r["market"])) != r["seller"]:
                continue
            key = (shop, r["market"], r["mode"], r.get("warehouse"))
            latest[key] = max(latest.get(key, 0), r["accepted"])

    rows = []
    for shop, market in sorted(visible):
        for mode in MODES:
            key = shop, market, mode
            for r in sources[key] or [{}]:
                state = state_of(r, w.now)
                version.append([key, r.get("id"), r.get("revision"), state])
                if clock:
                    continue
                warehouse = r.get("scope", {}).get("warehouse")
                through = r.get("through")
                item = dict(
                    shop=shop,
                    market=market,
                    mode=mode,
                    state=state,
                    since=r.get("since"),
                    through=through,
                    last=latest.get((*key, warehouse)),
                    lag=max(0, w.now - through) if through else None,
                )
                if w.lead:
                    gap = next(iter(r.get("gaps", [])), {})
                    item.update(
                        warehouse=warehouse,
                        attempt=r.get("checked"),
                        gap=gap.get("start"),
                        gapEnd=gap.get("end"),
                        reason=gap.get("reason"),
                        epoch=r.get("epoch", 0),
                    )
                rows.append(item)
    result = dict(
        user=w.me, version=sha256(dump(version).encode()).hexdigest(), now=w.now
    )
    if not clock:
        result.update(rows=rows, staleAfter=STALE_AFTER)
    return result
