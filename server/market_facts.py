"""Small read-only subset of the seller APIs. No order-changing methods."""

import re
from collections import Counter
from datetime import datetime, timezone

from .acceptance import Fact
from .core import check, require
from .market_access import stamp


def number(value):
    check(type(value) is int and 0 <= value <= 2**63 - 1)
    return value


def positive(value):
    check(number(value) > 0)
    return value


def numeric_ref(ref):
    check(re.fullmatch(r"[1-9][0-9]{0,18}", ref))
    return positive(int(ref))


def single(rows):
    check(isinstance(rows, list) and len(rows) == 1)
    return rows[0]


def ozon_fbs(api, ref):
    check(re.fullmatch(r"[A-Za-z0-9-]{1,100}", ref))
    item = api.ozon("/v3/posting/fbs/get", posting_number=ref)["result"]
    require(item["posting_number"] == ref and item["integration_type_flow"] == "ozon")
    require(positive(item["delivery_method"]["warehouse_id"]) == api.account.warehouse)
    state = item["status"]
    if state in ("awaiting_packaging", "awaiting_deliver", "acceptance_in_progress"):
        return None
    check(state in ("delivering", "delivered", "cancelled"))
    check(
        not item.get("parent_posting_number")
        and not (item.get("related_postings") or {}).get("related_posting_numbers")
        and not item.get("is_multibox")
        and not item.get("multi_box_qty")
        and not item.get("related_weight_postings")
    )
    actual = item.get("fact_delivery_date")
    cancelled = state == "cancelled"
    if cancelled and actual is None:
        # False means before assembly. True alone never proves a handover.
        check(
            item["cancellation"]["cancelled_after_ship"] is False
            and item.get("delivering_date") is None
        )
        return Fact(ref, cancelled=True)
    if cancelled:
        check(item["cancellation"]["cancelled_after_ship"] is True)
    accepted = stamp(actual)
    check(0 < accepted <= api.end)
    return Fact(
        ref,
        accepted,
        tuple(
            (str(positive(p["sku"])), positive(p["quantity"])) for p in item["products"]
        ),
        cancelled=cancelled,
    )


def ozon_fbo(api, ref, order=None):
    oid = numeric_ref(ref)
    if order is None:
        order = single(api.ozon("/v3/supply-order/get", order_ids=[ref])["orders"])
    require(positive(order["order_id"]) == oid)
    require(
        positive(order["order_tags"]["seller_warehouse_id"]) == api.account.warehouse
    )
    supply = single(order["supplies"])
    sid = positive(supply["supply_id"])
    if (
        supply["state"] == "REJECTED_AT_SUPPLY_WAREHOUSE"
        and order["state"] == supply["state"]
    ):
        return Fact(str(sid), cancelled=True)
    if supply["state"] != "COMPLETED":
        check(
            supply["state"]
            in (
                "DATA_FILLING",
                "READY_TO_SUPPLY",
                "ACCEPTED_AT_SUPPLY_WAREHOUSE",
                "IN_TRANSIT",
                "ACCEPTANCE_AT_STORAGE_WAREHOUSE",
                "REPORTS_CONFIRMATION_AWAITING",
            )
        )
        return None
    check(order["state"] == "COMPLETED")
    goods = api.ozon("/v1/supply-order/act/product/get", supply_id=sid)
    require(positive(goods["supply_id"]) == sid and not goods.get("skus_defects"))
    act = single(goods["supply_acts"])
    check(act["type"] == "ACCEPTANCE" and number(act["unidentified_quantity"]) == 0)
    quantities = tuple(
        (str(positive(p["sku_info"]["sku"])), number(p["fact_quantity"]))
        for p in act["items"]
    )
    check(
        quantities
        and len(dict(quantities)) == len(quantities)
        and any(n for _, n in quantities)
        and all(
            n <= positive(row["declared_quantity"])
            and (
                "approved_quantity" not in row or number(row["approved_quantity"]) == n
            )
            for (_, n), row in zip(quantities, act["items"])
        )
    )
    manifest = api.ozon("/v1/cargoes/supplies/get", supply_ids=[str(sid)])
    boxes = single(manifest["supplies_cargoes"])
    require(
        positive(boxes["supply_id"]) == sid
        and not manifest.get("not_found_supply_ids")
        and not boxes.get("transport_cargoes")
    )
    ids = [
        str(positive(c["cargo_id"])) for c in boxes["cargoes_without_transport_cargoes"]
    ]
    check(ids and len(ids) == len(set(ids)))
    detail = single(
        api.ozon("/v2/cargoes/get", supplies=[dict(supply_id=sid, cargo_ids=ids)])[
            "supplies"
        ]
    )
    require(
        positive(detail["supply_id"]) == sid and not detail.get("transport_cargoes")
    )
    dates, received = set(), []
    for cargo in detail["cargoes"]:
        tracking = cargo["tracking_info"]
        check(
            cargo["type"] == "BOX"
            and tracking["type"] == "ACTUAL_ARRIVAL"
            and tracking["status"] in ("PROCESSED", "ON_WAREHOUSE")
        )
        dates.add(stamp(tracking["arrival_at"]["date"]))
        received.append(str(positive(cargo["cargo_id"])))
    # An aggregate act cannot distribute SKUs or money across different receipt times.
    check(sorted(ids) == sorted(received) and len(dates) == 1)
    actual = dates.pop()
    check(0 < actual <= api.end)
    return Fact(
        str(sid),
        actual,
        quantities,
        tuple(ids),
        destination=(supply.get("storage_warehouse") or {}).get("name", ""),
        declared=tuple(
            (str(positive(p["sku_info"]["sku"])), number(p["declared_quantity"]))
            for p in act["items"]
        ),
    )


