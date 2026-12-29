"""Private, temporary SQLite, deterministic time, no network or credentials."""

import json
from copy import deepcopy
from unittest.mock import patch

from server import market_sync as worker
from server.core import Work, init, transaction
from server.market_coverage import DAY, WINDOW, Coverage
from server.market_facts import stamp
from tests import test_market_sync as fixture
from tests.sync_fixture import pending_fbs
from tests.test_market_sync import AFTER, WB, MarketCase

NOW = AFTER + 600
LIST = "/v4/posting/fbs/list"
SUPPLIES = "/v3/supply-order/list"
ORDERS = "/v3/supply-order/get"
ACT = "/v1/supply-order/act/product/get"


class Sources(MarketCase):
    def progress(self, mode="fbs"):
        with transaction(False) as db:
            rows = Work(db, self.lead).of("market_coverage").values()
            (row,) = [
                r
                for r in rows
                if r["scope"]["mode"] == mode
                and r["scope"]["warehouse"] == self.account.warehouse
            ]
            return row

    def test_a7_changed_quantity_or_date_including_after_window(self):
        self.discovery()
        self.assertEqual(self.sync(), {"accepted": 1})
        original = self.view()["jobs"]
        self.fbs["result"]["products"][0]["quantity"] = 8
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["changed"])
        self.assertNotIn("fbsReviews", self.view(self.a))
        self.assertNotIn("market_coverage", str(self.view()))
        self.assertEqual(self.progress()["problems"], {"100-20-1": "changed"})
        self.fbs["result"]["products"][0]["quantity"] = 6
        self.fbs["result"]["fact_delivery_date"] = "2026-01-01T00:00:00+03:00"
        self.routes[LIST]["postings"] = []
        init()
        with patch.object(worker.time, "time", return_value=NOW + 40 * DAY):
            self.assertEqual(self.sync(), {"review": 1})
            self.assertEqual(self.progress()["through"], NOW)
            self.fbs["result"]["fact_delivery_date"] = "2025-12-31T20:59:59Z"
            self.assertEqual(self.sync(), {})
            self.assertFalse(self.progress()["gaps"])
            self.assertFalse(self.view()["fbsReviews"])
        self.assertEqual(self.view()["jobs"], original)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)

    def test_interrupted_list_and_repeated_cursor_no_prefix_commit(self):
        self.discovery()
        self.routes[LIST].update(has_next=True, cursor="same")
        self.assertEqual(self.sync(), {"review": 1})
        self.assertIsNone(self.progress()["through"])
        self.assertEqual(self.progress()["gaps"][0]["reason"], "incomplete_list")
        self.assertFalse(self.view()["jobs"])
        self.routes[LIST].update(has_next=False)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.progress()["through"], NOW)
        self.assertFalse(self.progress()["gaps"])

    def test_long_outage_and_backlog_contiguous_restart(self):
        self.discovery()
        self.account.import_from = "2025-12-31T20:59:58Z"
        self.routes[LIST]["postings"] = []
        self.sync()
        windows = []
        original = worker.Reader.ozon

        def read(api, path, **body):
            if path == LIST:
                a, b = (stamp(body["filter"][k]) for k in ("since", "to"))
                windows.append((a, b))
                self.assertLessEqual(b - a, WINDOW)
                return dict(
                    has_next=False,
                    postings=[self.fbs["result"]] if a <= NOW + 5 * DAY <= b else [],
                )
            return original(api, path, **body)

        self.fbs["result"]["fact_delivery_date"] = "2026-01-06T00:10:00+03:00"
        with (
            patch.object(worker.time, "time", return_value=NOW + 85 * DAY),
            patch.object(worker.Reader, "ozon", read),
        ):
            self.assertEqual(self.sync(), {"backlog": 1, "accepted": 1})
            self.assertLess(self.progress()["through"], windows[1][0])
            self.assertEqual(self.progress()["gaps"][0]["reason"], "backlog")
            init()
            self.assertEqual(self.sync(), {"backlog": 1})
            self.assertLess(windows[2][0], windows[0][1])
            self.assertEqual(self.sync(), {})
            self.assertEqual(self.progress()["through"], NOW + 85 * DAY)
            self.assertFalse(self.progress()["gaps"])
        self.assertEqual(self.statement(), [("2026-01", 6, 18000)])

    def test_first_import_older_than_window_and_overlap_once(self):
        self.discovery()
        self.account.import_from = "2025-11-20T00:00:00Z"
        original = worker.Reader.ozon
        calls = []

        def read(api, path, **body):
            calls.append(path)
            return original(api, path, **body)

        with patch.object(worker.Reader, "ozon", read):
            self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(calls.count(LIST), 2)
        self.assertEqual(calls.count("/v3/posting/fbs/get"), 1)
        self.assertEqual(self.progress()["through"], NOW)

    def test_http_failure_does_not_retry_or_publish_a_partial_page(self):
        self.discovery()
        for code, reason in [(429, "rate_limit"), (503, "server_error")]:
            with (
                patch.object(worker.http.client, "HTTPSConnection") as connector,
                patch.object(worker.time, "sleep"),
            ):
                conn = connector.return_value
                response = conn.getresponse.return_value
                response.status = 200
                response.read.side_effect = [
                    json.dumps(self.roles).encode(),
                    json.dumps(
                        dict(self.routes[LIST], has_next=True, cursor="more")
                    ).encode(),
                ]
                fail = type("Response", (), dict(status=code))()
                conn.getresponse.side_effect = [response, response, fail]
                with self.assertRaises(worker.Unavailable):
                    worker.sync(self.account)
                self.assertEqual(conn.request.call_count, 3)
            self.assertIsNone(self.progress()["through"])
            self.assertEqual(self.progress()["gaps"][0]["reason"], reason)
            self.assertNotIn(
                self.account.token.get_secret_value(), str(self.progress())
            )
            self.assertFalse(self.view()["jobs"])
        self.assertEqual(self.sync(), {"accepted": 1})

    def test_shop_warehouse_and_stale_commit(self):
        self.discovery()
        older = Coverage(self.account, "fbs", NOW - WINDOW, NOW)
        self.routes[LIST].update(has_next=True, cursor="repeat")
        self.sync()
        self.assertFalse(older.save())
        self.assertIsNone(self.progress()["through"])
        self.account.warehouse = 888
        fixture.enable_fixture(self.account)
        self.routes[LIST].update(has_next=False)
        self.sync()
        self.assertEqual(self.progress()["through"], NOW)
        self.account.warehouse = 777
        self.assertIsNone(self.progress()["through"])

    def test_wb_interrupted_next_and_missing_date(self):
        self.discovery(WB)
        path = f"/api/v3/orders?limit=1000&next=0&dateFrom={NOW - WINDOW}&dateTo={NOW}"
        self.routes = {
            path: dict(next=7, orders=[dict(id=12, warehouseId=777, scanPrice=10)])
        }
        self.routes[path.replace("next=0", "next=7")] = dict(next=7, orders=[])
        self.assertEqual(self.sync(), {"review": 1})
        self.assertIsNone(self.progress()["through"])
        self.routes[path]["next"] = 0
        self.routes["/api/v3/orders/status"] = dict(
            orders=[dict(id=12, wbStatus="sorted", supplierStatus="complete")]
        )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.progress()["problems"], {"12": "invalid"})
        self.assertIsNone(self.progress()["through"])
        self.assertFalse(self.statement())

    fbo = fixture.Acceptance.fbo
    internal = fixture.Acceptance.internal
    fbo_discovery = fixture.Acceptance.fbo_discovery

    def second(self, destination):
        second = deepcopy(self.fbo_discovery())
        second["order_id"] = 124
        second["supplies"][0].update(
            supply_id=91, storage_warehouse={"name": destination}
        )
        self.routes[SUPPLIES]["order_ids"].append("124")
        self.routes[ORDERS]["orders"].append(second)
        return second

    def test_a13_independent_destination_and_partial_release(self):
        self.second("Другой склад")
        self.assertEqual(self.sync(), {"review": 1, "partial": 1})
        self.assertEqual(self.progress("fbo")["problems"], {"124": "invalid_supply"})
        self.assertIsNone(self.progress("fbo")["through"])
        self.assertEqual(self.progress()["through"], NOW)
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.free(), 90)
        self.call(
            "progress", self.a, key=self.key, expected="pending", step="request_cancel"
        )
        self.call("progress", key=self.key, step="approve_cancel", expected="pending")
        self.assertEqual(self.free(), 94)
        self.assertEqual(self.view()["jobs"][1]["invoice"]["total"], 38000)

    def test_incomplete_same_or_unknown_destination_blocks_link(self):
        second = self.second(" склад ")
        for dest in (" склад ", "", None):
            second["supplies"][0]["storage_warehouse"]["name"] = dest
            self.assertIn("review", self.sync())
            self.assertEqual(self.view()["shipped"], 0)
            self.assertNotIn("externalRef", self.view()["jobs"][0])
            self.assertEqual(self.free(), 90)
        second["supplies"][0]["storage_warehouse"]["name"] = "Другой"
        self.assertEqual(self.sync(), {"review": 1, "partial": 1})

    def test_missing_page_does_not_match_even_if_first_page_complete(self):
        self.fbo_discovery()
        self.routes[SUPPLIES]["last_id"] = "loop"
        self.assertEqual(self.sync(), {"review": 1})
        self.assertIsNone(self.progress("fbo")["through"])
        self.assertEqual(self.view()["shipped"], 0)
        self.routes[SUPPLIES]["last_id"] = ""
        self.assertEqual(self.sync(), {"partial": 1})
        self.assertFalse(self.progress("fbo")["gaps"])

    def test_automatic_supply_correction_preserves_charge_and_reserve(self):
        self.fbo_discovery()
        self.assertEqual(self.sync(), {"partial": 1})
        self.routes[ACT]["supply_acts"][0]["items"][0]["fact_quantity"] = 8
        self.assertEqual(self.sync(), {"review": 1})
        self.assertTrue(self.view()["jobs"][1]["sourceReview"])
        self.assertNotIn("sourceReview", self.view(self.a)["jobs"][1])
        self.assertEqual(self.progress("fbo")["problems"], {"123": "changed"})
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.view()["jobs"][1]["invoice"]["total"], 38000)
        self.assertEqual(self.free(), 90)
        self.routes[ACT]["supply_acts"][0]["items"][0]["fact_quantity"] = 6
        self.assertEqual(self.sync(), {})
        self.assertFalse(self.progress("fbo")["problems"])

    def test_two_identical_requests_stay_open(self):
        self.fbo_discovery()
        self.internal()
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.progress("fbo")["problems"], {"123": "ambiguous"})
        self.assertEqual(self.view()["shipped"], 0)

    def test_posting_failure_rolls_back_only_one_independent_supply(self):
        from server import acceptance
        from server.core import Problem

        self.second("Юг")
        self.internal(destination="Юг")
        original = acceptance.post

        def fail_one(w, account, key, mode, ref, fact):
            result = original(w, account, key, mode, ref, fact)
            if fact.reference == "90":
                raise Problem("synthetic transaction failure", 409)
            return result

        def act(api, ref, order):
            s = order["supplies"][0]
            return acceptance.Fact(
                str(s["supply_id"]),
                AFTER,
                (("1", 6),),
                (ref,),
                destination=s["storage_warehouse"]["name"],
                declared=(("1", 10),),
            )

        with (
            patch.object(worker.facts, "ozon_fbo", act),
            patch.object(acceptance, "post", fail_one),
        ):
            self.assertEqual(self.sync(), {"review": 1, "partial": 1})
        original_job, accepted, child = self.view()["jobs"]
        self.assertNotIn("externalRef", original_job)
        self.assertEqual(original_job["lines"][0]["qty"], 10)
        self.assertEqual(accepted["externalRef"], "124")
        self.assertEqual(child["invoice"]["total"], 38000)
        self.assertEqual(self.progress("fbo")["problems"], {"123": "posting"})
        with transaction(False) as db:
            self.assertEqual(len(Work(db, self.lead).of("receipt")), 1)
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM journal WHERE action='market_sync'"
                ).fetchone()[0],
                1,
            )

    def test_conflict_blocks_pending_stock_retry_and_price_change(self):
        self.discovery()
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.call("tariff", service="unit", price=None, now=AFTER - 2)
        self.sync()
        ref = pending_fbs(self.view())[0]["id"]
        self.release()
        self.fbs["result"]["products"][0]["quantity"] = 8
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(worker.retry_fbs(self.account, ref), "review")
        self.assertIsNone(self.view()["fbsReviews"][0]["pricing"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)
        self.fbs["result"]["products"][0]["quantity"] = 6
        self.assertEqual(self.sync(), {"review": 1})
        self.assertIsNotNone(self.view()["fbsReviews"][0]["pricing"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)

    def test_bounded_recheck_resumes_after_restart(self):
        self.discovery()
        first = Coverage(self.account, "fbs", NOW - WINDOW, NOW)
        refs = {str(i) for i in range(60)}
        batch = first.rotate(refs)
        self.assertEqual(len(batch), 25)
        self.assertTrue(first.save())
        init()
        second = Coverage(self.account, "fbs", NOW - WINDOW, NOW)
        follow = second.rotate(refs)
        self.assertFalse(set(batch) & set(follow))
        second.reason = "rate_limit"
        self.assertTrue(second.save())
        retry = Coverage(self.account, "fbs", NOW - WINDOW, NOW)
        self.assertEqual(retry.rotate(refs), follow)
        self.assertTrue(retry.save())
        third = Coverage(self.account, "fbs", NOW - WINDOW, NOW)
        self.assertEqual(set(batch + follow + third.rotate(refs)), refs)
