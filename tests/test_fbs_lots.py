"""Replays of the lot and mapping audit using disposable SQLite and mock Ozon only."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import patch

from server import market_sync as worker
from server.__main__ import main
from server.acceptance import retry_fbs
from server.core import Problem, Work, init, transaction
from server.stock import verify_lots
from tests.sync_fixture import legacy_order, ozon_item, pending_fbs
from tests.test_live import ITEM
from tests.test_market_sync import BEFORE, WB, MarketCase, O


class Lots(MarketCase):
    def lot(self, sku="new", qty=100, owner=None, **fields):
        with (
            patch.object(worker.time, "time", return_value=BEFORE - 50),
            patch.object(self, "a", owner or self.a),
        ):
            return self.receive(qty, item=dict(ITEM, sku=sku, **fields))

    def physical(self, *positions):
        with transaction(False) as db:
            w = Work(db, self.lead)
            return tuple(w.get("position", key)["physical"] for key in positions)

    def set_physical(self, key, n):
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_set(data,'$.physical',?) WHERE id=?",
                (n, key),
            )

    def receipt(self):
        with transaction(False) as db:
            rows = db.execute(
                "SELECT data FROM records WHERE kind='receipt'"
            ).fetchall()
            self.assertEqual(len(rows), 1)
            return json.loads(rows[0][0])

    def full_check(self):
        with (
            redirect_stdout(io.StringIO()),
            patch("sys.argv", ["server", "check-stock"]),
        ):
            main()

    def hold(self):
        self.discovery()
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.assertEqual(self.sync(), {"review": 1})
        return self.receipt()

    def correct(self, effective="2025-12-31T23:59:59+03:00"):
        original = worker.Product(**dict(ITEM, sku="new"))
        target = worker.Product(**dict(ITEM, sku="right"))
        self.account.products["1"] = target
        self.account.fbs_corrections["1"] = worker.FbsCorrection(
            previous=original,
            corrected=target,
            revision=2,
            decision=17,
            effective_from=effective,
        )

    def test_a3_legacy_receipt_mapping_and_concurrent_retry_outside_window(self):
        old = self.hold()
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.mappingVersions') WHERE kind='receipt'"
            )
        init()
        target = self.lot("right")
        self.correct()
        self.release()
        self.routes["/v4/posting/fbs/list"]["postings"] = []
        with (
            patch.object(worker.time, "time", return_value=BEFORE + 40 * 86400),
            ThreadPoolExecutor(2) as pool,
        ):
            result = list(
                pool.map(lambda _: retry_fbs(self.account, old["id"]), range(2))
            )
        self.assertCountEqual(result, ["duplicate", "accepted"])
        self.assertEqual(self.sync(), {})
        r = self.receipt()
        self.assertEqual(r["mappingVersions"], {"1": 2})
        self.assertEqual(len(r["mappingHistory"]), 1)
        self.assertEqual(r["mappingHistory"][0]["decision"], 17)
        self.assertEqual(r["accepted"], old["accepted"])
        self.assertEqual(r["quantities"], old["quantities"])
        self.assertEqual(self.physical(self.p, target), (100, 94))
        job = self.view()["jobs"][0]
        self.assertEqual(job["lines"][0]["position"], target)
        self.assertEqual(job["invoice"], old["invoice"])
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertNotIn("mappingHistory", json.dumps(self.view(self.a)))
        self.full_check()

    def test_unapproved_or_future_mapping_and_stale_worker_are_blocked(self):
        old = self.hold()
        stale = self.account.model_copy(deep=True)
        target = self.lot("right")
        self.release()
        self.correct("2026-01-01T00:00:00+03:00")
        self.assertEqual(self.sync(), {"review": 1})
        self.account.fbs_corrections.clear()
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(retry_fbs(stale, old["id"]), "review")
        self.assertEqual(self.receipt()["issues"], ["mapping"])
        self.assertEqual(self.physical(self.p, target), (100, 100))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.correct()
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(retry_fbs(stale, old["id"]), "duplicate")
        self.assertEqual(self.physical(self.p, target), (100, 94))

    def test_missing_binding_never_uses_saved_items_or_unrelated_product(self):
        old = self.hold()
        self.release()
        self.account.products["2"] = self.account.products.pop("1")
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["product"])
        self.assertEqual(self.physical(self.p), (100,))
        self.assertEqual(self.receipt()["invoice"], old["invoice"])

    def test_historical_posted_job_and_unpriced_post_are_immutable(self):
        self.discovery()
        target = self.lot("right")
        self.call("tariff", service="unit", price=None, now=BEFORE - 1)
        self.assertEqual(self.sync(), {"review": 1})
        before = self.view()["jobs"][0]
        self.correct()
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.view()["jobs"], [before])
        self.assertEqual(self.physical(self.p, target), (94, 100))
        self.assertEqual(self.receipt()["items"][0]["sku"], "new")

    def test_a2_independent_lots_and_web_actions_but_full_check_detects_damage(self):
        self.discovery()
        other = self.lot(owner=self.member())
        different = self.lot(size="42/43")
        for key in (other, different):
            self.set_physical(key, 99)
        with self.assertRaises(Problem):
            self.full_check()
        self.allocate(self.p, 6)
        with self.assertRaises(Problem):
            self.allocate(different, 1)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.physical(self.p, other, different), (94, 99, 99))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        with self.assertRaises(Problem):
            self.full_check()
        for key in (other, different):
            self.set_physical(key, 100)
        self.full_check()

    def test_a19_multiple_lots_no_preference_for_listing_then_one_available(self):
        self.discovery()
        other = self.lot()
        self.allocate(self.p, 6)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.sync(), {"review": 1})
        review = self.view()["fbsReviews"][0]
        self.assertEqual(review["issues"], ["ambiguous"])
        self.assertCountEqual(review["candidates"], [self.p, other])
        self.assertNotIn("fbsReviews", self.view(self.a))
        self.assertNotIn("candidates", json.dumps(self.view(self.a)))
        self.assertEqual(self.physical(self.p, other), (100, 100))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.allocate(other, 100, market=WB)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.physical(self.p, other), (94, 100))
        self.assertEqual(self.view()["positions"][-1]["listed"], 100)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertFalse(self.view()["fbsReviews"])

    def test_no_invented_split_even_if_total_is_six(self):
        self.discovery()
        other = self.lot(qty=2)
        self.allocate(self.p, 96, bucket="held", market=WB)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["ambiguous"])
        self.assertEqual(self.physical(self.p, other), (100, 2))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_explicit_reservation_beats_free_lot_and_does_not_fall_back(self):
        self.discovery()
        other = self.lot()
        self.allocate(other, 6)
        legacy_order(self.lead, self.a, other, 6, ref="100-20-1", now=BEFORE - 10)
        self.set_physical(other, 98)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["lot_balance"])
        self.assertEqual(self.physical(self.p, other), (100, 98))
        self.set_physical(other, 100)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.physical(self.p, other), (100, 94))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_two_lots_with_explicit_split_and_concurrent_return(self):
        self.discovery()
        other = self.lot()
        self.allocate(self.p, 2)
        key = legacy_order(
            self.lead, self.a, self.p, 2, ref="100-20-1", now=BEFORE - 10
        )
        with transaction() as db:
            w = Work(db, self.lead)
            lines = w.get("job", key)["lines"]
            lines.append(dict(lines[0], position=other, lot=other, qty=4))
            verify_lots(w)
            w.save("shipment", key, None, None)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.physical(self.p, other), (98, 96))
        job = self.view()["jobs"][0]
        self.assertEqual(len(job["billingItems"]), len(job["invoice"]["services"]))
        rid = self.receipt()["id"]

        def run(action):
            if action == 0:
                return retry_fbs(self.account, rid)
            try:
                self.call(
                    "returned", key=key, index=1, qty=2, reference="one", usable=True
                )
                return "returned"
            except Problem as e:
                self.assertEqual(e.status, 409)
                return "conflict"

        with ThreadPoolExecutor(3) as pool:
            self.assertCountEqual(
                list(pool.map(run, range(3))), ["duplicate", "returned", "conflict"]
            )
        (row,) = self.view(self.a)["shipments"]
        self.assertEqual((row["id"], row["qty"], row["returned"]), (rid, 6, 2))
        self.assertEqual(len(row["lines"]), len(row["invoice"]["services"]))
        self.assertEqual(self.physical(self.p, other), (98, 98))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.full_check()

    def test_corrected_line_survives_old_worker_while_reserve_is_busy(self):
        old = self.hold()
        stale = self.account.model_copy(deep=True)
        other = self.lot("right")
        self.allocate(other, 100, market=WB)
        self.correct()
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["stock"])
        self.release()
        self.assertEqual(retry_fbs(stale, old["id"]), "review")
        self.assertEqual(self.physical(self.p, other), (100, 100))
        self.call(
            "allocate",
            self.a,
            position=other,
            market=WB,
            bucket="listed",
            previous=100,
            qty=0,
            verified=True,
        )
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(len(self.receipt()["mappingHistory"]), 1)
        self.assertEqual(self.physical(self.p, other), (100, 94))
        self.full_check()

    def test_wrong_warehouse_shop_and_disabled_seller_cannot_retry(self):
        old = self.hold()
        self.release()
        other = self.member()
        for change in (dict(warehouse=888), dict(user=other), dict(seller="333")):
            with self.assertRaises(Problem):
                retry_fbs(self.account.model_copy(update=change), old["id"])
        with transaction() as db:
            db.execute("UPDATE users SET enabled=0 WHERE id=?", (self.a,))
        with self.assertRaises(Problem):
            retry_fbs(self.account, old["id"])
        self.assertEqual(self.physical(self.p), (100,))
        self.assertEqual(self.receipt(), old)

    def test_transfer_balance_cannot_be_hidden_by_compensating_owner_count(self):
        self.discovery()
        owner = self.member(role="owner")
        source = self.lot(owner=owner)
        self.allocate(self.p, 100, market=WB)
        with patch.object(worker.time, "time", return_value=BEFORE - 15):
            key = self.call(
                "offer", owner, position=source, recipient=self.a, market=O, qty=10
            )
            self.call("decide", self.a, key=key, decision="accept")
        with transaction(False) as db:
            child = Work(db, self.lead).get("transfer", key)["position"]
        self.set_physical(source, 91)
        self.set_physical(child, 9)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["lot_balance"])
        self.assertEqual(self.physical(self.p, source, child), (100, 91, 9))
        self.set_physical(source, 90)
        self.set_physical(child, 10)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.physical(self.p, source, child), (100, 90, 4))
        self.assertEqual(self.view()["jobs"][0]["lines"][0]["owner"], owner)
        self.call(
            "give_back",
            self.a,
            owner=owner,
            amounts={child: 3},
            all_free=False,
            verified=True,
        )
        self.call(
            "returned",
            key=self.receipt()["posted"],
            index=0,
            qty=2,
            reference="two",
            usable=True,
        )
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.physical(self.p, source, child), (100, 95, 1))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.full_check()

    def test_foreign_reservation_is_never_used_for_seller(self):
        self.discovery()
        other = self.member()
        foreign = self.lot(owner=other)
        self.allocate(self.p, 6)
        key = legacy_order(
            self.lead, self.a, self.p, 6, ref="100-20-1", now=BEFORE - 10
        )
        with transaction() as db:
            db.execute(
                """UPDATE records SET data=json_set(data,'$.lines[0].position',?,
                    '$.lines[0].lot',?,'$.lines[0].owner',?) WHERE id=?""",
                (foreign, foreign, other, key),
            )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.physical(self.p, foreign), (100, 100))
        self.assertEqual(self.receipt()["issues"], ["reserve"])
        self.assertFalse(pending_fbs(self.view(other)))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_overreserved_unrelated_position_does_not_hide_report(self):
        self.discovery()
        unrelated = self.lot()
        self.allocate(unrelated, 100, market=WB)
        self.set_physical(unrelated, 98)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.physical(self.p, unrelated), (94, 98))
        row = self.view()["positions"][-1]
        self.assertEqual((row["overreserved"], row["free"]), (2, 0))
        with self.assertRaises(Problem):
            self.full_check()

    def test_unique_whole_lot_and_wrong_article_size_and_owner(self):
        self.discovery()
        small = self.lot(qty=2)
        wrong_size = self.lot(size="42")
        wrong_model = self.lot(model="Other")
        wrong_holder = self.lot(owner=self.member())
        newer = self.receive(item=dict(ITEM, sku="new"))
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(
            self.physical(self.p, small, wrong_size, wrong_model, wrong_holder, newer),
            (94, 2, 100, 100, 100, 100),
        )
        self.full_check()

    def test_lot_received_after_reservation_cannot_justify_a_debit(self):
        self.discovery()
        newer = self.receive(item=dict(ITEM, sku="new"))
        self.allocate(newer, 6)
        legacy_order(self.lead, self.a, newer, 6, ref="100-20-1", now=BEFORE - 5)
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.receipt()["issues"], ["reserve"])
        self.assertEqual(self.physical(self.p, newer), (100, 100))
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_return_and_retry_of_pending_fact_are_serialized(self):
        from server.acceptance import Fact, import_fbs

        self.discovery()
        earlier = Fact("older", BEFORE - 5, (("1", 96),))
        self.assertEqual(import_fbs(self.account, earlier), "accepted")
        prior = self.receipt()["posted"]
        # The scheduled pass now also rereads the older, already accepted posting.
        original = worker.Reader.ozon

        def detail(api, path, **body):
            if (
                path == "/v3/posting/fbs/get"
                and body["posting_number"] == earlier.reference
            ):
                return ozon_item(earlier.reference, 96, earlier.accepted)
            return original(api, path, **body)

        with patch.object(worker.Reader, "ozon", detail):
            self.assertEqual(self.sync(), {"review": 1})
        pending = pending_fbs(self.view())[0]["id"]
        self.assertEqual(self.physical(self.p), (4,))

        def run(action):
            if action == "return":
                return self.call(
                    "returned",
                    key=prior,
                    index=0,
                    qty=2,
                    reference="one-return",
                    usable=True,
                )
            return retry_fbs(self.account, pending)

        with ThreadPoolExecutor(3) as pool:
            outcomes = list(pool.map(run, ["retry", "return", "retry"]))
        self.assertLessEqual(outcomes.count("accepted"), 1)
        self.assertIn(retry_fbs(self.account, pending), ("accepted", "duplicate"))
        self.assertEqual(retry_fbs(self.account, pending), "duplicate")
        self.assertEqual(self.physical(self.p), (0,))
        self.assertEqual(self.statement(), [("2025-12", 102, 306000)])
        self.assertEqual(len(self.view()["returns"]), 1)
        self.full_check()
