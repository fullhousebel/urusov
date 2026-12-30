"""Freshness, access and revocation on disposable SQLite and simulated channels."""

import sqlite3
from unittest.mock import patch

from server import market_channels as channels
from server import market_sync as worker
from server.acceptance import Fact, import_fbs
from server.core import Problem, Work, transaction
from server.market_access import OZON_FBO, OZON_FBS, ROLES
from server.market_coverage import WINDOW, Coverage
from server.market_status import STALE_AFTER
from tests import test_live
from tests import test_market_sync as fixture
from tests.legal_fixture import accept
from tests.test_market_sync import AFTER, BEFORE, WB, MarketCase, O

NOW = AFTER + 600
LIST = "/v4/posting/fbs/list"


class Status(MarketCase):
    fbo = fixture.Acceptance.fbo
    internal = fixture.Acceptance.internal
    fbo_discovery = fixture.Acceptance.fbo_discovery

    def change(self, mode, enabled, epoch):
        return channels.switch(
            channels.Switch(
                **channels.scope_for(self.account, mode), enabled=enabled, epoch=epoch
            )
        )

    def status(self, mode="fbs", *, user=None, now=None):
        rows = self.view(user, now=now)["sources"]["rows"]
        return next(
            r
            for r in rows
            if r["shop"] == self.a
            and r["market"] == self.account.market
            and r["mode"] == mode
        )

    def test_legacy_listing_does_not_confirm_a_shipment_or_refresh_api(self):
        self.discovery()
        source = self.status()
        key = self.allocate(self.p, 10)
        self.assertEqual(self.status(), source)
        # Reproduce an old observation retained in SQLite, without registering
        # the retired command or giving it any new API route.
        with transaction() as db:
            work = Work(db, self.a, NOW)
            work.get("allocation", key).update(
                reported=66, status="listed", checked=NOW
            )
            work.save("reconcile", key, None, None)
        for user in (self.lead, self.a):
            with self.assertRaises(Problem):
                self.call(
                    "reconcile",
                    user,
                    position=self.p,
                    market=O,
                    reported=66,
                    status="listed",
                )

        def placement(now):
            positions = self.view(self.a, now=now)["positions"]
            return next(
                a for p in positions for a in p["allocations"] if a["id"] == key
            )

        self.assertTrue(placement(NOW)["mismatch"])
        self.assertEqual(placement(NOW)["status"], "listed")
        self.assertEqual(placement(NOW + 900)["status"], "unknown")
        self.assertEqual(self.status(), source)
        self.assertFalse(self.view()["shipments"])
        self.assertEqual(self.view()["shipped"], 0)
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.view()["positions"][-1]["physical"], 94)
        self.assertEqual(self.view()["jobs"][0]["invoice"]["total"], 18000)
        with transaction(False) as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM journal WHERE action='reconcile' AND target=?",
                    (key,),
                ).fetchone()[0],
                1,
            )

    def test_empty_success_is_neither_a_handover_nor_a_permanent_zero(self):
        self.discovery()
        self.routes[LIST]["postings"] = []
        self.assertEqual(self.status()["state"], "waiting")
        self.assertEqual(self.sync(), {})
        row = self.status()
        self.assertEqual(
            (row["state"], row["through"], row["attempt"], row["last"]),
            ("current", NOW, NOW, None),
        )
        self.assertEqual(self.status(now=NOW + STALE_AFTER - 1)["state"], "current")
        self.assertEqual(self.status(now=NOW + STALE_AFTER)["state"], "stale")
        self.assertEqual(self.status("fbo")["reason"], "idle")
        self.assertIsNone(self.status("fbo")["through"])

    def test_partial_does_not_replace_success_or_reveal_a_foreign_reference(self):
        self.discovery()
        self.sync()
        other = self.member(markets=[O])
        original = self.view(other)["sources"]
        self.fbs["result"]["products"][0]["quantity"] = 9
        with patch("time.time", return_value=NOW + 100):
            self.sync()
            row = self.status()
            self.assertEqual(
                (row["last"], row["through"], row["attempt"], row["lag"]),
                (BEFORE, NOW, NOW + 100, 100),
            )
            self.assertEqual(
                (row["gap"], row["gapEnd"], row["reason"]), (NOW, NOW + 100, "detail")
            )
            private = self.status(user=self.a)
            self.assertEqual(private["state"], "partial")
            self.assertFalse(
                {"warehouse", "reason", "attempt", "epoch", "gap"} & private.keys()
            )
            self.assertNotIn("100-20-1", str(self.view(self.a)["sources"]))
        self.assertEqual(original, self.view(other)["sources"])
        self.assertFalse(any(r["shop"] != other for r in original["rows"]))
        self.assertNotIn("sources", self.view(self.member(role="dispatch", markets=[])))

    def test_switch_during_request_invalidates_inflight_run_even_if_reenabled(self):
        self.discovery()
        self.account.mode = "fbs"
        self.roles = {"roles": [{"methods": sorted(OZON_FBS)}]}

        def revoke(*args):
            self.assertEqual(self.status()["state"], "checking")
            self.change("fbs", False, 1)
            self.change("fbs", True, 2)
            return Fact("100-20-1", BEFORE, (("1", 6),))

        with patch.object(worker.facts, "ozon_fbs", side_effect=revoke):
            self.assertTrue(self.sync()["review"])
        self.assertEqual(self.status()["state"], "waiting")
        self.assertFalse(self.view()["jobs"])
        self.assertFalse(self.statement())
        self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.change("fbs", False, 3), 4)
        with self.assertRaises(Problem):
            self.change("fbs", True, 3)
        with self.assertRaises(Problem):
            import_fbs(self.account, Fact("other", BEFORE, (("1", 6),)))
        with patch.object(worker.Reader, "ozon") as api, self.assertRaises(Problem):
            worker.sync(self.account)
        api.assert_not_called()
        self.assertEqual(self.status()["state"], "off")
        self.assertEqual(self.status()["last"], BEFORE)
        self.assertEqual(self.view()["shipped"], 6)
        self.assertEqual(self.statement(), [("2025-12", 6, 18000)])

    def test_single_fbo_worker_never_reads_or_retries_fbs(self):
        self.fbo_discovery()
        self.change("fbs", False, 1)
        self.account.mode = "fbo"
        self.roles = {"roles": [{"methods": sorted(OZON_FBO | {ROLES})}]}
        with (
            patch.object(worker, "discover_fbs", side_effect=AssertionError()),
            patch.object(worker, "retry_fbs", side_effect=AssertionError()),
        ):
            self.assertEqual(self.sync(), {"partial": 1})
        self.assertIsNone(self.status()["attempt"])
        self.assertEqual(self.status("fbo")["last"], AFTER)
        self.assertEqual(self.status("fbo")["state"], "current")
        self.assertEqual(self.view()["shipped"], 6)

    def test_wb_fbw_uses_only_supplies_and_a_matching_manifest(self):
        fixture.Acceptance.wb_manifest(self)
        self.account.mode = "fbo"
        self.account.fbw["123"] = worker.Manifest(
            job=self.key, destination=3, packages=[44]
        )
        self.change("fbs", False, 1)
        with patch.object(worker, "discover_fbs", side_effect=AssertionError()):
            self.assertEqual(self.sync(), {"accepted": 1})
        self.assertEqual(self.status("fbo")["last"], BEFORE)
        self.assertEqual(self.status()["state"], "off")
        self.assertIsNone(self.status()["attempt"])

    def test_extra_permissions_fail_without_advancing_or_disabling_other_channel(self):
        self.discovery()
        self.account.mode = "fbs"
        with self.assertRaises(Problem):
            self.sync()
        self.assertEqual(self.status()["reason"], "access")
        self.assertIsNone(self.status()["through"])
        self.assertIsNone(self.status("fbo")["attempt"])
        self.assertFalse(self.view()["jobs"])

    def test_disabled_wb_and_unapproved_scopes_fail_closed(self):
        self.discovery(WB)
        self.change("fbs", False, 1)
        self.account.mode = "fbs"
        with (
            patch.object(channels, "VERIFIED_CHANNELS", frozenset({(O, "fbs")})),
            patch("server.market_reader.read_profile") as network,
        ):
            with self.assertRaises(Problem):
                self.change("fbs", True, 2)
            with self.assertRaises(Problem):
                self.sync()
            network.assert_not_called()
        self.assertEqual(self.status()["state"], "off")
        self.assertIsNone(self.status()["through"])

    def test_midnight_changes_revision_even_without_a_new_sale(self):
        self.discovery()
        before = self.view(self.a, now=BEFORE)["sources"]
        after = self.view(self.a, now=AFTER)["sources"]
        self.assertNotEqual(before["version"], after["version"])
        self.assertEqual(before["rows"], after["rows"])

    def test_killed_attempt_and_restart(self):
        self.discovery()
        self.sync()
        account = self.account.model_copy(deep=True)
        progress = Coverage(account, "fbs", NOW - WINDOW, NOW + 60)
        progress.begin()
        self.assertEqual(self.status(now=NOW + 60)["state"], "checking")
        self.assertEqual(
            self.status(now=NOW + 60 + STALE_AFTER)["state"], "interrupted"
        )
        self.assertEqual(self.status()["through"], NOW)
        with patch("time.time", return_value=NOW + 100):
            self.sync()
            self.assertEqual(self.status()["state"], "current")
        self.assertFalse(progress.save())


class Clock(test_live.Base):
    def test_authenticated_and_requires_database_and_documents(self):
        from server.documents import publish
        from tests.legal_fixture import bundle

        with transaction() as db:
            publish(db, bundle())
        c = test_live.client()
        url = "/api/market-clock"
        self.assertEqual(c.get(url).status_code, 401)
        self.post(c, "login", login="chief", password=self.secret)
        self.assertEqual(c.get(url).status_code, 428)
        accept(c)
        state = c.get("/api/state").json()["sources"]
        with patch("server.views.snapshot", side_effect=AssertionError("full state")):
            reply = c.get(url)
        self.assertEqual(reply.headers["cache-control"], "no-store")
        self.assertEqual(set(reply.json()), {"now", "version", "user"})
        self.assertEqual(reply.json()["version"], state["version"])
        with patch(
            "server.core.connect", side_effect=sqlite3.OperationalError("private")
        ):
            self.assertEqual(c.get("/api/build").status_code, 200)
            result = c.get(url)
            self.assertEqual(result.status_code, 503)
            self.assertNotIn("private", result.text)
