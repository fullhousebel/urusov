"""Small read-only subset of the seller APIs. No order-changing methods."""

import re
from collections import Counter
from datetime import datetime

from .acceptance import Fact
from .core import check, require


def stamp(value):
    check(
        isinstance(value, str)
        and re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", value
        )
        and not value.endswith("-00:00")
    )
    return int(datetime.fromisoformat(value).timestamp())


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
    if cancelled and not actual:
        # Positive evidence of cancellation before shipment, not just an absent date.
        check(
            item["cancellation"]["cancelled_after_ship"] is False
            and not item.get("delivering_date")
        )
        return Fact(ref, cancelled=True)
    if cancelled:
        check(item["cancellation"]["cancelled_after_ship"] is True)
    return Fact(
        ref,
        stamp(actual),
        tuple(
            (str(positive(p["sku"])), positive(p["quantity"])) for p in item["products"]
        ),
        cancelled=cancelled,
    )


def ozon_fbo(api, ref):
    oid = numeric_ref(ref)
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
    return Fact(str(sid), dates.pop(), quantities, tuple(ids))


def wb_orders(api):
    cursor = 0
    orders = {}
    for _ in range(100):
        page = api.wb(
            "orders", limit=1000, next=cursor, dateFrom=api.start, dateTo=api.end
        )
        for item in page["orders"]:
            if positive(item["warehouseId"]) == api.account.warehouse:
                key = str(positive(item["id"]))
                check(key not in orders)
                orders[key] = (item.get("supplyId"), item.get("scanPrice"))
        if not page["orders"] or not page["next"]:
            return orders
        check(positive(page["next"]) > cursor)
        cursor = page["next"]
    check(False)


def wb_fbs(api, ref):
    ident = numeric_ref(ref)
    if api.orders is None:
        api.orders = wb_orders(api)
    require(ref in api.orders)
    supply, price = api.orders[ref]
    status = single(api.wb("status", orders=[ident])["orders"])
    require(positive(status["id"]) == ident)
    state = status["wbStatus"]
    if state == "waiting":
        return None
    if (
        state in ("declined_by_client", "canceled")
        and not supply
        and price is None
        and status["supplierStatus"] in ("cancel", "new")
    ):
        return Fact(ref, cancelled=True)
    # scanDt belongs to the supply, not the unit. Even a sorted status and
    # scanPrice cannot establish the date of the individual item's acceptance.
    check(False, "Нет подтверждённого времени приёмки задания WB")


def wb_fbo(api, ref, job):
    # actualWarehouseID is a WB destination, not the seller's warehouse.
    # Require the warehouse's independent outbound package register.
    manifest = api.account.fbw.get(ref)
    require(manifest and manifest.job == job)
    sid = numeric_ref(ref)
    info = api.wb("supply", sid)
    if positive(info["statusID"]) != 5:
        check(info["statusID"] in (1, 2, 3, 4, 6))
        return None
    require(positive(info["actualWarehouseID"]) == manifest.destination)
    check(
        number(info["boxTypeID"]) in (1, 2)
        and info.get("correctedQuantity") is None
        and not info.get("depersonalizedQuantity")
        and not info.get("discrepancies")
    )
    actual = stamp(info["factDate"])
    quantities = {}
    for page in range(100):
        rows = api.wb("goods", sid, limit=1000, offset=page * 1000)
        check(isinstance(rows, list) and len(rows) <= 1000)
        for item in rows:
            barcode = item["barcode"]
            check(
                isinstance(barcode, str)
                and barcode not in quantities
                and item.get("correctedQuantity") is None
            )
            quantities[barcode] = positive(item["acceptedQuantity"])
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
    check(packed == quantities and sorted(ids) == sorted(manifest.packages))
    return Fact(ref, actual, tuple(quantities.items()), tuple(map(str, ids)))
