"""One historical FBS receipt, disposable SQLite and simulated marketplace events."""

import json
from concurrent.futures import ThreadPoolExecutor

from server.acceptance import Fact, import_fbs, retry_fbs
from server.core import Problem, Work, init, transaction, uid
from server.stock import verify_lots
from server.web import command
from tests.sync_fixture import pending_fbs
from tests.test_market_sync import AFTER, BEFORE, WB, MarketCase, O, worker


class HistoricalPrice(MarketCase):
    def setUp(self):
        super().setUp()
        self.discovery()
        self.call("tariff", service="unit", price=None, now=BEFORE - 1)

    def review(self):
        return self.view()["fbsReviews"][0]["pricing"]

    def args(self, *choices):
        p = self.review()
        return dict(
            key=p["key"],
            revision=p["revision"],
            choices=list(choices),
            reason="Согласование №17",
        )

    def preview(self, args):
        with transaction() as db:
            return command(Work(db, self.lead), "preview_fbs_price", args, uid())

    def ready(self, *choices):
        args = self.args(*choices)
        return dict(**args, approval=self.preview(args)["approval"])

    def denied(self, status, op, args, who=None):
        with self.assertRaises(Problem) as e:
            self.call(op, who, **args)
        self.assertEqual(e.exception.status, status)

    def test_december_gap_after_new_tariff_and_late_cancel(self):
        self.assertEqual(self.sync(), {"review": 1})
        self.call("tariff", service="unit", price=5000, now=AFTER)
        self.assertEqual(self.sync(), {"review": 1})
        init()
        self.assertEqual(self.statement(), [("2025-12", 6, 0)])

        def periods():
            return sorted(
                (
                    r["month"],
                    r["unpriced"],
                    r["openingPending"],
                    r["closingPending"],
                    r["closing"],
                )
                for r in self.view(self.a)["statements"]
                if r["market"] == O
            )

        self.assertEqual(periods(), [("2025-12", 1, 0, 1, 0), ("2026-01", 0, 1, 1, 0)])
        before = self.view()
        self.assertEqual(before["positions"][-1]["physical"], 94)
        self.assertEqual(self.review()["lines"][0]["status"], "missing")
        with transaction(False) as db:
            count = db.execute("select count(*) from journal").fetchone()[0]
        args = self.args(3000)
        preview = self.preview(args)
        self.assertEqual(preview["after"]["total"], 18000)
        self.assertEqual(preview["after"]["due"], "2026-01-01")
        self.assertEqual(preview["before"]["effective"], BEFORE)
        self.assertEqual(self.view(), before)
        args.update(approval=preview["approval"])
        nonce = uid()
        decision = self.call("apply_fbs_price", nonce=nonce, **args)
        self.assertIsNone(self.call("apply_fbs_price", nonce=nonce, **args))
        self.denied(409, "apply_fbs_price", args)
        with transaction(False) as db:
            self.assertEqual(
                db.execute("select count(*) from journal").fetchone()[0], count + 1
            )
            row = db.execute(
                "select uid,target,details from journal where action='apply_fbs_price'"
            ).fetchone()
            self.assertEqual(tuple(row[:2]), (self.lead, decision))
            self.assertEqual(json.loads(row[2])["revision"], args["revision"])
        self.assertEqual(
            periods(), [("2025-12", 0, 0, 0, 18000), ("2026-01", 0, 0, 0, 18000)]
        )
        self.assertEqual(self.view()["rates"], before["rates"])
        self.assertEqual(self.view()["positions"], before["positions"])
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.sync()
        self.sync()
        init()
        result = self.view()
        self.assertTrue(result["jobs"][0]["cancelSeen"])
        self.assertEqual(result["positions"][-1]["physical"], 94)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        (record,) = result["priceDecisions"]
        self.assertEqual(record["id"], decision)
        self.assertEqual(record["author"], self.lead)
        self.assertEqual(record["reason"], args["reason"])
        self.assertEqual(record["before"], preview["before"])
        self.assertEqual(record["after"], preview["after"])
        self.assertNotIn("approval", record)

    def test_only_lead_no_free_date_or_arbitrary_edit(self):
        self.sync()
        args = self.args(3000)
        ready = self.ready(3000)
        for who in [
            self.a,
            self.member(),
            self.member("owner"),
            self.member("dispatch", []),
            self.member("approve", []),
        ]:
            self.denied(403, "preview_fbs_price", args, who)
            self.denied(403, "apply_fbs_price", ready, who)
        for kwargs in [
            dict(effective=AFTER),
            dict(shop=self.a),
            dict(reason="  "),
            dict(choices=[]),
            dict(choices=[True]),
            dict(choices=[-1]),
            dict(choices=[3000.5]),
            dict(choices=[10, 20]),
        ]:
            self.denied(422, "preview_fbs_price", {**args, **kwargs})
        for kwargs in [
            dict(approval="0" * 64),
            dict(reason="Иное"),
            dict(choices=[1]),
            dict(revision="другая"),
        ]:
            self.denied(409, "apply_fbs_price", {**ready, **kwargs})
        self.call("apply_fbs_price", **ready)
        seller = self.view(self.a)
        self.assertNotIn("priceDecisions", seller)
        self.assertNotIn("fbsReviews", seller)
        self.assertNotIn(args["reason"], str(seller))
        self.assertEqual(seller["jobs"][0]["invoice"]["total"], 18000)

    def test_competing_decisions_and_original_discount(self):
        discount = self.call(
            "discount", shop=self.a, market=O, unit=25, box=0, now=BEFORE - 1
        )
        self.call("discount", shop=self.a, market=O, unit=0, box=0, now=AFTER)
        self.call("discount", shop=self.a, market=WB, unit=50, box=0, now=BEFORE)
        self.sync()
        self.assertEqual(self.review()["discountId"], discount)

        def apply(args):
            try:
                self.call("apply_fbs_price", **args)
                return 200
            except Problem as e:
                return e.status

        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(apply, [self.ready(3000), self.ready(4000)]))
        self.assertCountEqual(outcomes, [200, 409])
        self.assertIn(self.statement()[0][2], (13500, 18000))
        self.assertEqual(len(self.view()["priceDecisions"]), 1)
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)

    def test_stock_retry_moves_one_invoice(self):
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.sync()
        args = self.ready(3000)
        self.call("apply_fbs_price", **args)
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["stock"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 100)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.release()
        self.assertEqual(retry_fbs(self.account, args["key"]), "accepted")
        self.assertEqual(retry_fbs(self.account, args["key"]), "duplicate")
        self.assertFalse(pending_fbs(self.view()))
        (row,) = self.view(self.a)["shipments"]
        self.assertEqual(
            (row["id"], row["posted"], row["priced"]), (args["key"], True, True)
        )
        self.assertNotIn("decision", row["invoice"])
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.denied(409, "apply_fbs_price", args)

    def test_preview_stale_after_stock_retry(self):
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.sync()
        args = self.ready(3000)
        self.release()
        retry_fbs(self.account, args["key"])
        self.denied(409, "apply_fbs_price", args)
        self.assertEqual(self.statement(), [("2025-12", 6, 0)])
        self.call("apply_fbs_price", **self.ready(3000))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_scope_conflict_select_only_applicable_historical_rate(self):
        a = self.call(
            "tariff", service="unit", price=3000, shop=self.a, market=O, now=BEFORE
        )
        b = self.call(
            "tariff",
            service="unit",
            price=4000,
            model="Проверка",
            size="41/42",
            now=BEFORE,
        )
        other = self.call(
            "tariff", service="unit", price=5000, shop=self.member(), now=BEFORE
        )
        self.call("tariff", service="unit", price=9000, market=WB, now=BEFORE)
        self.call("tariff", service="unit", price=8000, model="Проверка", now=BEFORE)
        self.sync()
        (line,) = self.review()["lines"]
        self.assertEqual(line["status"], "conflict")
        self.assertCountEqual([r["id"] for r in line["options"]], [a, b])
        for bad in (other, None, 1000):
            self.denied(409, "preview_fbs_price", self.args(bad))
        self.call("apply_fbs_price", **self.ready(b))
        self.assertEqual(self.statement(), [("2025-12", 6, 24000)])
        self.assertEqual(self.view()["jobs"][0]["invoice"]["services"][0]["rate"], b)

    def test_fraction_stays_open(self):
        self.call("discount", shop=self.a, market=O, unit=1, box=0, now=BEFORE)
        self.sync()
        self.denied(409, "preview_fbs_price", self.args(1))
        self.call("tariff", service="unit", price=1, now=BEFORE)
        self.sync()
        self.assertEqual(self.review()["lines"][0]["status"], "fraction")
        self.denied(409, "preview_fbs_price", self.args(3000))
        self.assertEqual(self.statement(), [("2025-12", 6, 0)])
        self.assertFalse(self.view()["priceDecisions"])

    def test_two_items_fixed_line_and_unrelated_receipt_unchanged(self):
        self.account.products["2"] = worker.Product(
            sku="other", model="Другая", size="39"
        )
        self.call(
            "tariff", service="unit", price=1000, model="Другая", size="39", now=BEFORE
        )
        import_fbs(self.account, Fact("other-1", BEFORE, (("1", 6), ("2", 2))))
        self.assertEqual(
            [x["status"] for x in self.review()["lines"]], ["missing", "fixed"]
        )
        self.denied(422, "preview_fbs_price", self.args(3000, 1))
        args = self.ready(3000, None)
        import_fbs(self.account, Fact("other-2", BEFORE, (("1", 1),)))
        self.call("apply_fbs_price", **args)
        self.assertEqual(self.statement(), [("2025-12", 9, 20000)])
        self.assertEqual(self.view()["jobs"][0]["invoice"], None)
        self.assertEqual(self.view()["positions"][-1]["physical"], 99)

    def test_existing_lot_discrepancy_cannot_block_financial_only_update(self):
        self.sync()
        args = self.ready(3000)
        # Simulate an independently discovered old imbalance after handover.
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_set(data,'$.physical',93) WHERE id=?",
                (self.p,),
            )
        self.call("apply_fbs_price", **args)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertEqual(self.view()["positions"][-1]["physical"], 93)
        with transaction(False) as db:
            with self.assertRaises(Problem):
                verify_lots(Work(db, self.lead))

    def test_partial_payment_keeps_warning_until_charge(self):
        self.sync()
        payment = self.call("payment", self.a, market=O, amount=10000)
        self.call("confirm", key=payment, received=10000)

        def current():
            return next(
                r
                for r in self.view(self.a)["statements"]
                if r["market"] == O and r["month"] == "2026-01"
            )

        self.assertEqual(
            (current()["closing"], current()["closingPending"]), (-10000, 1)
        )
        self.call("apply_fbs_price", **self.ready(3000))
        self.assertEqual((current()["closing"], current()["closingPending"]), (8000, 0))
        self.assertEqual(current()["payments"], [payment])
