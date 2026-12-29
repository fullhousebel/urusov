"""Audit A5. One disposable SQLite, two read contracts, no marketplace traffic."""

from server import documents
from server.core import Work, dump, transaction
from server.views import snapshot
from tests import test_live, test_market_sync
from tests.legal_fixture import accept, bundle
from tests.test_market_sync import AFTER, BEFORE, WB, MarketCase, O


class Shipments(MarketCase):
    fbo = test_market_sync.Acceptance.fbo

    def compare(self, who):
        # The pre-upgrade browser resolves IDs against jobs and unpostedFbs.
        # Compare both contracts on one snapshot with writes forbidden.
        with transaction(False) as db:
            db.execute("PRAGMA query_only=ON")
            old = snapshot(Work(db, who), legacy=True)
            new = snapshot(Work(db, who))
            self.assertEqual(db.total_changes, 0)
        self.assertNotIn("unpostedFbs", new)
        self.assertNotIn("shipments", old)
        historical = [j for j in old["jobs"] if j["state"] == "sent"] + old[
            "unpostedFbs"
        ]
        self.assertEqual(len(historical), len(new["shipments"]))
        for state, rows in [(old, historical), (new, new["shipments"])]:
            by_id = {j["id"]: j for j in rows}
            self.assertEqual(len(rows), len(by_id))
            ids = []
            for bill in state["statements"]:
                ids.extend(bill["shipments"])
                lines = [by_id[key] for key in bill.pop("shipments")]
                self.assertEqual(
                    bill["billed"],
                    sum(j["invoice"]["total"] for j in lines if j["invoice"]),
                )
                self.assertEqual(
                    bill["unpriced"], sum(j["invoice"] is None for j in lines)
                )
                for mode in ("fbo", "fbs"):
                    self.assertEqual(
                        bill[mode],
                        sum(
                            l["qty"]
                            for j in lines
                            if j["mode"] == mode
                            for l in j["lines"]
                        ),
                    )
            self.assertCountEqual(ids, list(by_id))
        self.assertEqual(old["statements"], new["statements"])
        return new["shipments"]

    def test_a5_id_invoice_period_and_owner_movement(self):
        self.discovery()
        self.allocate(self.p, 96, bucket="held", market=WB)
        for stage, expected in enumerate(["review", "accepted", "duplicate"]):
            if stage == 1:
                self.release()
            self.assertEqual(self.sync(), {expected: 1})
            rows = self.compare(self.a)
            self.assertEqual(rows, self.compare(self.lead))
            (row,) = rows
            if stage == 0:
                first = row
            self.assertEqual(row, dict(first, posted=stage > 0))
            self.assertEqual(
                (row["qty"], row["priced"], row["sent"]), (6, True, BEFORE)
            )
            self.assertEqual(row["invoice"]["total"], 18000)
            state = self.view(self.a)
            dec, jan = [b for b in state["statements"] if b["market"] == O]
            self.assertEqual(
                (dec["month"], dec["shipments"], dec["closing"]),
                ("2025-12", [first["id"]], 18000),
            )
            self.assertEqual(
                (jan["month"], jan["shipments"], jan["opening"]), ("2026-01", [], 18000)
            )
            owner = next(r for r in state["owners"] if r["position"] == self.p)
            self.assertEqual(
                (owner["remaining"], owner["fbs"]), (94, 6) if stage else (100, 0)
            )
        job = state["jobs"][0]["id"]
        self.assertNotEqual(job, first["id"])
        self.call("progress", key=job, expected="sent", step="cancel")
        self.call("returned", key=job, index=0, qty=2, reference="two", usable=True)
        self.assertEqual(
            self.compare(self.a), [dict(first, posted=True, cancelled=True, returned=2)]
        )
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])
        self.assertEqual(self.view(self.a)["owners"][-1]["net"], 4)

    def test_partial_fbo_reports_child_once_without_parent_or_box_ids(self):
        self.fbo()
        self.assertEqual(self.sync(), {"partial": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        (row,) = self.compare(self.a)
        self.assertEqual(
            (row["mode"], row["sent"], row["qty"], row["boxes"]), ("fbo", AFTER, 6, 1)
        )
        self.assertEqual(row["invoice"]["total"], 38000)
        parent, child = self.view()["jobs"]
        self.assertNotIn(row["id"], (parent["id"], child["id"]))
        self.assertEqual(parent["lines"][0]["qty"], 4)
        self.call(
            "returned", key=child["id"], index=0, qty=1, reference="one", usable=True
        )
        self.assertEqual(self.compare(self.a), [dict(row, returned=1)])

    def test_before_handover_no_shipment_or_bill(self):
        self.discovery()
        self.fbs["result"].update(
            status="cancelled",
            fact_delivery_date=None,
            cancellation={"cancelled_after_ship": False},
        )
        self.assertEqual(self.sync(), {"cancelled": 1})
        self.assertEqual(self.compare(self.a), [])
        self.assertEqual(self.statement(), [])

    def test_late_cancel_without_mapping(self):
        self.discovery()
        self.account.products = {}
        self.assertEqual(self.sync(), {"review": 1})
        (row,) = self.compare(self.a)
        self.assertEqual((row["qty"], row["posted"], row["priced"]), (6, False, False))
        self.fbs["result"].update(
            status="cancelled", cancellation={"cancelled_after_ship": True}
        )
        self.assertEqual(self.sync(), {"review": 1})
        self.assertEqual(self.compare(self.a), [dict(row, cancelled=True)])

    def test_old_receipt_and_manual_history(self):
        self.prepare()
        self.assertEqual(self.sync(), {"accepted": 1})
        (row,) = self.compare(self.a)
        with transaction() as db:
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.issues','$.shop','$.items') WHERE kind='receipt'"
            )
        self.assertEqual(self.compare(self.a), [row])
        with transaction() as db:
            db.execute("DELETE FROM records WHERE kind='receipt'")
            db.execute(
                "UPDATE records SET data=json_remove(data,'$.source') WHERE kind='job'"
            )
        self.assertEqual(
            self.compare(self.a), [dict(row, id=self.key, source="manual")]
        )
        self.assertEqual(self.statement(), [("2025-12", 10, 30000)])

    def test_projection_is_scoped_and_excludes_private_data(self):
        self.discovery()
        self.sync()
        (row,) = self.compare(self.a)
        for field in (
            "job",
            "owner",
            "position",
            "lot",
            "seller",
            "warehouse",
            "reference",
            "issues",
            "history",
            "candidates",
            "rate",
            "decision",
            "externalRef",
        ):
            self.assertNotIn('"' + field + '":', dump(row))
        for role in ("seller", "owner"):
            self.assertEqual(self.compare(self.member(role=role)), [])
        for role in ("approve", "dispatch"):
            self.assertNotIn("shipments", self.view(self.member(role=role, markets=[])))
        with transaction() as db:
            db.execute(
                "UPDATE users SET shops=? WHERE id=?", (dump({WB: "other"}), self.a)
            )
        self.assertEqual(self.compare(self.a), [])
        self.assertEqual(self.compare(self.lead), [row])

    def test_old_and_current_browser_on_same_posted_document(self):
        self.discovery()
        self.sync()
        with transaction() as db:
            documents.publish(db, bundle())
        c = test_live.client()
        self.post(c, "login", login="chief", password=self.secret)
        accept(c)
        old = c.get("/api/state").json()
        new = c.get("/api/state", headers={"X-Urusov-Shipments": "1"}).json()

        def ids(state):
            return [key for bill in state["statements"] for key in bill["shipments"]]

        self.assertEqual(old["unpostedFbs"], [])
        self.assertEqual(ids(old), [old["jobs"][0]["id"]])
        self.assertEqual(ids(new), [new["shipments"][0]["id"]])
        self.assertNotEqual(ids(old), ids(new))
