"""Transactional posting of verified marketplace facts. Never a web action."""

from collections import Counter
from dataclasses import dataclass

from .core import Work, check, conflict, require, transaction
from .finance import invoice
from .stock import balance, item, verify_lots


@dataclass(frozen=True)
class Fact:
    reference: str
    accepted: int | None = None
    quantities: tuple[tuple[str, int], ...] = ()
    boxes: tuple[str, ...] = ()
    cancelled: bool = False
    destination: str = ""
    declared: tuple[tuple[str, int], ...] = ()


def assigned(db, account):
    w = Work(db, account.user)
    w.shop(account.user, account.market)
    require(
        db.execute(
            "SELECT 1 FROM shop_bindings WHERE uid=? AND market=? AND seller=?",
            (account.user, account.market, account.seller),
        ).fetchone()
    )
    return w


def _partition(job, quantities, products):
    # A marketplace SKU/barcode must identify one and only one local lot.
    counts = {}
    seen = set()
    for product, qty in quantities:
        check(
            product in products
            and product not in seen
            and type(qty) is int
            and 0 <= qty <= 999999
        )
        seen.add(product)
        item = products[product]
        matches = [
            line
            for line in job["lines"]
            if all(line[k] == getattr(item, k) for k in ("sku", "model", "size"))
        ]
        check(len(matches) == 1)
        position = matches[0]["position"]
        check(position not in counts)
        counts[position] = qty
    accepted, remaining = [], []
    for line in job["lines"]:
        n = counts.get(line["position"], 0)
        check(n <= line["qty"] and not line["returned"])
        if n:
            accepted.append(dict(line, qty=n, fromHeld=min(n, line["fromHeld"])))
        if n < line["qty"]:
            remaining.append(
                dict(line, qty=line["qty"] - n, fromHeld=max(0, line["fromHeld"] - n))
            )
    check(accepted)
    return accepted, remaining


def review(account, key):
    """Record a visible discrepancy once, without raw marketplace data."""
    with transaction() as db:
        w = assigned(db, account)
        job = w.get("job", key)
        require(job["shop"] == w.me and job["market"] == account.market)
        if job["state"] not in ("sent", "cancelled") and not job.get("review"):
            job["review"] = True
            w.save("market_review", key, None, None)


def record_fact(account, key, mode, ref, fact):
    """Fetches happen outside the lock. Re-check the binding and active stock under it."""
    with transaction() as db:
        w = assigned(db, account)
        return post(w, account, key, mode, ref, fact)


def post(w, account, key, mode, ref, fact):
    """Call only within the importer's write transaction."""
    job = w.get("job", key)
    require(
        (job["shop"], job["market"], job["mode"], job["ref"])
        == (account.user, account.market, mode, ref)
        and not job.get("parentJob")
    )
    previous = None
    for r in w.of("receipt").values():
        if (r["seller"], r["market"], r["mode"]) != (
            account.seller,
            account.market,
            mode,
        ):
            continue
        if r["reference"] == fact.reference or r["job"] == key:
            conflict(r["job"] == key and r["reference"] == fact.reference)
            previous = r
        else:
            conflict(not set(r["boxes"]).intersection(fact.boxes))
    evidence = dict(
        accepted=fact.accepted,
        quantities=sorted([p, n] for p, n in fact.quantities),
        boxes=sorted(fact.boxes),
    )
    if previous:
        conflict(previous.get("warehouse", account.warehouse) == account.warehouse)
        conflict(
            not fact.cancelled
            or fact.accepted is not None
            or previous["accepted"] is None
        )
        if fact.accepted is not None:
            conflict(all(previous[k] == v for k, v in evidence.items()))
        if not fact.cancelled or previous.get("cancelSeen"):
            return "duplicate"
        # Cancellation never acts as a physical return or reverses earned services.
        w.get("job", previous["posted"])["cancelSeen"] = w.now
        previous["cancelSeen"] = w.now
        result = "late_cancel"
    else:
        conflict(job["state"] not in ("sent", "cancelled") and not job.get("partial"))
        job.pop("review", None)
        posted = job
        if fact.accepted is None:
            check(fact.cancelled and not fact.quantities and not fact.boxes)
            job.update(state="cancelled", cancellation=False)
            result = "cancelled"
        else:
            check(job["at"] <= fact.accepted <= w.now)
            check(
                (mode == "fbo") == bool(fact.boxes)
                and len(set(fact.boxes)) == len(fact.boxes)
            )
            lines, rest = _partition(job, fact.quantities, account.products)
            # Ozon FBS lists the contents of the posting, not a per-SKU
            # partial act. A mismatch is not sufficient evidence of a split.
            check(not rest or mode == "fbo")
            result = "accepted"
            if rest:
                # Preserve the reservation of the unresolved part. The accepted
                # part is an ordinary historical job for reports and returns.
                child = w.new("job")
                posted = w.get("job", child)
                posted.update(dict(job, id=child, parentJob=key, history=[]))
                job.update(lines=rest, partial=True)
                result = "partial"
            posted.update(
                lines=lines,
                state="sent",
                sent=fact.accepted,
                source="api",
                boxes=len(fact.boxes),
                box=account.box if fact.boxes else None,
                cancellation=False,
            )
            posted["invoice"] = invoice(
                w, posted, posted["boxes"], posted["box"], fact.accepted
            )
            for line in lines:
                w.get("position", line["position"])["physical"] -= line["qty"]
        rid = w.new(
            "receipt",
            market=account.market,
            seller=account.seller,
            mode=mode,
            job=key,
            posted=posted["id"],
            warehouse=account.warehouse,
            reference=fact.reference,
            **evidence,
        )
        if fact.cancelled:
            posted["cancelSeen"] = w.now
            w.get("receipt", rid)["cancelSeen"] = w.now
    job["history"].append(dict(step=result, by="api", at=w.now, state=job["state"]))
    verify_lots(w)
    w.save("market_sync", key, None, None)
    return result


