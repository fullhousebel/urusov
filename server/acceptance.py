"""Transactional posting of verified marketplace facts. Never a web action."""

from collections import Counter
from dataclasses import dataclass

from .core import Problem, Work, check, conflict, dump, require, transaction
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
    if mode == "fbs":
        require(fact.reference == ref)
        return import_fbs(account, fact, expected=key)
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
            # New FBS receipts are handled only by import_fbs.
            check(
                mode == "fbo" and fact.boxes and len(set(fact.boxes)) == len(fact.boxes)
            )
            lines, rest = _partition(job, fact.quantities, account.products)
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
        if mode == "fbs":
            w.get("receipt", rid)["shop"] = w.me
        if fact.cancelled:
            posted["cancelSeen"] = w.now
            w.get("receipt", rid)["cancelSeen"] = w.now
    job["history"].append(dict(step=result, by="api", at=w.now, state=job["state"]))
    verify_lots(w)
    w.save("market_sync", key, None, None)
    return result


def _stock_lines(w, receipt, job):
    """Plan a complete movement before consuming any listing or physical stock."""
    lines, listings = [], []
    if job:
        # Keep the existing reservation on any mismatch. Never use another lot.
        expected = {(l["sku"], l["model"], l["size"]): l for l in job["lines"]}
        conflict(len(expected) == len(job["lines"]) == len(receipt["items"]))
        for product in receipt["items"]:
            line = expected.get((product["sku"], product["model"], product["size"]))
            conflict(line and line["qty"] == product["qty"] and not line["returned"])
            position = w.get("position", line["position"])
            conflict(position["physical"] >= line["qty"])
            balance(w, position)
            lines.append(line)
        return lines, listings

    for product in receipt["items"]:
        qty = product["qty"]
        matches = [
            p
            for p in w.of("position").values()
            if p["holder"] == w.me
            and p["at"] <= receipt["accepted"]
            and item(p) == item(product)
            and p["physical"] > 0
        ]
        conflict(len(matches) == 1)
        p = matches[0]
        allocation = next(
            (
                a
                for a in w.of("allocation").values()
                if a["position"] == p["id"] and a["market"] == receipt["market"]
            ),
            None,
        )
        conflict(
            qty <= balance(w, p)["free"] + (allocation["listed"] if allocation else 0)
        )
        if allocation:
            listings.append((allocation, min(qty, allocation["listed"])))
        lines.append(
            dict(
                position=p["id"],
                lot=p["lot"],
                owner=p["owner"],
                fromHeld=0,
                returned=0,
                **product,
            )
        )
    return lines, listings


def _settle_fbs(w, account, r):
    """The receipt owns the quantity. Billing and inventory can finish independently."""
    job = w.get("job", r["job"]) if r["job"] else None
    # A later reservation cannot prove ownership of stock at handover.
    late_order = not r["posted"] and job and job["at"] > r["accepted"]
    issues = ["late_order"] if late_order else []
    if "items" not in r:
        if any(sku not in account.products for sku, _ in r["quantities"]):
            r["issues"] = issues + ["product"]
            return
        r["items"] = [
            dict(**account.products[sku].model_dump(), qty=qty)
            for sku, qty in r["quantities"]
        ]
    if not r["posted"] and not late_order:
        try:
            lines, listings = _stock_lines(w, r, job)
            # Even a pre-existing lot imbalance must not erase the API evidence.
            verify_lots(w)
        except Problem as error:
            if error.status != 409:
                raise
            issues.append("stock")
        else:
            if not job:
                key = w.new(
                    "job",
                    shop=w.me,
                    market=r["market"],
                    mode="fbs",
                    ref=r["reference"],
                    history=[],
                    destination=None,
                    discovered=True,
                )
                job = w.get("job", key)
                job["at"] = r["accepted"]
                r["job"] = key
                if r.get("cancelledJob"):
                    job["history"].append(
                        dict(
                            step="local_cancel_conflict",
                            by="api",
                            at=w.now,
                            previous=r["cancelledJob"],
                        )
                    )
            for allocation, used in listings:
                allocation["listed"] -= used
                allocation.pop("reported", None)
                allocation.pop("status", None)
            for line in lines:
                w.get("position", line["position"])["physical"] -= line["qty"]
            r["posted"] = job["id"]
            job.pop("review", None)
            job.pop("received", None)
            job.update(
                state="sent",
                lines=lines,
                sent=r["accepted"],
                source="api",
                boxes=0,
                box=None,
                cancellation=False,
                invoice=r.pop("invoice", None),
            )
            if r.get("cancelSeen"):
                job["cancelSeen"] = r["cancelSeen"]
            job["history"].append(
                dict(step="accepted", by="api", at=w.now, state="sent")
            )
            verify_lots(w)

    # Move a previously fixed invoice to the posted job, never calculate it twice.
    target = job if r["posted"] else r
    if target.get("invoice") is None:
        bill = dict(shop=w.me, market=r["market"], lines=r["items"])
        try:
            target["invoice"] = invoice(w, bill, 0, None, r["accepted"])
        except Problem as error:
            if error.status != 409:
                raise
            issues.append("tariff")
    r["issues"] = issues


