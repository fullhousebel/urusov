"""One independent synthetic warehouse register and local replies per case."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from unittest.mock import patch

from server import market_evidence as evidence
from server.market_access import stamp
from tests.sync_fixture import ozon_item, ozon_supply, wb_supply

BEFORE = "2025-12-31T20:59:59Z"
AFTER = "2026-01-01T00:00:00+03:00"
WB = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


def case(market="Ozon", mode="fbs"):
    seller = "123456" if market == "Ozon" else WB
    act = dict(accepted=BEFORE, quantities={"1": 6}, cancelled=False)
    ref = "123"
    manifest = {}
    if market == "Ozon":
        if mode == "fbs":
            routes = {"/v3/posting/fbs/get": ozon_item(ref, 6, stamp(BEFORE))}
        else:
            routes = ozon_supply()
            ref = "90"
            act.update(accepted=AFTER, declared={"1": 10}, boxes=["88"])
        replies = [dict(route=route, body=value) for route, value in routes.items()]
    elif mode == "fbs":
        act.update(accepted=None, quantities={}, cancelled=True)
        replies = [
            dict(
                route="orders",
                body=dict(orders=[dict(id=123, warehouseId=777)], next=0),
            ),
            dict(
                route="status",
                body=dict(
                    orders=[
                        dict(
                            id=123, wbStatus="declined_by_client", supplierStatus="new"
                        )
                    ]
                ),
            ),
        ]
    else:
        manifest[ref] = dict(destination=3, packages=[44])
        act.update(quantities={"1": 10}, declared={"1": 10}, boxes=["44"])
        replies = [
            dict(route=route, supply=123, body=value)
            for route, value in zip(
                ("supply", "goods", "package"), wb_supply().values(), strict=True
            )
        ]
    return dict(
        market=market,
        mode=mode,
        seller=seller,
        warehouse=777,
        as_of="2026-01-01T11:00:00Z",
        fbw=manifest,
        acts={ref: act},
        samples=[dict(lookup="123", seller=seller, warehouse=777, replies=replies)],
    )


def compare(data):
    return evidence.compare(evidence.Register.model_validate(data))


class Offline(unittest.TestCase):
    def setUp(self):
        for target in (
            "sqlite3.connect",
            "socket.socket",
            "http.client.HTTPSConnection",
        ):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def test_all_four_sources_and_scope(self):
        for market in ("Ozon", "Wildberries"):
            for mode in ("fbs", "fbo"):
                data = case(market, mode)
                report = compare(data)
                self.assertEqual(report["issues"], {})
                self.assertEqual(
                    report["matched"], int((market, mode) != ("Wildberries", "fbs"))
                )
                for change in (dict(warehouse=888), dict(seller="other")):
                    with patch.dict(data["samples"][0], change):
                        self.assertEqual(compare(data)["issues"]["unproven"], 1)

    def test_moscow_midnight_identical_retries_and_changed_units(self):
        data = case()
        act = data["acts"]["123"]
        act["accepted"] = "2025-12-31T23:59:59+03:00"
        data["samples"] *= 2
        self.assertEqual(
            compare(data), dict(matched=1, cancelled_before=0, repeats=1, issues={})
        )
        with patch.dict(act, accepted=AFTER, quantities={"2": 6}):
            self.assertEqual(compare(data)["issues"], {"time": 1, "units": 1})
        retry = deepcopy(data["samples"][0])
        data["samples"][1] = retry
        retry["replies"][0]["body"]["result"]["products"][0]["quantity"] = 8
        self.assertEqual(compare(data)["issues"], {"changed": 1})

    def test_missing_extra_split_invalid_time_and_cancellation(self):
        data = case()
        row = data["samples"][0]["replies"][0]["body"]["result"]
        data["acts"]["456"] = data["acts"].pop("123")
        self.assertEqual(compare(data)["issues"], {"unexpected": 1, "missing": 1})
        act = data["acts"]["123"] = data["acts"].pop("456")
        for change in (
            dict(parent_posting_number="other"),
            dict(is_multibox=True),
            dict(fact_delivery_date=None, shipment_date=BEFORE),
            dict(fact_delivery_date="2025-12-31T19:59:59-00:60"),
            dict(fact_delivery_date="2025-12-31T20:59:59"),
            dict(fact_delivery_date="2026-01-02T00:00:00Z"),
        ):
            with patch.dict(row, change):
                self.assertIn("unproven", compare(data)["issues"])
        row.update(status="cancelled", cancellation=dict(cancelled_after_ship=True))
        self.assertEqual(compare(data)["issues"], {"cancel": 1})
        act["cancelled"] = True
        self.assertEqual(compare(data)["matched"], 1)
        row["fact_delivery_date"] = None
        self.assertIn("unproven", compare(data)["issues"])
        row["cancellation"]["cancelled_after_ship"] = False
        act.update(accepted=None, quantities={})
        self.assertEqual(compare(data)["cancelled_before"], 1)
        row["fact_delivery_date"] = False
        self.assertIn("unproven", compare(data)["issues"])

    def test_partial_ozon_act_boxes_and_overage(self):
        data = case(mode="fbo")
        with patch.dict(data["acts"]["90"], boxes=["81"], declared={"1": 9}):
            self.assertEqual(compare(data)["issues"], {"boxes": 1, "declared": 1})
        replies = data["samples"][0]["replies"]
        line = replies[1]["body"]["supply_acts"][0]["items"][0]
        with patch.dict(line, approved_quantity=7):
            self.assertIn("unproven", compare(data)["issues"])
        with patch.dict(line, fact_quantity=11):
            self.assertIn("unproven", compare(data)["issues"])
        other = deepcopy(data["samples"][0])
        other["lookup"] = "124"
        order = other["replies"][0]["body"]["orders"][0]
        order.update(order_id=124)
        order["supplies"][0]["supply_id"] = 91
        other["replies"][1]["body"]["supply_id"] = 91
        other["replies"][2]["body"]["supplies_cargoes"][0]["supply_id"] = 91
        other["replies"][3]["body"]["supplies"][0]["supply_id"] = 91
        with (
            patch.dict(data, samples=[data["samples"][0], other]),
            patch.dict(data["acts"], {"91": data["acts"]["90"]}),
        ):
            self.assertEqual(compare(data)["issues"], {"shared_box": 1})
        tracking = replies[-1]["body"]["supplies"][0]["cargoes"][0]["tracking_info"]
        tracking["type"] = "EXPECTED_ARRIVAL"
        self.assertIn("unproven", compare(data)["issues"])

    def test_wb_scan_and_delivery_cannot_confirm_acceptance(self):
        data = case("Wildberries")
        replies = data["samples"][0]["replies"]
        replies[0]["body"]["orders"][0].update(
            scanDt=BEFORE, supplyId="s", scanPrice=10
        )
        for status in ("sorted", "sold", "canceled_by_client"):
            replies[1]["body"]["orders"][0].update(
                wbStatus=status, supplierStatus="complete"
            )
            self.assertIn("unproven", compare(data)["issues"])

    def test_wb_partial_act_and_correction(self):
        data = case("Wildberries", "fbo")
        replies = data["samples"][0]["replies"]
        data["acts"]["123"]["quantities"]["1"] = 7
        replies[0]["body"]["acceptedQuantity"] = replies[1]["body"][0][
            "acceptedQuantity"
        ] = 7
        self.assertEqual(compare(data)["matched"], 1)
        for change in (
            dict(correctedQuantity=1),
            dict(virtualTypeID=0),
            dict(actualWarehouseID=4),
            dict(factDate=None, supplyDate=BEFORE),
        ):
            with patch.dict(replies[0]["body"], change):
                self.assertIn("unproven", compare(data)["issues"])
        with patch.dict(data["fbw"], {"456": data["fbw"]["123"]}):
            self.assertEqual(compare(data)["issues"], {"missing": 1})
        replies[2]["supply"] = 444
        self.assertIn("unproven", compare(data)["issues"])

    def test_cli_no_raw_output_or_empty_success(self):
        def run(raw):
            with (
                patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw))),
                redirect_stdout(out),
            ):
                evidence.main()

        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("sys.argv", ["evidence"]))
        out = io.StringIO()
        data = case()
        data["samples"][0]["replies"][0]["body"]["result"]["other"] = "sensitive"
        raw = json.dumps(data).encode()
        with (
            patch.dict(os.environ, URUSOV_DB="forbidden"),
            self.assertRaises(SystemExit),
        ):
            run(raw)
        with self.assertRaises(SystemExit) as exc:
            run(b'{"token":"sensitive","token":1}')
        self.assertNotIn("sensitive", str(exc.exception))
        self.assertEqual(out.getvalue(), "")
        run(raw)
        self.assertEqual(
            json.loads(out.getvalue()),
            dict(matched=1, cancelled_before=0, repeats=0, issues={}),
        )
        with self.assertRaises(SystemExit):
            run(json.dumps(case("Wildberries")).encode())
        self.assertNotIn(WB, out.getvalue())