def inventory_lines(w, account, fact):
    """Use only the holder's unique lot. Never borrow another marketplace's reserve."""
    lines = []
    for sku, qty in fact.quantities:
        product = account.products[sku].model_dump()
        matches = [
            p
            for p in w.of("position").values()
            if p["holder"] == w.me
            and p["at"] <= fact.accepted
            and item(p) == product
            and p["physical"] > 0
        ]
        conflict(len(matches) == 1)
        p = matches[0]
        allocation = next(
            (
                a
                for a in w.of("allocation").values()
                if a["position"] == p["id"] and a["market"] == account.market
            ),
            None,
        )
        conflict(
            qty <= balance(w, p)["free"] + (allocation["listed"] if allocation else 0)
        )
        if allocation:
            allocation["listed"] -= min(qty, allocation["listed"])
            allocation.pop("reported", None)
            allocation.pop("status", None)
        lines.append(
            dict(
                position=p["id"],
                lot=p["lot"],
                owner=p["owner"],
                qty=qty,
                fromHeld=0,
                returned=0,
                **product,
            )
        )
    return lines


def import_fbs(account, fact):
    """First sight may be after midnight, after cancellation or on a concurrent run."""
    with transaction() as db:
        w = assigned(db, account)
        identity = dict(
            shop=w.me, market=account.market, mode="fbs", ref=fact.reference
        )

        def same(r):
            return all(r[k] == v for k, v in identity.items())

        jobs = [j for j in w.of("job").values() if same(j)]
        if jobs:
            conflict(len(jobs) == 1)
            job = jobs[0]
            if job["state"] == "cancelled":
                conflict(fact.cancelled and fact.accepted is None)
                return "duplicate"
            return post(w, account, job["id"], "fbs", fact.reference, fact)
        if any(same(r) for r in w.of("market_cancel").values()):
            conflict(fact.cancelled and fact.accepted is None)
            return "duplicate"
        if fact.accepted is None:
            check(fact.cancelled and not fact.quantities)
            key = w.new("market_cancel", **identity)
            w.save("market_cancel", key, None, None)
            return "cancelled"
        check(0 < fact.accepted <= w.now and fact.quantities)
        lines = inventory_lines(w, account, fact)
        key = w.new(
            "job",
            **identity,
            state="ordered",
            lines=lines,
            history=[],
            cancellation=False,
            destination=None,
            discovered=True,
        )
        w.get("job", key)["at"] = fact.accepted
        return post(w, account, key, "fbs", fact.reference, fact)


def matches(account, job, fact):
    if not fact.accepted or job["at"] > fact.accepted:
        return False
    if (
        not fact.destination
        or job["destination"].strip().casefold() != fact.destination.strip().casefold()
    ):
        return False
    expected = {(l["sku"], l["model"], l["size"]): l["qty"] for l in job["lines"]}
    declared = {}
    for sku, n in fact.declared:
        if sku not in account.products:
            return False
        p = account.products[sku]
        declared[p.sku, p.model, p.size] = n
    return (
        len(declared) == len(fact.declared)
        and len(expected) == len(job["lines"])
        and expected == declared
    )


def link_supplies(account, candidates):
    """One-to-one matches in BOTH directions, re-evaluated inside the write lock."""
    counts = Counter()
    with transaction() as db:
        w = assigned(db, account)
        jobs = [
            j
            for j in w.of("job").values()
            if j["shop"] == w.me
            and j["market"] == account.market
            and j["mode"] == "fbo"
        ]
        taken = {
            j.get("externalRef", j["ref"])
            for j in jobs
            if not j.get("internal") or j.get("externalRef")
        }
        open_jobs = [
            j
            for j in jobs
            if j.get("internal")
            and not j.get("externalRef")
            and j["state"] not in ("sent", "cancelled")
            and not j.get("partial")
        ]
        links = {}
        for ref, fact in candidates.items():
            if ref in taken:
                continue
            target = account.fbw[ref].job if account.market == "Wildberries" else None
            links[ref] = [
                j
                for j in open_jobs
                if (not target or j["id"] == target) and matches(account, j, fact)
            ]
        degree = Counter(j["id"] for options in links.values() for j in options)
        for ref, options in links.items():
            if not options:
                continue
            if (
                len(options) != 1
                or degree[options[0]["id"]] != 1
                or options[0]["cancellation"]
            ):
                for option in options:
                    w = assigned(db, account)
                    job = w.get("job", option["id"])
                    if not job.get("review"):
                        job["review"] = True
                        w.save("market_review", job["id"], None, None)
                counts["review"] += 1
                continue
            w = assigned(db, account)
            job = w.get("job", options[0]["id"])
            job["externalRef"] = ref
            counts[post(w, account, job["id"], "fbo", job["ref"], candidates[ref])] += 1
    return counts