def wb_orders(api):
    cursor = 0
    orders = {}
    for _ in range(100):
        page = api.wb(
            "orders", limit=1000, next=cursor, dateFrom=api.start, dateTo=api.end
        )
        rows = page["orders"]
        check(isinstance(rows, list) and len(rows) <= 1000)
        following = number(page["next"])
        for item in rows:
            if positive(item["warehouseId"]) == api.account.warehouse:
                key = str(positive(item["id"]))
                check(key not in orders)
                orders[key] = (
                    item.get("supplyId"),
                    item.get("scanPrice"),
                    item.get("scanDt"),
                )
        if not following:
            return orders
        check(rows and following > cursor)
        cursor = following
    check(False)


def wb_fbs(api, ref, status=None):
    ident = numeric_ref(ref)
    if api.orders is None:
        api.orders = wb_orders(api)
    require(ref in api.orders)
    supply, price, scan = api.orders[ref]
    if status is None:
        status = single(api.wb("status", orders=[ident])["orders"])
    require(positive(status["id"]) == ident)
    state = status["wbStatus"]
    if state == "waiting" and price is None and scan is None:
        return None
    if (
        state in ("declined_by_client", "canceled")
        and supply in (None, "")
        and scan is None
        and price is None
        and status["supplierStatus"] in ("cancel", "new")
    ):
        return Fact(ref, cancelled=True)
    # scanDt belongs to the supply, not the unit. Even a sorted status and
    # scanPrice cannot establish the date of the individual item's acceptance.
    check(False, "Нет подтверждённого времени приёмки задания WB")


