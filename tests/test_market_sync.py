"""Disposable shop, API fixtures and worker. Never use a real seller connection."""

import io
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import market_sync as worker
from server.__main__ import main
from server.acceptance import Fact, record_fact
from server.core import ACTIONS, Problem, init, transaction
from server.market_facts import stamp
from tests import test_live
from tests.sync_fixture import legacy_order, ozon_item, setup

O, WB = test_live.MARKETS
SELLERS = {O: "123456", WB: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"}
BEFORE = stamp("2025-12-31T20:59:59Z")
AFTER = BEFORE + 1


class MarketCase(test_live.Base):
    receive = test_live.Stock.receive
    allocate = test_live.Stock.allocate
    free = test_live.Stock.free

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(worker.time, "time", return_value=AFTER + 600))
        self.a = self.member()
        with patch.object(worker.time, "time", return_value=BEFORE - 50):
            self.p = self.receive()
        self.call("tariff", service="unit", price=3000, now=BEFORE - 100)
        self.call("tariff", service="box", price=20000, now=BEFORE - 100)

    def prepare(self, mode="fbs", market=O, n=10):
        if mode == "fbs":
            self.allocate(self.p, n, market=market)
            self.key = legacy_order(
                self.lead, self.a, self.p, n, market=market, now=BEFORE - 10
            )
        else:
            self.key = self.call(
                "shipment",
                self.a,
                shop=self.a,
                market=market,
                mode=mode,
                destination="Склад",
                lines=[dict(position=self.p, qty=n)],
                now=BEFORE - 10,
            )
            # Historical jobs carried the external order ID as ref before discovery.
            with transaction() as db:
                db.execute(
                    "UPDATE records SET data=json_remove(json_set(data,'$.ref','123'),'$.internal') WHERE id=?",
                    (self.key,),
                )
        self.account = setup(self.view()["jobs"][0], SELLERS[market])
        self.profile = {"sid": SELLERS[WB]}
        self.roles = {"roles": [{"methods": sorted(worker.OZON_READ)}]}
        self.fbs = ozon_item("123", n, BEFORE)
        self.routes = {"/v3/posting/fbs/get": self.fbs}

    def sync(self):
        def read(host, path, body=None):
            if path == "/v1/roles":
                return self.roles
            if path == "/v4/posting/fbs/list":
                return self.routes.get(path, {"has_next": False, "postings": []})
            if path.startswith("/api/v3/orders?") and path not in self.routes:
                return {"next": 0, "orders": []}
            return self.routes[path]

        with (
            patch.object(worker, "_read", return_value=self.profile),
            patch.object(worker.Reader, "_request", side_effect=read),
        ):
            return dict(worker.sync(self.account))

    def discovery(self, market=O):
        with patch.object(worker.time, "time", return_value=BEFORE - 100):
            self.p = self.receive(item=dict(test_live.ITEM, sku="new"))
        position = self.view(self.a)["positions"][-1]
        self.account = setup(
            dict(shop=self.a, market=market, lines=[position]), SELLERS[market]
        )
        self.profile = {"sid": SELLERS[WB]}
        self.roles = {"roles": [{"methods": sorted(worker.OZON_READ)}]}
        self.fbs = ozon_item("100-20-1", 6, BEFORE)
        self.routes = {
            "/v4/posting/fbs/list": dict(has_next=False, postings=[self.fbs["result"]]),
            "/v3/posting/fbs/get": self.fbs,
        }

    def statement(self):
        rows = self.view(self.a)["statements"]
        return [(r["month"], r["fbs"], r["billed"]) for r in rows if r["fbs"]]

    def release(self, reserved=96):
        self.call(
            "allocate",
            self.a,
            position=self.p,
            market=WB,
            bucket="held",
            previous=reserved,
            qty=0,
            verified=False,
        )


