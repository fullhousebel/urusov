"""Disposable shop, API fixtures and worker. Never use a real seller connection."""

import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import market_sync as worker
from server.acceptance import Fact, record_fact
from server.core import ACTIONS, Problem, transaction
from server.market_facts import stamp
from tests import test_live
from tests.sync_fixture import ozon_item, setup

O, WB = test_live.MARKETS
SELLERS = {O: "123456", WB: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"}
BEFORE = stamp("2025-12-31T20:59:59Z")
AFTER = BEFORE + 1


class Acceptance(test_live.Base):
    receive = test_live.Stock.receive
    allocate = test_live.Stock.allocate
    free = test_live.Stock.free

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(worker.time, "time", return_value=AFTER + 600))
        self.a = self.member()
        self.p = self.receive()
        self.call("tariff", service="unit", price=3000, now=BEFORE - 100)
        self.call("tariff", service="box", price=20000, now=BEFORE - 100)

    def prepare(self, mode="fbs", market=O, n=10):
        if mode == "fbs":
            self.allocate(self.p, n, market=market)
        self.key = self.call(
            "shipment",
            self.a,
            shop=self.a,
            market=market,
            mode=mode,
            ref="123",
            destination="Склад" if mode == "fbo" else None,
            lines=[dict(position=self.p, qty=n)],
            now=BEFORE - 10,
        )
        self.account = setup(self.view(self.a)["jobs"][0], SELLERS[market])
        self.profile = {"sid": SELLERS[WB]}
        self.roles = {"roles": [{"methods": sorted(worker.OZON_READ)}]}
        self.fbs = ozon_item("123", n, BEFORE)
        self.routes = {"/v3/posting/fbs/get": self.fbs}

    def sync(self):
        def read(host, path, body=None):
            if path == "/v1/roles":
                return self.roles
            return self.routes[path]

        with (
            patch.object(worker, "_read", return_value=self.profile),
            patch.object(worker.Reader, "_request", side_effect=read),
        ):
            return dict(worker.sync(self.account))

    def test_midnight_old_discount_and_tariff(self):
        self.prepare()
        self.call("tariff", service="unit", price=9000, now=AFTER)
        self.call("discount", shop=self.a, market=O, unit=50, box=0, now=AFTER)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        job = self.view()["jobs"][0]
        self.assertEqual(job["sent"], BEFORE)
        self.assertEqual(job["invoice"]["total"], 30000)
        self.assertEqual(job["invoice"]["due"], "2026-01-01")
        self.assertEqual(self.view()["shipped"], 10)
        self.assertEqual(self.free(), 90)
        self.assertEqual(stamp("2026-01-01T00:00:00+03:00"), AFTER)
        self.assertEqual(
            [x["month"] for x in self.view(self.a)["statements"] if x["billed"]],
            ["2025-12"],
        )

    def test_missing_ambiguous_time_wrong_warehouse_and_mismatch(self):
        self.prepare()
        item = self.fbs["result"]
        item.update(
            shipment_date="2025-12-31T20:59:59Z", delivering_date="2025-12-31T20:59:59Z"
        )
        for date in (
            None,
            "2025-12-31",
            "2025-12-31T20:59:59",
            "2025-12-31T20:00:00Z",
            "2099-01-01T00:00:00Z",
        ):
            item.update(fact_delivery_date=date)
            self.assertEqual(self.sync(), {"review": 1})
        item.update(fact_delivery_date="2025-12-31T20:59:59Z")
        for k, v in [
            ("delivery_method", {"warehouse_id": 999}),
            ("posting_number", "1234"),
            ("integration_type_flow", "non_integrated"),
            ("products", [dict(sku=2, quantity=10)]),
            ("products", [dict(sku=1, quantity=True)]),
            ("products", [dict(sku=1, quantity=9)]),
        ]:
            with patch.dict(item, {k: v}):
                self.assertEqual(self.sync(), {"review": 1})
        self.assertTrue(self.view()["jobs"][0]["review"])
        self.assertEqual(self.view()["shipped"], 0)
        self.assertEqual(self.view(self.a)["positions"][0]["physical"], 100)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertNotIn("review", self.view()["jobs"][0])

    def test_cancel_before_and_stale_delivery(self):
        self.prepare()
        with patch.dict(
            self.fbs["result"],
            status="cancelled",
            fact_delivery_date=None,
            cancellation={"cancelled_after_ship": False},
        ):
            self.assertEqual(self.sync(), {"cancelled": 1})
        self.assertEqual(self.free(), 100)
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["shipped"], 0)

    def test_cancel_after_does_not_reverse(self):
        self.prepare()
        self.assertEqual(self.sync(), {"accepted": 1})
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"late_cancel": 1})
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.free(), 90)
        self.assertEqual(self.view()["jobs"][0]["invoice"]["total"], 30000)
        self.assertEqual(self.view()["shipped"], 10)

    def test_race_and_changed_data(self):
        self.prepare()
        fact = Fact("123", BEFORE, (("1", 10),))
        with ThreadPoolExecutor(2) as pool:
            result = list(
                pool.map(
                    lambda _: record_fact(self.account, self.key, "fbs", "123", fact),
                    range(2),
                )
            )
        self.assertCountEqual(result, ["accepted", "duplicate"])
        self.fbs["result"]["fact_delivery_date"] = "2026-01-01T00:00:00+03:00"
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 10)
        self.assertEqual(self.view()["jobs"][0]["sent"], BEFORE)

    def test_access_and_credentials(self):
        self.prepare()
        self.assertNotIn("record_fact", ACTIONS)
        self.assertNotIn("sync", ACTIONS)
        self.assertNotIn(self.account.token.get_secret_value(), repr(self.account))
        self.assertEqual(self.view(self.member())["jobs"], [])
        self.roles["roles"][0]["methods"].append("/v1/supply-order/act/accept")
        with self.assertRaises(Problem):
            self.sync()
        with transaction() as db:
            db.execute("UPDATE users SET enabled=0 WHERE id=?", (self.a,))
        with self.assertRaises(Problem):
            self.sync()

    def fbo(self):
        self.prepare("fbo")
        self.routes = {
            "/v3/supply-order/get": {
                "orders": [
                    dict(
                        order_id=123,
                        state="COMPLETED",
                        order_tags=dict(seller_warehouse_id=777),
                        supplies=[dict(supply_id=90, state="COMPLETED")],
                    )
                ]
            },
            "/v1/supply-order/act/product/get": dict(
                supply_id=90,
                supply_acts=[
                    dict(
                        act_id=42,
                        type="ACCEPTANCE",
                        unidentified_quantity=0,
                        items=[
                            dict(
                                sku_info=dict(sku=1),
                                fact_quantity=6,
                                declared_quantity=10,
                            )
                        ],
                    )
                ],
            ),
            "/v1/cargoes/supplies/get": dict(
                supplies_cargoes=[
                    dict(
                        supply_id=90,
                        cargoes_without_transport_cargoes=[dict(cargo_id=88)],
                    )
                ]
            ),
            "/v2/cargoes/get": dict(
                supplies=[
                    dict(
                        supply_id=90,
                        cargoes=[
                            dict(
                                cargo_id=88,
                                type="BOX",
                                tracking_info=dict(
                                    status="PROCESSED",
                                    type="ACTUAL_ARRIVAL",
                                    arrival_at=dict(date="2026-01-01T00:00:00+03:00"),
                                ),
                            )
                        ],
                    )
                ]
            ),
        }

    def test_partial_fbo_reservation_and_return(self):
        self.fbo()
        self.call(
            "progress", self.a, key=self.key, expected="pending", step="request_cancel"
        )
        self.assertEqual(self.sync(), {"partial": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        state = self.view()
        self.assertEqual(state["shipped"], 6)
        pending, sent = state["jobs"]
        self.assertEqual(pending["lines"][0]["qty"], 4)
        self.assertEqual(sent["invoice"]["total"], 38000)
        self.assertEqual(sent["invoice"]["due"], "2026-01-01")
        self.assertEqual(sent["sent"], AFTER)
        self.assertEqual(self.free(), 90)
        self.call("progress", key=self.key, step="approve_cancel", expected="pending")
        self.assertEqual(self.free(), 94)
        self.call(
            "returned", key=sent["id"], index=0, qty=2, reference="return", usable=True
        )
        self.assertEqual(self.free(), 96)

    def test_planned_fbo_and_conflicting_boxes(self):
        self.fbo()
        cargo = self.routes["/v2/cargoes/get"]["supplies"][0]["cargoes"][0]
        cargo["tracking_info"]["type"] = "EXPECTED_ARRIVAL"
        self.assertEqual(self.sync(), {"review": 1})
        cargo["tracking_info"]["type"] = "ACTUAL_ARRIVAL"
        cargo["cargo_id"] = 44
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 0)

    def test_wb_fbw_manifest(self):
        self.prepare("fbo", WB)
        self.routes = {
            "/api/v1/supplies/123": dict(
                statusID=5,
                boxTypeID=1,
                actualWarehouseID=3,
                factDate="2025-12-31T20:59:59Z",
                acceptedQuantity=10,
            ),
            "/api/v1/supplies/123/goods?limit=1000&offset=0": [
                dict(barcode="1", acceptedQuantity=10)
            ],
            "/api/v1/supplies/123/package": [
                dict(
                    packageId=44, quantity=10, barcodes=[dict(barcode="1", quantity=10)]
                )
            ],
        }
        self.assertEqual(self.sync(), {"review": 1})
        self.account.fbw["123"] = worker.Manifest(
            job=self.key, destination=3, packages=[44]
        )
        with patch.dict(self.routes["/api/v1/supplies/123"], statusID=4):
            self.assertEqual(self.sync(), {"pending": 1})
        with patch.dict(self.routes["/api/v1/supplies/123"], correctedQuantity=2):
            self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["jobs"][0]["invoice"]["total"], 50000)

    def test_wb_no_substitution_of_scan(self):
        self.prepare("fbs", WB, 1)
        with patch.object(worker.time, "time", return_value=AFTER + 600):
            path = f"/api/v3/orders?limit=1000&next=0&dateFrom={AFTER + 600 - 28 * 86400}&dateTo={AFTER + 600}"
            self.routes = {
                path: dict(
                    next=0,
                    orders=[
                        dict(id=123, warehouseId=777, supplyId="WB-1", scanPrice=10)
                    ],
                ),
                "/api/v3/orders/status": dict(
                    orders=[dict(id=123, wbStatus="sorted", supplierStatus="complete")]
                ),
            }
            self.assertEqual(self.sync(), {"review": 1})
            self.assertEqual(self.view()["shipped"], 0)
            self.routes[path]["orders"][0].update(supplyId=None, scanPrice=None)
            self.routes["/api/v3/orders/status"]["orders"][0].update(
                wbStatus="declined_by_client", supplierStatus="new"
            )
            self.assertEqual(self.sync(), {"cancelled": 1})

    def test_transport_no_redirect_or_secrets(self):
        self.prepare()
        with patch.object(worker.http.client, "HTTPSConnection") as connector:
            api = worker.Reader(self.account)
            api.methods = worker.OZON_READ
            with self.assertRaises(Problem):
                api.ozon("/v1/supply-order/act/accept", supply_id=123)
            connector.assert_not_called()
            connection = connector.return_value
            connection.getresponse.return_value.status = 302
            with self.assertRaises(worker.Unavailable):
                api.ozon("/v3/posting/fbs/get", posting_number="123")
            connection.request.assert_called_once()
            self.assertEqual(
                connection.request.call_args.args, ("POST", "/v3/posting/fbs/get")
            )
        secret = self.account.token.get_secret_value()
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=tmp),
        ):
            Path(tmp, "account").write_text(json.dumps({"token": secret}))
            output = io.StringIO()
            with redirect_stdout(output), self.assertRaises(SystemExit) as failure:
                worker.main()
            self.assertNotIn(secret, str(failure.exception) + output.getvalue())

    def test_explicit_rejection_and_uncertain_cancellation(self):
        self.fbo()
        order = self.routes["/v3/supply-order/get"]["orders"][0]
        order["state"] = order["supplies"][0]["state"] = "CANCELLED"
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.free(), 90)
        order["state"] = order["supplies"][0]["state"] = "REJECTED_AT_SUPPLY_WAREHOUSE"
        self.assertEqual(self.sync(), {"cancelled": 1})
        self.assertEqual(self.free(), 100)
        self.assertEqual(self.view()["shipped"], 0)

    def test_stale_data_after_account_revocation_and_manual_history(self):
        self.prepare()
        fact = Fact("123", BEFORE, (("1", 10),))
        with transaction() as db:
            db.execute("DELETE FROM shop_bindings")
        with self.assertRaises(Problem):
            record_fact(self.account, self.key, "fbs", "123", fact)
        self.assertEqual(self.view()["shipped"], 0)
        self.account = setup(self.view(self.a)["jobs"][0])
        self.assertEqual(self.sync(), {"accepted": 1})
        # Simulate the original pre-import format with no API receipt.
        with transaction() as db:
            db.execute("DELETE FROM records WHERE kind='receipt'")
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.source') WHERE kind='job'"
            )
        self.assertEqual(self.sync(), {})
        with self.assertRaises(Problem):
            record_fact(self.account, self.key, "fbs", "123", fact)
        self.assertEqual(self.view()["shipped"], 10)

    def test_wb_profile_and_warehouse(self):
        self.prepare("fbs", WB, 1)
        self.profile = {"sid": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"}
        with self.assertRaises(Problem):
            self.sync()
        self.profile = {"sid": SELLERS[WB]}
        with patch.object(
            worker.Reader,
            "wb",
            return_value={"orders": [{"id": 123, "warehouseId": 666}], "next": 0},
        ):
            self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.free(), 99)

    def test_ozon_same_box_other_order(self):
        self.fbo()
        self.assertEqual(self.sync(), {"partial": 1})
        other = self.call(
            "shipment",
            self.a,
            shop=self.a,
            market=O,
            mode="fbo",
            ref="456",
            destination="Склад",
            lines=[dict(position=self.p, qty=4)],
            now=BEFORE - 10,
        )
        fact = Fact("199", AFTER, (("1", 4),), ("88",))
        with self.assertRaises(Problem):
            record_fact(self.account, other, "fbo", "456", fact)
        self.assertEqual(self.view()["shipped"], 6)