def wb_fbo(api, ref, job, info=None):
    # actualWarehouseID is a WB destination, not the seller's warehouse.
    # Require the warehouse's independent outbound package register.
    manifest = api.account.fbw.get(ref)
    require(manifest and manifest.job == job)
    sid = numeric_ref(ref)
    if info is None:
        info = api.wb("supply", sid)
    if positive(info["statusID"]) != 5:
        check(info["statusID"] in (1, 2, 3, 4, 6))
        return None
    require(positive(info["actualWarehouseID"]) == manifest.destination)
    check(
        number(info["boxTypeID"]) in (1, 2)
        and info.get("virtualTypeID") is None
        and info.get("correctedQuantity") is None
        and not info.get("depersonalizedQuantity")
        and not info.get("discrepancies")
    )
    actual = stamp(info["factDate"])
    check(0 < actual <= api.end)
    quantities, declared = {}, {}
    for page in range(100):
        rows = api.wb("goods", sid, limit=1000, offset=page * 1000)
        check(isinstance(rows, list) and len(rows) <= 1000)
        for item in rows:
            barcode = item["barcode"]
            check(
                isinstance(barcode, str)
                and barcode.strip()
                and barcode not in quantities
                and item.get("correctedQuantity") is None
            )
            quantities[barcode] = number(item["acceptedQuantity"])
            declared[barcode] = positive(item["quantity"])
            check(quantities[barcode] <= declared[barcode])
        if len(rows) < 1000:
            break
    else:
        check(False)
    check(sum(quantities.values()) == positive(info["acceptedQuantity"]))
    packages = api.wb("package", sid)
    packed, ids = Counter(), []
    for box in packages:
        ids.append(positive(box["packageId"]))
        total = 0
        for line in box["barcodes"]:
            n = positive(line["quantity"])
            packed[line["barcode"]] += n
            total += n
        check(total == positive(box["quantity"]))
    check(
        len(set(ids)) == len(ids)
        and packed == declared
        and sorted(ids) == sorted(manifest.packages)
    )
    check(sum(declared.values()) == positive(info["quantity"]))
    return Fact(
        ref,
        actual,
        tuple(quantities.items()),
        tuple(map(str, ids)),
        destination=info.get("actualWarehouseName", ""),
        declared=tuple(packed.items()),
    )


def ozon_postings(api):
    """The list identifies candidates only. Get the actual date from the detail."""

    def utc(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    query = dict(
        since=utc(api.start),
        to=utc(api.end),
        warehouse_ids=[str(api.account.warehouse)],
        integration_type_flow=["ozon"],
        statuses=["delivering", "delivered", "cancelled"],
    )
    cursor, seen, postings = "", set(), {}
    for _ in range(100):
        page = api.ozon("/v4/posting/fbs/list", filter=query, limit=100, cursor=cursor)
        rows = page["postings"]
        check(
            isinstance(rows, list)
            and len(rows) <= 100
            and type(page["has_next"]) is bool
        )
        for row in rows:
            if (
                positive(row["delivery_method"]["warehouse_id"])
                != api.account.warehouse
                or row["integration_type_flow"] != "ozon"
            ):
                continue
            ref = row["posting_number"]
            check(
                isinstance(ref, str)
                and re.fullmatch(r"[A-Za-z0-9-]{1,100}", ref)
                and row["status"] in query["statuses"]
            )
            check(ref not in postings or postings[ref] == row["status"])
            postings[ref] = row["status"]
        if not page["has_next"]:
            return postings
        cursor = page["cursor"]
        check(rows and isinstance(cursor, str) and cursor and cursor not in seen)
        seen.add(cursor)
    check(False)


def wb_statuses(api, refs):
    statuses = {}
    for i in range(0, len(refs), 1000):
        batch = refs[i : i + 1000]
        rows = api.wb("status", orders=[numeric_ref(r) for r in batch])["orders"]
        check(isinstance(rows, list) and len(rows) == len(batch))
        status = {str(positive(row["id"])): row for row in rows}
        check(set(status) == set(batch))
        statuses.update(status)
    return statuses


def ozon_supplies(api):
    """Fetch complete pages before committing any automatic matches."""
    cursor, seen, orders = "", set(), {}
    for _ in range(100):
        page = api.ozon(
            "/v3/supply-order/list",
            filter={"states": ["COMPLETED"]},
            limit=100,
            last_id=cursor,
            sort_by="ORDER_STATE_UPDATED_AT",
            sort_dir="DESC",
        )
        ids = page["order_ids"]
        check(isinstance(ids, list) and len(ids) <= 100)
        refs = [
            str(positive(n)) if type(n) is int else str(numeric_ref(n)) for n in ids
        ]
        for i in range(0, len(refs), 50):
            batch = refs[i : i + 50]
            rows = api.ozon("/v3/supply-order/get", order_ids=batch)["orders"]
            check(isinstance(rows, list) and len(rows) == len(batch))
            found = {str(positive(row["order_id"])): row for row in rows}
            check(set(found) == set(batch) and not orders.keys() & found.keys())
            orders.update(found)
        cursor = page["last_id"]
        if cursor in (None, ""):
            check(len(ids) < 100)
            return orders
        check(ids and isinstance(cursor, str) and cursor not in seen)
        seen.add(cursor)
    check(False)
