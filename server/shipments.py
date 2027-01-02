"""One read-only row per handover. Never create a job, invoice or receipt here."""

from .core import conflict
from .stock import item


def visible(w, shop, market):
    return (w.lead and w.includes(shop)) or (
        w.trader and w.me == shop and market in w.u["shops"]
    )


def public_invoice(invoice):
    """Omit internal rate and pricing-decision IDs, including on old clients."""
    if invoice is None:
        return None

    def charge(c):
        return {key: c[key] for key in ("price", "qty", "discount", "total")}

    return dict(
        services=[charge(c) for c in invoice["services"]],
        delivery=charge(invoice["delivery"]) if invoice.get("delivery") else None,
        total=invoice["total"],
        due=invoice["due"],
    )


def _row(shop, receipt, job):
    # A partially accepted FBO supply points at the posted child. Its parent
    # still holds the outstanding reservation and must not enter this report.
    posted = job is not None
    target = job if posted else receipt
    physical = job["lines"] if posted else []
    lines = target.get("billingItems") or (physical if posted else receipt.get("items"))
    moved = sum(line["qty"] for line in physical)
    if receipt:
        qty = sum(n for _, n in receipt["quantities"])
        if posted:
            conflict(
                (shop, receipt["market"], receipt["mode"], receipt["accepted"], qty)
                == (job["shop"], job["market"], job["mode"], job["sent"], moved),
                "Проверь связь приёмки со складской операцией",
            )
    else:
        qty = moved
    invoice = public_invoice(target.get("invoice"))
    return dict(
        id=receipt["id"] if receipt else job["id"],
        shop=shop,
        market=target["market"],
        mode=target["mode"],
        ref=job["ref"] if posted else receipt["reference"],
        state="sent",
        source="api" if receipt else job.get("source", "manual"),
        sent=receipt["accepted"] if receipt else job["sent"],
        qty=qty,
        posted=posted,
        priced=invoice is not None,
        returned=sum(line["returned"] for line in physical),
        cancelled=bool(
            target.get("lateCancel")
            or target.get("cancelSeen")
            or (receipt and receipt.get("cancelSeen"))
        ),
        boxes=job["boxes"] if posted else 0,
        box=job.get("box") if posted else None,
        lines=(
            [dict(**item(line), qty=line["qty"]) for line in lines]
            if lines
            else [dict(qty=qty)]
        ),
        invoice=invoice,
    )


def report(w):
    """Join by the recorded posting link, never by SKU, date or reference text."""
    jobs = w.of("job")
    # Consume each posted movement once. Only pre-import documents can
    # contribute a stand-alone row without a receipt.
    remaining = {
        key: j
        for key, j in jobs.items()
        if j["state"] == "sent" and visible(w, j["shop"], j["market"])
    }
    rows = []
    for r in w.of("receipt").values():
        if not r["accepted"]:
            continue
        shop = r.get("shop") or jobs.get(r.get("job"), {}).get("shop")
        if not visible(w, shop, r["market"]):
            continue
        job = remaining.pop(r["posted"], None)
        conflict(
            job or (not r["posted"] and r["mode"] == "fbs" and shop),
            "Проверь связь приёмки со складской операцией",
        )
        rows.append(_row(shop, r, job))
    rows.extend(_row(j["shop"], None, j) for j in remaining.values())
    return sorted(rows, key=lambda row: (row["sent"], row["id"]))


def legacy_output(w, rows, bills):
    """Translate only the response for an already open pre-upgrade tab."""
    receipts = w.of("receipt")
    aliases = {
        r["id"]: receipts[r["id"]]["posted"]
        for r in rows
        if r["posted"] and r["id"] in receipts
    }
    for bill in bills:
        bill["shipments"] = [aliases.get(k, k) for k in bill["shipments"]]
    return [r for r in rows if not r["posted"]]