class Acceptance(MarketCase):
    def test_local_cancel_then_handover_with_unavailable_stock(self):
        # This particular lot arrived after handover and cannot cover the release.
        self.p = self.receive(item=dict(test_live.ITEM, sku="late"))
        self.prepare()
        self.call("progress", key=self.key, step="cancel", expected="ordered")
        old = self.view()["jobs"][0]
        self.routes["/v4/posting/fbs/list"] = dict(
            has_next=False, postings=[self.fbs["result"]]
        )
        for _ in range(2):
            self.assertEqual(self.sync(), {"review": 1})
            lead = self.view()
            self.assertEqual(lead["jobs"], [old])
            self.assertEqual(lead["shipped"], 10)
            self.assertEqual(lead["fbsReviews"][0]["issues"], ["local_cancel", "stock"])
            self.assertEqual(self.view(self.a)["unpostedFbs"][0]["sent"], BEFORE)
            self.assertEqual(self.statement(), [("2025-12", 10, 30000)])
            self.assertEqual(self.view(self.a)["positions"][-1]["free"], 100)

    def test_local_cancel_then_handover_relist_and_late_cancel(self):
        self.discovery()
        self.allocate(self.p, 6)
        key = legacy_order(
            self.lead, self.a, self.p, 6, ref="100-20-1", now=BEFORE - 10
        )
        self.call(
            "progress",
            key=key,
            expected="ordered",
            step="cancel",
            relist=True,
            now=BEFORE - 5,
        )
        old = self.view()["jobs"][0]
        # Even if the list omits the reservation, a direct lookup can prove delivery.
        listing = self.routes["/v4/posting/fbs/list"]
        with patch.dict(listing, postings=[]):
            self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"late_cancel": 1})
        self.assertEqual(self.sync(), {})
        lead = self.view()
        self.assertEqual(len(lead["jobs"]), 2)
        self.assertIn(old, lead["jobs"])
        job = next(j for j in lead["jobs"] if j["state"] == "sent")
        self.assertEqual(job["history"][0]["previous"], key)
        self.assertEqual(lead["shipped"], 6)
        self.assertEqual(lead["positions"][-1]["physical"], 94)
        self.assertEqual(lead["positions"][-1]["free"], 94)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        init()

    def test_legacy_and_new_orders_share_inclusive_cutoff(self):
        self.prepare()
        self.account.import_from = "2026-01-01T00:00:00+03:00"
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.statement(), [])
        self.assertEqual(self.view()["positions"][0]["ordered"], 10)
        self.fbs["result"]["fact_delivery_date"] = self.account.import_from
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.statement(), [("2026-01", 10, 30000)])
        self.assertEqual(self.view()["jobs"][0]["sent"], AFTER)

    def test_late_order_holds_reserve_without_hiding_handover(self):
        self.discovery()
        self.allocate(self.p, 8)
        key = legacy_order(self.lead, self.a, self.p, 6, ref="100-20-1")
        for _ in range(2):
            self.assertEqual(self.sync(), {"review": 1})
            lead = self.view()
            self.assertEqual(lead["fbsReviews"][0]["issues"], ["late_order"])
            self.assertEqual(lead["shipped"], 6)
            self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
            position = lead["positions"][-1]
            self.assertEqual(
                (position["physical"], position["ordered"], position["free"]),
                (100, 6, 92),
            )
            self.assertFalse(lead["picking"])
            seller = self.view(self.a)
            self.assertFalse(seller["jobs"])
            self.assertNotIn("fbsReviews", seller)
            self.assertEqual(seller["unpostedFbs"][0]["sent"], BEFORE)
        with self.assertRaises(Problem):
            self.call("progress", key=key, step="cancel", expected="ordered")

    def test_earlier_actual_time_is_preserved_even_without_price(self):
        self.prepare()
        earlier = "2025-12-31T20:00:00Z"
        self.fbs["result"]["fact_delivery_date"] = earlier
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.statement(), [("2025-12", 10, 0)])
        self.assertEqual(
            self.view()["fbsReviews"][0]["issues"], ["late_order", "tariff"]
        )
        self.assertEqual(self.view(self.a)["unpostedFbs"][0]["sent"], stamp(earlier))
        self.fbs["result"]["fact_delivery_date"] = "2025-12-31T20:59:59Z"
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view(self.a)["unpostedFbs"][0]["sent"], stamp(earlier))

    def test_relinked_seller_does_not_duplicate_receipt(self):
        self.discovery()
        self.assertEqual(self.sync(), {"accepted": 1})
        new = self.member()
        with transaction() as db:
            db.execute("UPDATE shop_bindings SET uid=? WHERE uid=?", (new, self.a))
        self.account.user = new
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view(new)["unpostedFbs"], [])
        self.assertEqual(self.view(new)["jobs"], [])
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_same_number_at_new_warehouse_is_not_a_replay(self):
        self.discovery()
        self.assertEqual(self.sync(), {"accepted": 1})
        self.account.warehouse = 888
        self.fbs["result"]["delivery_method"]["warehouse_id"] = 888
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_new_posting_before_start_is_not_backfilled(self):
        self.discovery()
        self.account.import_from = "2026-01-01T00:00:00+03:00"
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.statement(), [])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)
        self.fbs["result"]["fact_delivery_date"] = self.account.import_from
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.statement(), [("2026-01", 6, 18000)])

    def test_inventory_and_unique_external_identity(self):
        self.prepare()

        def inventory(status):
            output = io.StringIO()
            with patch("sys.argv", ["server", "check-fbs"]), redirect_stdout(output):
                if status:
                    with self.assertRaises(SystemExit) as exc:
                        main()
                    self.assertEqual(exc.exception.code, status)
                else:
                    main()
            return json.loads(output.getvalue())

        self.assertEqual(
            inventory(0),
            dict(openJobs=[dict(id=self.key, state="ordered", qty=10)], conflicts=[]),
        )
        self.assertEqual(self.sync(), {"accepted": 1})
        duplicate = """INSERT INTO records SELECT 'copy',kind,
                  json_set(data,'$.id','copy','$.shop','other','$.warehouse',123)
                  FROM records WHERE kind='receipt'"""
        with transaction() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(duplicate)
            # Simulate a pre-index installation with conflicting evidence.
            db.execute("DROP INDEX unique_fbs_receipt")
            db.execute(duplicate)
            ids = [
                row[0]
                for row in db.execute(
                    "SELECT id FROM records WHERE kind='receipt' ORDER BY id"
                )
            ]
        expected = dict(openJobs=[], conflicts=[ids])
        self.assertEqual(inventory(1), expected)
        with self.assertRaises(Problem):
            init()
        self.assertEqual(inventory(1), expected)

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
            # A real earlier handover is valid (covered by the late-order regression).
            "2025-12-31T20:00:00+99:00",
            "2099-01-01T00:00:00Z",
        ):
            item.update(fact_delivery_date=date)
            self.assertEqual(self.sync(), {"review": 1})
        item.update(fact_delivery_date="2025-12-31T20:59:59Z")
        for k, v in [
            ("delivery_method", {"warehouse_id": 999}),
            ("posting_number", "1234"),
            ("integration_type_flow", "non_integrated"),
            ("products", [dict(sku=2, quantity=0)]),
            ("products", [dict(sku=1, quantity=True)]),
            ("products", [dict(sku=1, quantity=9), dict(sku=1, quantity=1)]),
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

    def wb_manifest(self):
        self.prepare("fbo", WB)
        self.routes = {
            "/api/v1/supplies/123": dict(
                statusID=5,
                boxTypeID=1,
                actualWarehouseID=3,
                actualWarehouseName="Склад",
                quantity=10,
                factDate="2025-12-31T20:59:59Z",
                acceptedQuantity=10,
            ),
            "/api/v1/supplies/123/goods?limit=1000&offset=0": [
                dict(barcode="1", acceptedQuantity=10, quantity=10)
            ],
            "/api/v1/supplies/123/package": [
                dict(
                    packageId=44, quantity=10, barcodes=[dict(barcode="1", quantity=10)]
                )
            ],
        }

    def test_wb_fbw_manifest(self):
        self.wb_manifest()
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
        self.account = setup(self.view()["jobs"][0])
        self.assertEqual(self.sync(), {"accepted": 1})
        # Simulate the original pre-import format with no API receipt.
        with transaction() as db:
            db.execute("DELETE FROM records WHERE kind='receipt'")
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.source') WHERE kind='job'"
            )
        self.routes["/v4/posting/fbs/list"] = dict(
            has_next=False, postings=[self.fbs["result"]]
        )
        old = self.view()["jobs"]
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["jobs"], old)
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
            destination="Склад",
            lines=[dict(position=self.p, qty=4)],
            now=BEFORE - 10,
        )
        ref = self.view()["jobs"][-1]["ref"]
        fact = Fact("199", AFTER, (("1", 4),), ("88",))
        with self.assertRaises(Problem):
            record_fact(self.account, other, "fbo", ref, fact)
        self.assertEqual(self.view()["shipped"], 6)

    def test_discovered_without_order_midnight_and_replay(self):
        self.discovery()
        self.assertFalse(self.view()["jobs"])
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        job = self.view()["jobs"][0]
        self.assertEqual((job["sent"], job["invoice"]["total"]), (BEFORE, 18000))
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.view()["shipped"], 6)
        self.assertFalse(self.view(self.member())["jobs"])
        self.assertNotIn("history", self.view(self.a)["jobs"][0])
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"late_cancel": 1})
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)

    def test_discovery_early_cancellation_and_stale_response(self):
        self.discovery()
        with patch.dict(
            self.fbs["result"],
            status="cancelled",
            fact_delivery_date=None,
            cancellation={"cancelled_after_ship": False},
        ):
            self.assertEqual(self.sync(), {"cancelled": 1})
            self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.sync(), {"review": 1})
        self.assertFalse(self.view()["jobs"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)

    def test_discovery_warehouse_time_and_reserves(self):
        self.discovery()
        row = self.fbs["result"]
        with patch.dict(row, delivery_method={"warehouse_id": 888}):
            self.assertEqual(self.sync(), {})
        for change in (
            dict(delivery_method={"warehouse_id": 888}),
            dict(fact_delivery_date=None, shipment_date="2025-12-31T23:59:59+03:00"),
            dict(fact_delivery_date="2026-01-01T22:00:00Z"),
            dict(products=[]),
        ):
            with patch.dict(
                self.routes, {"/v3/posting/fbs/get": {"result": dict(row, **change)}}
            ):
                self.assertEqual(self.sync(), {"review": 1})
        self.allocate(self.p, 96, market=WB)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertFalse(self.view()["jobs"])
        self.assertEqual(self.view()["positions"][-1]["free"], 4)
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["stock"])

    def test_discovery_concurrent_and_listing(self):
        from server.acceptance import import_fbs

        self.discovery()
        self.allocate(self.p, 9)
        fact = Fact("100-20-1", BEFORE, (("1", 6),))
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(
                pool.map(lambda _: import_fbs(self.account, fact), range(2))
            )
        self.assertCountEqual(outcomes, ["accepted", "duplicate"])
        self.assertEqual(self.view()["positions"][-1]["listed"], 3)
        self.assertEqual(self.view()["positions"][-1]["free"], 91)

    def test_wb_discovery_does_not_invent_date(self):
        self.discovery(WB)
        path = f"/api/v3/orders?limit=1000&next=0&dateFrom={AFTER + 600 - 28 * 86400}&dateTo={AFTER + 600}"
        self.routes = {
            path: dict(
                next=0,
                orders=[
                    dict(
                        id=45,
                        warehouseId=777,
                        scanPrice=10,
                        supplyId="WB-1",
                        scanDt="2025-12-31T20:59:59Z",
                    ),
                    dict(id=46, warehouseId=888),
                ],
            ),
            "/api/v3/orders/status": dict(
                orders=[dict(id=45, wbStatus="sorted", supplierStatus="complete")]
            ),
        }
        self.assertEqual(self.sync(), {"review": 1})
        self.assertFalse(self.view()["jobs"])
        self.routes[path]["orders"][0].update(supplyId=None, scanPrice=None)
        self.routes["/api/v3/orders/status"]["orders"][0].update(
            wbStatus="canceled", supplierStatus="cancel"
        )
        self.assertEqual(self.sync(), {"cancelled": 1})

    def test_seller_cannot_create_or_mutate_fbs(self):
        self.discovery()
        self.assertNotIn("reconcile", ACTIONS)
        args = dict(
            shop=self.a,
            market=O,
            mode="fbs",
            ref="100-20-1",
            lines=[dict(position=self.p, qty=6)],
        )
        self.allocate(self.p, 10)
        with self.assertRaises(Problem):
            self.call("shipment", self.a, **args)
        with self.assertRaises(Problem):
            self.call("shipment", **args)
        key = legacy_order(self.lead, self.a, self.p, 6, ref=args["ref"])
        self.assertFalse(self.view(self.a)["jobs"])
        with self.assertRaises(Problem):
            self.call("progress", self.a, key=key, step="cancel", expected="ordered")
        with self.assertRaises(Problem):
            self.call("shipment", self.a, **dict(args, mode="fbo", destination="Склад"))

    def internal(self, market=O, destination="Склад"):
        return self.call(
            "shipment",
            self.a,
            market=market,
            shop=self.a,
            mode="fbo",
            destination=destination,
            lines=[dict(position=self.p, qty=10)],
            now=BEFORE - 10,
        )

    def fbo_discovery(self):
        self.fbo()
        # Replace the legacy fixture with a fresh internal request.
        with transaction() as db:
            db.execute("DELETE FROM records WHERE kind='job'")
        self.key = self.internal()
        self.routes["/v3/supply-order/list"] = dict(order_ids=["123"], last_id="")
        order = self.routes["/v3/supply-order/get"]["orders"][0]
        order["supplies"][0]["storage_warehouse"] = {"name": "СКЛАД"}
        return order

    def test_auto_fbo_partial_exact_match(self):
        self.fbo_discovery()
        self.assertEqual(self.sync(), {"partial": 1})
        self.assertEqual(self.sync(), {})
        first, child = self.view()["jobs"]
        self.assertEqual(first["externalRef"], "123")
        self.assertTrue(first["ref"].startswith("ФБО-"))
        self.assertNotIn("externalRef", self.view(self.a)["jobs"][0])
        self.assertEqual((first["lines"][0]["qty"], child["sent"]), (4, AFTER))
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.free(), 90)

    def test_fbo_wrong_warehouse_destination_and_ambiguous_request(self):
        order = self.fbo_discovery()
        with patch.dict(order["order_tags"], seller_warehouse_id=778):
            self.assertEqual(self.sync(), {})
        with patch.dict(order["supplies"][0]["storage_warehouse"], name="Другой склад"):
            self.assertEqual(self.sync(), {})
        self.internal()
        self.assertEqual(self.sync(), {"review": 1})
        self.assertTrue(all(j.get("review") for j in self.view()["jobs"]))
        self.assertEqual(self.view()["shipped"], 0)

    def test_fbo_multiple_supply_candidates(self):
        order = self.fbo_discovery()
        self.routes["/v3/supply-order/list"]["order_ids"].append("124")
        self.routes["/v3/supply-order/get"]["orders"].append(dict(order, order_id=124))
        self.assertEqual(self.sync(), {"review": 2})
        self.assertEqual(self.view()["shipped"], 0)

    def test_wb_match_by_manifest_without_job_id(self):
        self.wb_manifest()
        with transaction() as db:
            db.execute("DELETE FROM records WHERE kind='job'")
        self.internal(WB)
        self.account.fbw["123"] = worker.Manifest(destination=3, packages=[44])
        with patch.dict(self.routes["/api/v1/supplies/123"], actualWarehouseID=999):
            self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 0)
        self.routes["/api/v1/supplies/123"]["acceptedQuantity"] = 7
        self.routes["/api/v1/supplies/123/goods?limit=1000&offset=0"][0][
            "acceptedQuantity"
        ] = 7
        self.assertEqual(self.sync(), {"partial": 1})
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["shipped"], 7)
        self.assertEqual(self.view()["jobs"][0]["lines"][0]["qty"], 3)

    def test_conflicting_list_and_detail_do_not_post(self):
        self.discovery()
        rows = self.routes["/v4/posting/fbs/list"]["postings"]
        rows[0] = dict(self.fbs["result"], status="cancelled")
        self.assertEqual(self.sync(), {"review": 1})
        rows.append(self.fbs["result"])
        self.assertEqual(self.sync(), {"review": 1})
        self.assertFalse(self.view()["jobs"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)

    def test_incomplete_cursor_does_not_post(self):
        self.discovery()
        self.routes["/v4/posting/fbs/list"].update(cursor="loop", has_next=True)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertFalse(self.view()["jobs"])
        self.routes["/v4/posting/fbs/list"].update(has_next=False)
        self.account.import_from = "2026-01-01T00:00:00+03:00"
        self.assertEqual(self.sync(), {})
        self.assertFalse(self.view()["jobs"])

    def test_shortage_repair_and_retry_from_saved_receipt(self):
        self.discovery()
        self.allocate(self.p, 96, bucket="held", market=WB)
        for _ in range(2):
            self.assertEqual(self.sync(), {"review": 1})
            self.assertEqual(self.view()["shipped"], 6)
            self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
            self.assertEqual(self.view()["positions"][-1]["physical"], 100)
            self.assertEqual(self.view()["positions"][-1]["free"], 4)
            self.assertEqual(self.view()["jobs"], [])
        seller = self.view(self.a)
        self.assertNotIn("fbsReviews", seller)
        self.assertEqual(seller["unpostedFbs"][0]["sent"], BEFORE)
        self.assertEqual(self.view(self.member())["unpostedFbs"], [])
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["stock"])
        with self.assertRaises(Problem):
            self.call(
                "shipment",
                shop=self.a,
                market=O,
                mode="fbs",
                ref="100-20-1",
                lines=[dict(position=self.p, qty=1)],
            )
        self.call("tariff", service="unit", price=9900, now=AFTER)
        self.release()
        self.routes["/v4/posting/fbs/list"]["postings"] = []
        with patch.object(worker.time, "time", return_value=AFTER + 40 * 86400):
            self.assertEqual(self.sync(), {"accepted": 1})
            self.assertEqual(self.sync(), {})
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.view()["unpostedFbs"], [])
        self.assertEqual(self.view()["fbsReviews"], [])
        self.assertEqual(self.view()["jobs"][0]["sent"], BEFORE)
        with transaction(False) as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM records WHERE kind='receipt'"
                ).fetchone()[0],
                1,
            )

    def test_no_local_lot_and_unknown_product(self):
        self.discovery()
        self.fbs["result"]["products"] = [dict(sku=2, quantity=7)]
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 7)
        self.assertEqual(self.statement(), [("2025-12", 7, 0)])
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["product"])
        self.account.products["2"] = worker.Product(
            model="Нет партии", sku="missing", size="42"
        )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.statement(), [("2025-12", 7, 21000)])
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["stock"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)
        self.assertEqual(self.view()["jobs"], [])

    def test_unpriced_receipt_retried_without_second_movement(self):
        self.discovery()
        self.call("tariff", service="unit", price=None, now=BEFORE - 1)
        self.call("tariff", service="unit", price=7000, now=AFTER)
        for _ in range(2):
            self.assertEqual(self.sync(), {"review": 1})
            self.assertEqual(self.statement(), [("2025-12", 6, 0)])
            self.assertEqual(self.view()["shipped"], 6)
            self.assertEqual(self.view()["jobs"][0]["invoice"], None)
            self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["tariff"])
            self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.call("tariff", service="unit", price=5000, now=BEFORE)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.statement(), [("2025-12", 6, 30000)])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.view()["fbsReviews"], [])

    def test_shortage_with_tariff_and_late_cancel_concurrent_repair(self):
        from server.acceptance import retry_fbs

        self.discovery()
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.call("tariff", service="unit", price=None, now=BEFORE - 1)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["stock", "tariff"])
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertTrue(self.view()["fbsReviews"][0]["cancelled"])
        with transaction(False) as db:
            key = db.execute("SELECT id FROM records WHERE kind='receipt'").fetchone()[
                0
            ]
        self.release()
        self.call("tariff", service="unit", price=4000, now=BEFORE)
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: retry_fbs(self.account, key), range(2)))
        self.assertCountEqual(outcomes, ["duplicate", "accepted"])
        self.assertEqual(self.sync(), {})
        self.assertEqual(self.statement(), [("2025-12", 6, 24000)])
        self.assertTrue(self.view()["jobs"][0]["cancelSeen"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.view()["shipped"], 6)

    def test_reserved_order_mismatch_counts_api_and_keeps_reserve(self):
        self.prepare()
        self.fbs["result"]["products"][0]["quantity"] = 9
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.statement(), [("2025-12", 9, 27000)])
        self.assertEqual(self.view()["shipped"], 9)
        self.assertEqual(self.view()["positions"][0]["ordered"], 10)
        self.assertFalse(self.view()["picking"])
        self.assertFalse(self.view(self.a)["jobs"])
        with self.assertRaises(Problem):
            self.call("progress", key=self.key, expected="ordered", step="cancel")
        self.fbs["result"]["products"][0]["quantity"] = 10
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 9)
        self.assertEqual(self.view()["positions"][0]["physical"], 100)

    def test_multiple_skus_shortage_does_not_consume_first_listing(self):
        self.discovery()
        self.allocate(self.p, 8)
        self.account.products["2"] = worker.Product(
            sku="other", model="Нет партии", size="42"
        )
        self.fbs["result"]["products"].append(dict(sku=2, quantity=3))
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["positions"][-1]["listed"], 8)
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)
        self.assertEqual(self.statement(), [("2025-12", 9, 27000)])
        with transaction() as db:
            db.execute("UPDATE users SET enabled=0 WHERE id=?", (self.a,))
        with self.assertRaises(Problem):
            self.sync()
        self.assertEqual(self.view()["shipped"], 9)

    def test_shortage_beyond_physical_and_preexisting_imbalance(self):
        self.discovery()
        # Even a corrupted local count that looks sufficient cannot authorize a movement.
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_set(data,'$.physical',4) WHERE id=?",
                (self.p,),
            )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.view()["positions"][-1]["physical"], 4)
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_set(data,'$.physical',8) WHERE id=?",
                (self.p,),
            )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["positions"][-1]["physical"], 8)
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_set(data,'$.physical',100) WHERE id=?",
                (self.p,),
            )
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_pre_upgrade_receipt_is_not_imported_again(self):
        self.prepare()
        self.assertEqual(self.sync(), {"accepted": 1})
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.issues','$.shop','$.items') WHERE kind='receipt'"
            )
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"late_cancel": 1})
        self.assertEqual(self.view()["positions"][0]["physical"], 90)
        self.assertEqual(self.statement(), [("2025-12", 10, 30000)])
