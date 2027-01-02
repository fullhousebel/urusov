"""Authenticated actor, operational subject and API identity are independent."""

import json
import secrets
from unittest.mock import patch

from server import documents, shop_names
from server.core import Problem, transaction, uid
from tests.legal_fixture import accept, bundle
from tests.sync_fixture import wb_token
from tests.test_live import Base, ITEM, O, Z, client


class Cabinets(Base):
    def setUp(self):
        super().setUp()
        with transaction() as db:
            documents.publish(db, bundle())
        self.root = client()
        self.post(self.root, "login", login="chief", password=self.secret)
        accept(self.root)
        self.issue = self.post(
            self.root,
            "invite",
            role="seller",
            markets=[O, Z],
            identity=dict(name="Анна", surname="Тестова", phone="+70000000000"),
            storeNames={O: "Первый", Z: "Второй"},
        )
        self.s = self.issue["id"]
        self.other = self.member()

    def screen(self, name, key=None, market=O):
        response = self.root.get(
            "/api/state",
            headers={
                "X-Urusov-Shop": key or self.s,
                "X-Urusov-View": name,
                "X-Urusov-Market": market,
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def write(self, route, status=200, *, scope=None, nonce=None, **args):
        r = self.root.post(
            "/api/" + route,
            headers={
                "X-Urusov-Shop": scope or self.s,
                "Idempotency-Key": nonce or uid(),
            },
            json=args,
        )
        self.assertEqual(r.status_code, status, route)
        return r.json()

    def setting(self, level="seller", title="", storeIds=None):
        return dict(
            target=self.s,
            expected=self.screen("profile")["cabinet"]["revision"],
            level=level,
            title=title,
            storeIds=storeIds or {},
        )

    def stock(self):
        batch = self.write(
            "intake",
            owner=self.s,
            date="2027-01-02",
            lines=[dict(ITEM, pieces=16, boxes=1)],
        )["id"]
        self.write(
            "advance", 403, key=batch, step="receive", actual=[16], scope=self.other
        )
        self.write("advance", key=batch, step="receive", actual=[16])
        event = self.screen("factory")["history"][0]["history"][0]
        self.assertNotIn("cabinet", event)
        self.assertEqual(event["by"], self.lead)
        return self.screen("stock")["positions"][0]["id"]

    def activate(self):
        browser = client()
        self.post(
            browser,
            "login",
            login=self.issue["login"],
            password=self.issue["temporary"],
        )
        accept(browser)
        state = browser.get("/api/state").json()
        self.assertTrue(state["setup"])
        self.assertEqual(state["me"]["profile"]["surname"], "Тестова")
        pw = secrets.token_urlsafe(16)
        self.post(
            browser,
            "setup",
            surname="Тестова",
            name="Анна",
            phone="+70000000000",
            login="Логин01",
            password=pw,
            repeat=pw,
        )
        return browser

    def test_pre_activation_write_scope_and_author(self):
        pos = self.stock()
        self.assertEqual(self.screen("stock", self.other)["positions"], [])
        self.assertFalse(self.screen("factory", self.other)["history"])
        for market in (O, Z):
            self.assertEqual(self.screen("home", market=market)["free"], 16)
        n = uid()
        fields = dict(
            market=O, position=pos, qty=3, previous=0, bucket="held", verified=False
        )
        self.write("allocate", 403, scope=self.other, **fields)
        self.write("allocate", nonce=n, **fields)
        self.assertTrue(self.write("allocate", nonce=n, **fields)["repeated"])
        self.write("allocate", 409, nonce=n, scope=self.other, **fields)
        self.assertEqual(self.screen("home", market=Z)["free"], 13)
        self.write(
            "shipment",
            mode="fbo",
            shop=self.s,
            market=O,
            destination="Склад",
            lines=[dict(position=pos, qty=3, held=3)],
        )
        self.assertEqual(self.screen("jobs")["jobs"][0]["shop"], self.s)
        self.assertFalse(self.screen("jobs", self.other)["jobs"])
        self.write("discount", 403, shop=self.other, market=O, unit=5, box=0)
        self.write("discount", shop=self.s, market=O, unit=5, box=0)
        self.assertFalse(self.screen("money", self.other)["discounts"])
        self.write("tariff", 403, service="unit", price=500)
        self.write("tariff", shop=self.s, service="unit", price=500)
        self.write("reset", 403, target=self.s)
        self.write("credentials", 403)
        self.write("agreements", 403)
        self.write("avatar", 403)
        with transaction(False) as db:
            journal = db.execute(
                "SELECT uid,details FROM journal WHERE action IN ('intake','advance','shipment','allocate','discount','tariff')"
            ).fetchall()
            self.assertEqual(len(journal), 6)
            for actor, details in journal:
                self.assertEqual(
                    (actor, json.loads(details)["cabinet"]), (self.lead, self.s)
                )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM decisions WHERE uid=?", (self.s,)
                ).fetchone()[0],
                0,
            )
        browser = self.activate()
        self.assertEqual(
            browser.get("/api/state").json()["positions"][0]["physical"], 16
        )
        browser.headers["X-Urusov-Shop"] = self.other
        self.assertEqual(
            browser.get("/api/state", headers={"X-Urusov-View": "stock"}).status_code,
            403,
        )
        self.post(browser, "allocate", 403, **fields)
        self.assertEqual(self.screen("profile")["me"]["id"], self.lead)

    def test_levels_and_explicit_delegated_transfer(self):
        pos = self.stock()
        f = dict(position=pos, market=O, qty=2, recipient=self.other)
        key = self.write("offer", **f)["id"]
        self.write("decide", scope=self.other, key=key, decision="accept")
        self.assertEqual(self.screen("home")["free"], 14)
        self.assertEqual(self.screen("home", self.other)["free"], 2)
        self.write("offer", 403, scope=self.other, **f)
        self.write("cabinet_settings", **self.setting("Pro", "Амбассадор"))
        b = self.activate()
        self.assertEqual(
            b.get("/api/state").json()["me"]["profile"]["title"], "Амбассадор"
        )
        self.post(b, "cabinet_settings", 403, **self.setting("Plus"))
        for level in ("Pro", "Ultra", "seller"):
            self.write("cabinet_settings", **self.setting(level))
            self.post(b, "offer", 403, **f)
        args = self.setting("Plus")
        self.write("cabinet_settings", **args)
        self.write("cabinet_settings", 409, **args)
        t = self.post(b, "offer", **f)["id"]
        self.write("cabinet_settings", **self.setting("Ultra"))
        self.write("decide", 403, scope=self.other, key=t, decision="accept")
        self.post(b, "offer", 403, **f)

    @patch("http.client.HTTPSConnection")
    def test_connection_before_login_and_access_revocation(self, https):
        sid = "12345678-0000-0000-0000-000000000001"
        self.write("cabinet_settings", **self.setting(storeIds={O: "123", Z: sid}))
        response = https.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [
            b'{"roles":[{"methods":["/v1/seller/info"]}]}',
            b'{"company":{"name":"Fixture OZ"}}',
            json.dumps(dict(sid=sid, tradeMark="Fixture WB")).encode(),
        ]
        token = secrets.token_urlsafe(32)
        shop_names.connected(self.s, O, "123", read_only_token=token)
        shop_names.connected(self.s, Z, sid, read_only_token=wb_token(sid))
        p = self.screen("profile")["cabinet"]
        self.assertEqual(set(p["profile"]["apiMarkets"]), {O, Z})
        self.assertTrue(p["temporary"])
        self.assertNotIn(token, json.dumps(p))
        self.write("cabinet_settings", 409, **self.setting(storeIds={O: "999"}))
        b = self.activate()
        self.assertEqual(
            b.get("/api/state").json()["me"]["shops"],
            {O: "Fixture OZ", Z: "Fixture WB"},
        )
        self.post(self.root, "access", target=self.s, enabled=False, flags=[])
        self.assertEqual(b.get("/api/state").status_code, 401)
        self.write(
            "intake", 403, owner=self.s, date="2027-01-01", lines=[dict(ITEM, pieces=1)]
        )
        self.assertEqual(
            self.root.get(
                "/api/state", headers={"X-Urusov-Shop": self.s, "X-Urusov-View": "home"}
            ).status_code,
            403,
        )

    def test_scoped_payment_and_actor_guard(self):
        amount = 150000
        nonce = uid()
        fields = dict(market=O, amount=amount)
        key = self.write("payment", nonce=nonce, **fields)["id"]
        self.assertTrue(self.write("payment", nonce=nonce, **fields)["repeated"])
        self.assertFalse(self.screen("money", self.other)["payments"])
        self.write("confirm", 403, key=key, scope=self.other, received=amount)
        self.write("confirm", key=key, received=amount)
        self.write("confirm", 409, key=key, received=amount)
        paid = self.screen("money")["payments"]
        self.assertEqual(len(paid), 1)
        self.assertEqual((paid[0]["by"], paid[0]["shop"]), (self.lead, self.s))
        with transaction(False) as db:
            journal = db.execute(
                "SELECT uid,details FROM journal WHERE action IN ('payment','confirm')"
            ).fetchall()
            self.assertEqual(len(journal), 2)
            for actor, details in journal:
                self.assertEqual(
                    (actor, json.loads(details)["cabinet"]), (self.lead, self.s)
                )
        self.root.headers["X-Urusov-Actor"] = self.other
        self.write("payment", 409, **fields)
        del self.root.headers["X-Urusov-Actor"]
        self.assertEqual(len(self.screen("money")["payments"]), 1)

    def test_scoped_conversations(self):
        with self.assertRaises(Problem):
            self.call(
                "room", self.other, title="Чужой кабинет", market=O, members=[self.s]
            )
        c = self.member()
        private = self.call(
            "room", self.other, title="Приватный", market=O, members=[c]
        )
        self.call("post", c, channel=private, body="hidden")
        self.assertNotIn("hidden", json.dumps(self.screen("chats")))
        self.write("post", 403, channel=private, body="deny")
        msg = self.write("post", channel=O, body="от склада")["id"]
        self.assertEqual(
            next(m for m in self.screen("chats")["messages"] if m["id"] == msg)[
                "author"
            ],
            self.lead,
        )
        self.assertFalse(self.screen("chats", market=Z)["messages"])
