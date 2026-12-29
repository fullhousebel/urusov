"""Read contracts, pagination and isolation on synthetic warehouse records."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import documents, stock, views
from server.core import Problem, Work, dump, transaction, uid
from tests import test_live
from tests.cabinet_scale import populate
from tests.legal_fixture import accept, bundle
from tests.test_market_sync import AFTER, BEFORE, WB, MarketCase, O


class Cabinet(MarketCase):
    def read(self, screen, user=None, market=O, now=AFTER + 600, **kw):
        with transaction(False) as db:
            db.execute("PRAGMA query_only=ON")
            return views.snapshot(
                Work(db, user or self.lead, now), screen=screen, market=market, **kw
            )

    def test_summary_matches_full_report_without_history_or_references(self):
        populate(self, 120)
        other = self.member()
        for user in [self.a, self.lead, other]:
            full = self.view(user)
            home = self.read("home", user)
            self.assertEqual(home["free"], sum(p["free"] for p in full["positions"]))
            self.assertLess(len(dump(home)), 6000)
            for key in [
                "owners",
                "messages",
                "positions",
                "jobs",
                "batches",
                "priceDecisions",
                "history",
            ]:
                self.assertNotIn(key, home)
            self.assertNotIn("synthetic-", dump(home))
            self.assertEqual(
                home["statements"],
                [
                    {
                        k: b[k]
                        for k in (
                            "month",
                            "shop",
                            "market",
                            "closing",
                            "closingPending",
                        )
                    }
                    for b in full["statements"]
                    if b["market"] == O and b["month"] == home["today"][:7]
                ],
            )
            self.assertEqual(self.read("report", user)["owners"], full["owners"])
            self.assertEqual(self.read("stock", user)["positions"], full["positions"])
            self.assertEqual(self.read("money", user)["shipments"], full["shipments"])
        self.assertEqual(self.read("home")["shipped"], 720)
        self.assertEqual(self.read("home", scope=other)["free"], 0)
        self.assertEqual(self.read("home", scope=other)["shipments"], [])
        self.assertEqual(self.read("home", market=WB)["shipments"], [])
        self.assertEqual(self.read("home", self.a)["shipments"][0]["qty"], 6)
        with patch.object(
            Work, "of", side_effect=AssertionError("unexpected record scan")
        ):
            self.assertNotIn("positions", self.read("hub"))

    def test_days_are_not_split_or_mixed_across_pages(self):
        populate(self, 120)
        page = self.read("fbs", self.a)
        self.assertEqual(len(page["history"]), views.PAGE_SIZE)
        token = page["nextPage"]
        tail = self.read("fbs", self.a, cursor=token)
        self.assertIsNone(tail["nextPage"])
        days = page["history"] + tail["history"]
        self.assertEqual(len(days), 90)
        self.assertEqual(days, sorted(set(days), reverse=True))
        self.assertEqual(sum(qty for _, qty in days), 720)
        self.assertEqual(days[:2], [("2026-01-01", 6), ("2025-12-31", 18)])
        self.assertEqual(page["shipments"], tail["shipments"])
        for user, opts in [
            (self.lead, {}),
            (self.a, dict(market=WB)),
            (self.a, dict(now=AFTER + 86400)),
        ]:
            with self.assertRaises(Problem) as ex:
                self.read("fbs", user, cursor=token, **opts)
            self.assertEqual(ex.exception.status, 409)
        with self.assertRaises(Problem):
            self.read("orders", self.a)
        with self.assertRaises(Problem):
            self.read("home", self.a, scope=self.lead)

    def test_live_reservations_returns_and_closed_transfers(self):
        other = self.member()
        self.allocate(self.p, 11)
        self.allocate(self.p, 9, market=WB, bucket="held")
        self.call(
            "shipment",
            self.a,
            shop=self.a,
            market=O,
            mode="fbo",
            destination="Пункт",
            lines=[dict(position=self.p, qty=3)],
        )
        key = self.call(
            "offer", self.a, position=self.p, recipient=other, market=O, qty=20
        )
        self.assertEqual(self.read("home", self.a)["awaiting"], 1)
        self.assertEqual(self.read("home", self.a)["free"], 57)
        self.call("decide", other, key=key, decision="accept")
        child = self.view(other)["positions"][0]["id"]
        self.call(
            "give_back",
            other,
            owner=self.a,
            amounts={child: 7},
            all_free=False,
            verified=True,
        )
        self.assertEqual(self.read("requests", other)["transfers"][0]["back"], 7)
        self.assertEqual(self.read("report", self.a)["owners"][-1]["back"], 7)
        self.assertEqual(self.read("home", other)["free"], 13)
        self.assertEqual(self.read("home", self.a)["free"], 64)
        self.assertEqual(self.read("home", self.a)["awaiting"], 0)
        with transaction(False) as db:
            w = Work(db, self.lead)
            for p in views.positions(w):
                expected = stock.balance(w, p, display=True)
                self.assertEqual({k: p[k] for k in expected}, expected)
        key = self.call(
            "offer", self.a, position=self.p, recipient=other, market=WB, qty=1, cost=99
        )
        self.call("decide", other, key=key, decision="decline")
        self.assertFalse(self.read("requests", other)["history"])
        row = self.read("requests", other, market=WB)["history"][0]
        self.assertNotIn("cost", row)
        self.assertEqual(row["id"], key)

    def test_http_history_filters_before_slicing_and_rechecks_after_write(self):
        with transaction() as db:
            documents.publish(db, bundle())
        client = test_live.client()
        headers = {
            "X-Urusov-View": "orders",
            "X-Urusov-Market": O,
            "X-Urusov-Shop": self.a,
        }

        def get(cursor=""):
            return client.get(
                "/api/state", headers={**headers, "X-Urusov-After": cursor}
            )

        self.assertEqual(get().status_code, 401)
        self.post(client, "login", login="chief", password=self.secret)
        self.assertIn("pending", get().json())
        accept(client)
        populate(self, 56)
        other = self.member()

        def add_job(shop):
            with transaction() as db:
                key = uid()
                job = dict(
                    id=key,
                    ref="private",
                    market=O,
                    mode="fbs",
                    state="cancelled",
                    shop=shop,
                )
                db.execute(
                    "INSERT INTO records VALUES (?,?,?)", (key, "job", dump(job))
                )

        add_job(other)
        response = get()
        self.assertIn("no-store", response.headers["cache-control"])
        first = response.json()
        cursor = first["nextPage"]
        self.assertEqual(len(first["history"]), views.PAGE_SIZE)
        self.assertEqual(get("bad").status_code, 422)
        self.assertEqual(get("1." + cursor.split(".")[1]).status_code, 409)
        tail = get(cursor).json()
        self.assertEqual(set(tail), {"history", "nextPage"})
        rows = first["history"] + tail["history"]
        self.assertEqual(len({j["id"] for j in rows}), 56)
        self.assertTrue(all(j["shop"] == self.a for j in rows))
        add_job(self.a)
        self.assertEqual(get(cursor).status_code, 409)
        self.post(client, "logout")
        self.assertEqual(get(cursor).status_code, 401)

    def test_concurrent_update_does_not_mix_read_snapshots(self):
        self.discovery()
        self.sync()
        other = self.member()
        with transaction(False) as db, ThreadPoolExecutor(4) as pool:
            w = Work(db, self.a, BEFORE)
            pool.submit(
                self.call,
                "allocate",
                self.a,
                position=self.p,
                market=WB,
                bucket="listed",
                qty=10,
                previous=0,
                verified=True,
            ).result()
            old = views.snapshot(w, screen="home", market=O)
            self.assertEqual(old["free"], 194)
            reads = [
                pool.submit(self.read, "home", user) for user in (other, self.a) * 4
            ]
            self.assertEqual([x.result()["free"] for x in reads], [0, 184] * 4)

    def test_page_change_and_roles(self):
        populate(self, 55)
        self.assertEqual(self.read("factory", self.a)["history"][0]["owner"], self.a)
        self.assertIsNotNone(self.read("factory", self.a)["nextPage"])
        for role in ("approve", "dispatch"):
            worker = self.member(role, [])
            state = self.read("orders", worker)
            self.assertEqual(state["history"], [])
            self.assertNotIn("jobs", state)
            self.assertNotIn("people", state)
        self.assertEqual(self.read("jobs", self.a)["history"], [])
        self.assertEqual(self.read("returns", self.a)["history"], [])
        with self.assertRaises(Problem):
            self.read("unknown")
