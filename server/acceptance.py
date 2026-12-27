"""Transactional posting of verified marketplace facts. Never a web action."""

from dataclasses import dataclass

from .core import Work, check, conflict, require, transaction
from .finance import invoice
from .stock import verify_lots


@dataclass(frozen=True)
class Fact:
    reference: str
    accepted: int | None = None
    quantities: tuple[tuple[str, int], ...] = ()
    boxes: tuple[str, ...] = ()
    cancelled: bool = False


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
            if fact.accepted is not None:
                conflict(all(previous[k] == v for k, v in evidence.items()))
            if not fact.cancelled or previous.get("cancelSeen"):
                return "duplicate"
            # Cancellation never acts as a physical return or reverses earned services.
            w.get("job", previous["posted"])["cancelSeen"] = w.now
            previous["cancelSeen"] = w.now
            result = "late_cancel"
        else:
            conflict(
                job["state"] not in ("sent", "cancelled") and not job.get("partial")
            )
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