def validate_units(fact):
    check(
        fact.reference
        and not fact.boxes
        and fact.quantities
        and all(
            isinstance(s, str) and s and type(q) is int and 0 < q <= 999999
            for s, q in fact.quantities
        )
        and len({s for s, _ in fact.quantities}) == len(fact.quantities)
    )


def _accepted_fbs(w, account, fact, job, previous, cancelled):
    validate_units(fact)
    check(type(fact.accepted) is int and 0 < fact.accepted <= w.now)
    quantities = sorted([s, q] for s, q in fact.quantities)
    if previous:
        conflict(
            previous["shop"] == w.me
            and previous["warehouse"] == account.warehouse
            and previous["accepted"] == fact.accepted
            and previous["quantities"] == quantities
            and previous["job"] == (job["id"] if job else None)
        )
        r = previous
    else:
        if job:
            conflict(job["state"] != "sent" and not job.get("received"))
            job["received"] = True
        key = w.new(
            "receipt",
            shop=w.me,
            seller=account.seller,
            warehouse=account.warehouse,
            market=account.market,
            mode="fbs",
            reference=fact.reference,
            accepted=fact.accepted,
            quantities=quantities,
            boxes=[],
            job=job["id"] if job else None,
            posted=None,
        )
        r = w.get("receipt", key)
        if cancelled:
            # Keep the cancelled row intact, including its original lines/history.
            # The released reserve is no longer available for a direct debit.
            r["cancelledJob"] = cancelled["id"]
    late = fact.cancelled and not r.get("cancelSeen")
    if late:
        r["cancelSeen"] = w.now
        if r["posted"]:
            job["cancelSeen"] = w.now
            job["history"].append(
                dict(step="late_cancel", by="api", at=w.now, state="sent")
            )
    if not previous or r["issues"]:
        _settle_fbs(w, account, r)
    if dump(r) == w.original.get(r["id"]):
        return "review" if r["issues"] else "duplicate"
    w.save("market_sync", r["id"], None, None)
    if r["issues"]:
        return "review"
    return "late_cancel" if late and previous else "accepted"


def retry_fbs(account, key):
    """Retry from stored evidence, even outside the marketplace listing window."""
    with transaction() as db:
        w = assigned(db, account)
        r = w.get("receipt", key)
        require(
            r["mode"] == "fbs"
            and r["shop"] == w.me
            and r["seller"] == account.seller
            and r["warehouse"] == account.warehouse
            and r["market"] == account.market
        )
        if not r["issues"]:
            return "duplicate"
        _settle_fbs(w, account, r)
        if dump(r) != w.original[r["id"]]:
            w.save("market_reconcile", key, None, None)
        return "review" if r["issues"] else "accepted"


def import_fbs(account, fact, expected=None):
    """First sight may be after midnight, after cancellation or on a concurrent run."""
    with transaction() as db:
        w = assigned(db, account)
        identity = dict(
            shop=w.me, market=account.market, mode="fbs", ref=fact.reference
        )

        def same(r):
            return all(r[k] == v for k, v in identity.items())

        jobs = [j for j in w.of("job").values() if same(j)]
        active = [j for j in jobs if j["state"] != "cancelled"]
        cancelled = [j for j in jobs if j["state"] == "cancelled"]
        conflict(len(active) <= 1 and len(cancelled) <= 1)
        job = next(iter(active), None)
        prior = next(iter(cancelled), None)
        if expected is not None:
            require(any(j["id"] == expected for j in jobs))
        receipts = [
            r
            for r in w.of("receipt").values()
            if r["market"] == account.market
            and r["seller"] == account.seller
            and r["mode"] == "fbs"
            and r["reference"] == fact.reference
        ]
        conflict(len(receipts) <= 1)
        previous = receipts[0] if receipts else None
        if previous and previous["accepted"] is None:
            # Older confirmed cancellations carry the shop only on the linked job.
            if previous["job"]:
                conflict(prior and previous["job"] == prior["id"])
            conflict(
                previous.get("warehouse", account.warehouse) == account.warehouse
                and previous.get("shop", w.me) == w.me
                and fact.cancelled
                and fact.accepted is None
                and not fact.quantities
                and not fact.boxes
            )
            return "duplicate"
        if previous and "issues" not in previous:
            # Previously posted receipts keep their old format.
            conflict(job and job["id"] == previous["job"])
            return post(w, account, job["id"], "fbs", fact.reference, fact)
        if any(same(r) for r in w.of("market_cancel").values()):
            conflict(fact.cancelled and fact.accepted is None)
            return "duplicate"
        if fact.accepted is not None:
            return _accepted_fbs(w, account, fact, job, previous, prior)
        check(fact.cancelled and not fact.quantities and not fact.boxes)
        conflict(not previous)
        if job:
            return post(w, account, job["id"], "fbs", fact.reference, fact)
        key = w.new(
            "receipt",
            market=account.market,
            seller=account.seller,
            warehouse=account.warehouse,
            shop=w.me,
            mode="fbs",
            reference=fact.reference,
            accepted=None,
            quantities=[],
            boxes=[],
            job=None,
            posted=None,
            cancelSeen=w.now,
        )
        w.save("market_cancel", key, None, None)
        return "cancelled"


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
