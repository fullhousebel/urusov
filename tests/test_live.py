import io
import os
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from PIL import Image
from starlette.testclient import TestClient

from server.accounts import bootstrap
from server.core import MARKETS, Problem, Work, dump, init, transaction, uid
from server.documents import publish
from server.views import snapshot
from server.web import ASSETS, app, command
from tests.legal_fixture import accept, bundle
from tests.sync_fixture import accept_job, legacy_order

URL = "https://warehouse.invalid"
O, Z = MARKETS
ITEM = dict(sku="m023", size="41/42", model="Проверка")


def client():
    return TestClient(app, base_url=URL, headers={"origin": URL, "x-urusov": "1"})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, URUSOV_DB=tmp.name + "/db", URUSOV_ORIGIN=URL)
        env.start()
        self.addCleanup(env.stop)
        init()
        self.secret = secrets.token_urlsafe(20)
        with transaction() as db:
            bootstrap(db, "chief01", self.secret)
            self.lead = db.execute("select id from users").fetchone()[0]
            db.execute("update users set temporary=0,expires=NULL,login='chief'")

    def call(self, op, who=None, nonce=None, now=None, **args):
        with transaction() as db:
            return command(
                Work(db, who or self.lead, now), op, args, nonce or uid()
            ).get("id")

    def view(self, who=None, now=None):
        with transaction(False) as db:
            return snapshot(Work(db, who or self.lead, now))

    def member(self, role="seller", markets=MARKETS):
        ident = uid()
        with transaction() as db:
            db.execute(
                "insert into users(id,login,password,role,profile,shops,flags,temporary) values(?,?,?,?,?,?,?,0)",
                (
                    ident,
                    ident,
                    "unused",
                    role,
                    "{}",
                    dump({m: uid() for m in markets}),
                    dump(["distribute", "cost", "demand"]),
                ),
            )
        return ident

    def post(self, c, op, status=200, **body):
        r = c.post("/api/" + op, json=body, headers={"idempotency-key": uid()})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()


class Api(Base):
    def setUp(self):
        super().setUp()
        with transaction() as db:
            publish(db, bundle())

    def test_auth(self):
        with transaction() as db:
            with self.assertRaises(Problem):
                bootstrap(db, "next", self.secret)
        a, b = client(), client()
        for path in ASSETS:
            self.assertEqual(a.get("/" + path).status_code, 200, path)
        for path in [
            "/.git/config",
            "/index.html",
            "/AGENTS.md",
            "/server/schema.sql",
            "/maket/operations/domain/demo.js",
            "/maket/common.js",
            "/deploy/hostkey.py",
        ]:
            self.assertEqual(a.get(path).status_code, 404)
        self.assertEqual(a.get("/api/state").status_code, 401)
        self.post(a, "invite", 401)
        self.post(a, "login", login="chief", password=self.secret)
        accept(a)
        self.post(a, "invite", 422, role="lead", markets=[])
        res = self.post(a, "invite", role="seller", markets=[O, Z])
        token = res["temporary"]
        self.post(b, "login", login=res["login"], password=token)
        self.assertNotIn("people", b.get("/api/state").json())
        self.post(b, "agreements", 422)
        self.post(b, "payment", 428, market=O, amount=10)
        accept(b)
        self.post(b, "payment", 403, market=O, amount=10)
        password = secrets.token_urlsafe(18)
        setup = dict(
            login="Участник",
            name="Имя",
            surname="Фамилия",
            phone="+70000000000",
            password=password,
            repeat=password,
        )
        self.post(b, "setup", 422, **dict(setup, shops={O: "Подмена"}))
        self.post(b, "setup", **setup)
        self.assertEqual(b.get("/api/state").json()["me"]["shops"], {O: "", Z: ""})
        self.post(b, "invite", 403, role="seller", markets=[O])
        self.post(b, "payment", 422, market=O, role="lead", amount=1)
        self.post(b, "payment", 422, market=O, amount=True)
        self.post(b, "payment", 422, market=O, amount=1, warehouse="other")
        self.post(b, "tariff", 403, service="unit", price=0)
        self.assertEqual(
            b.post(
                "/api/logout", json={}, headers={"origin": "https://else.invalid"}
            ).status_code,
            403,
        )
        self.post(b, "logout")
        self.post(b, "login", 401, login=res["login"], password=token)
        self.post(b, "login", login="уЧасТниК", password=setup["password"])
        self.assertFalse(b.get("/api/state").json()["setup"])
        self.post(a, "reset", target=res["id"])
        self.assertEqual(b.get("/api/state").status_code, 401)
        with transaction() as db:
            raw = "".join(db.iterdump())
            for v in (self.secret, token, setup["password"]):
                self.assertNotIn(v, raw)

    def test_photos(self):
        a, b = client(), client()
        self.post(a, "login", login="chief", password=self.secret)
        accept(a)
        owner = self.member()
        batch = self.call(
            "intake", owner=owner, date="2026-04-04", lines=[dict(ITEM, pieces=3)]
        )
        raw = io.BytesIO()
        Image.new("RGB", (4, 3)).save(raw, "PNG")
        url = "/api/photo/" + batch
        self.assertEqual(a.post(url, content=b"not an image").status_code, 422)
        key = a.post(url, content=raw.getvalue()).json()["id"]
        self.assertEqual(
            a.get("/api/photo/" + key).headers["content-type"], "image/jpeg"
        )
        self.assertEqual(b.get("/api/photo/" + key).status_code, 401)
        from server.accounts import session

        with transaction() as db:
            tok = session(db, owner, int(time.time()))
        b.cookies.set("__Host-urusov", tok)
        accept(b)
        self.assertEqual(b.get("/api/photo/" + key).status_code, 200)
        other = self.member()
        with transaction() as db:
            b.cookies.set("__Host-urusov", session(db, other, int(time.time())))
        accept(b)
        self.assertEqual(b.get("/api/photo/" + key).status_code, 403)

    def test_limit(self):
        a = client()
        for _ in range(8):
            self.post(a, "login", 401, login="chief", password="wrong")
        self.post(a, "login", 429, login="chief", password="wrong")


class Stock(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = self.member(), self.member(), self.member()

    def receive(self, n=100, planned=None, item=ITEM):
        batch = self.call(
            "intake",
            owner=self.a,
            date="2026-11-30",
            lines=[dict(item, pieces=planned or n, boxes=5)],
        )
        self.call("advance", step="receive", key=batch, actual=[n], note="пересчёт")
        return self.view(self.a)["positions"][-1]["id"]

    def allocate(self, p, n, bucket="listed", market=O):
        return self.call(
            "allocate",
            self.a,
            position=p,
            bucket=bucket,
            market=market,
            qty=n,
            previous=0,
            verified=True,
        )

    def offer(self, p, n, **kwargs):
        return self.call(
            "offer", self.a, position=p, recipient=self.b, market=O, qty=n, **kwargs
        )

    def free(self):
        return self.view(self.a)["positions"][0]["free"]

    def test_intake_factory(self):
        approve = self.member("approve", [])
        dispatch = self.member("dispatch", [])
        lines = [dict(ITEM, pieces=60, boxes=5), dict(ITEM, size="", boxes=1)]
        batch = self.call(
            "intake",
            self.a,
            owner=self.a,
            approve=approve,
            dispatch=dispatch,
            date="2026-11-30",
            lines=lines,
        )
        self.assertNotIn("positions", self.view(approve))
        self.assertEqual(self.view(self.b)["batches"], [])
        with self.assertRaises(Problem):
            self.call("advance", dispatch, key=batch, step="approve")
        for who, step in [
            (approve, "approve"),
            (dispatch, "start"),
            (dispatch, "prepare"),
            (self.lead, "pickup"),
            (dispatch, "load"),
        ]:
            self.call("advance", who, key=batch, step=step)
        self.assertEqual(self.view()["positions"], [])
        self.call("advance", key=batch, step="receive", actual=[58, 7], note="пересчёт")
        with self.assertRaises(Problem):
            self.call(
                "advance", key=batch, step="receive", actual=[58, 7], note="повтор"
            )
        self.assertEqual(self.free(), 58)
        self.assertEqual(self.view(approve)["batches"][0]["lines"][0]["difference"], -2)

    def test_balance(self):
        p = self.receive()
        self.allocate(p, 40)
        self.allocate(p, 15, market=Z)
        self.allocate(p, 20, "held")
        self.offer(p, 10)
        j = self.order(p, 6)
        self.assertEqual(self.free(), 15)
        with self.assertRaises(Problem):
            self.call(
                "shipment",
                shop=self.a,
                mode="fbs",
                market=O,
                ref="123",
                lines=[dict(position=p, qty=6)],
            )
        self.call("progress", key=j, step="cancel", expected="ordered", relist=True)
        self.assertEqual(self.free(), 15)
        self.assertEqual(self.view()["shipped"], 0)

    def test_transfer(self):
        p = self.receive()
        req = self.call(
            "request_goods", self.b, market=O, owner=self.a, qty=50, product=ITEM
        )
        self.assertEqual(self.free(), 100)
        key = self.offer(p, 30, request=req, cost=7777)
        self.assertNotIn("cost", self.view(self.b)["transfers"][0])
        self.assertEqual(self.free(), 70)
        self.call("decide", self.b, key=key, decision="decline", now=1000)
        self.assertEqual(self.free(), 100)
        with self.assertRaises(Problem):
            self.call("decide", self.b, key=key, decision="reconsider", now=1030)
        self.call("decide", self.b, key=key, decision="reconsider", now=1029)
        pos = self.view(self.b)["positions"][0]
        self.assertEqual(pos["free"], 30)
        with self.assertRaises(Problem):
            self.call(
                "offer", self.b, position=pos["id"], recipient=self.c, market=O, qty=5
            )
        with self.assertRaises(Problem):
            self.call(
                "give_back",
                self.b,
                owner=self.a,
                amounts={pos["id"]: 13},
                all_free=True,
                verified=True,
            )
        self.call(
            "give_back",
            self.b,
            owner=self.a,
            amounts={pos["id"]: 13},
            all_free=False,
            verified=True,
        )
        self.assertEqual(self.view(self.b)["positions"][0]["free"], 17)
        self.assertEqual(self.free(), 83)
        self.assertEqual(self.view(self.a)["transfers"][0]["back"], 13)

    def test_race(self):
        p = self.receive(500)

        def attempt(fn):
            try:
                return fn()
            except Problem:
                return False

        with ThreadPoolExecutor(3) as pool:
            keys = list(pool.map(attempt, [lambda: self.offer(p, 200)] * 3))
            self.assertEqual(keys.count(False), 1)
            self.assertEqual(self.free(), 100)
            t = next(filter(bool, keys))
            results = list(
                pool.map(
                    attempt,
                    [
                        lambda: self.call("decide", self.a, key=t, decision="cancel"),
                        lambda: self.call("decide", self.b, key=t, decision="accept"),
                    ],
                )
            )
            self.assertEqual(results.count(False), 1)
            self.assertEqual(sum(p["physical"] for p in self.view()["positions"]), 500)

    def order(self, p, n, ref="123", **args):
        return legacy_order(self.lead, self.a, p, n, ref, **args)

    def test_fbs(self):
        with patch("time.time", return_value=1796043500):
            p = self.receive()
        self.allocate(p, 100)
        key = self.order(p, 100, now=1796043600)
        self.assertEqual(self.view()["picking"][0]["qty"], 100)
        for state in ["ordered", "packing"]:
            self.call("progress", key=key, step="next", expected=state)
        with self.assertRaises(Problem):
            self.call("progress", key=key, step="next", expected="delivery")
        self.assertEqual(accept_job(key, 1796112000), "review")
        self.assertEqual(self.view()["shipped"], 100)
        self.assertIsNone(self.view()["jobs"][0]["invoice"])
        self.assertEqual(self.view()["fbsReviews"][0]["issues"], ["tariff"])
        self.assertEqual(self.view()["positions"][0]["physical"], 0)
        self.call("tariff", service="unit", price=3000, now=1796111900)
        self.assertEqual(accept_job(key, 1796112000), "accepted")
        self.assertEqual(self.view()["positions"][0]["physical"], 0)
        self.assertEqual(self.view()["fbsReviews"], [])
        self.call("progress", key=key, step="cancel", expected="sent")
        ret = dict(key=key, index=0, qty=2, reference="r", usable=True)
        self.call("returned", **ret)
        with self.assertRaises(Problem):
            self.call("returned", **ret)
        self.assertEqual(self.free(), 2)
        self.assertEqual(self.view()["shipped"], 100)
        seller = self.view(self.a)
        self.assertNotIn("shipped", seller)
        self.assertNotIn("users", seller)
        self.assertEqual(seller["jobs"][0]["sent"], 1796112000)
        self.assertEqual(self.view()["owners"][0]["net"], 98)
        inv = self.view()["jobs"][0]["invoice"]
        self.assertEqual((inv["total"], inv["due"]), (300000, "2027-01-01"))

    def test_fbs_handover(self):
        p = self.receive()
        self.allocate(p, 30)
        self.call("tariff", service="unit", price=3000)
        for stage in ("ordered", "packing", "delivery"):
            key = self.order(p, 10, ref=stage)
            for previous in ["ordered", "packing", "delivery"]:
                if previous == stage:
                    break
                self.call("progress", key=key, expected=previous, step="next")
            args = dict(key=key, expected=stage, step="handover")
            with self.assertRaises(Problem):
                self.call("progress", self.a, **args)
            with self.assertRaises(Problem):
                self.call("progress", **args, boxes=1)
            with self.assertRaises(Problem):
                self.call("progress", **args)
            self.assertEqual(accept_job(key), "accepted")
            with self.assertRaises(Problem):
                self.call("progress", **args)
            with self.assertRaises(Problem):
                self.call("progress", key=key, expected="sent", step="handover")
        state = self.view()
        self.assertEqual(state["shipped"], 30)
        self.assertFalse(state["picking"])
        self.assertEqual(sum(j["invoice"]["total"] for j in state["jobs"]), 90000)
        self.assertEqual(self.free(), 70)

    def test_fbo(self):
        p, q = self.receive(), self.receive(item=dict(ITEM, size="45"))
        self.allocate(p, 20, "held")
        args = dict(
            market=O,
            mode="fbo",
            shop=self.a,
            lines=[dict(position=p, qty=20, held=20)],
            destination="Склад",
        )
        key = self.call("shipment", self.a, **args)
        with self.assertRaises(Problem):
            self.call("progress", key=key, expected="pending", step="handover")
        self.assertEqual(self.free(), 80)
        self.call(
            "progress", self.a, key=key, step="request_cancel", expected="pending"
        )
        with self.assertRaises(Problem):
            self.call("progress", key=key, step="next", expected="pending")
        self.assertEqual(self.free(), 80)
        self.call("progress", key=key, step="deny_cancel", expected="pending")
        self.call(
            "progress", self.a, key=key, step="request_cancel", expected="pending"
        )
        self.call("progress", key=key, step="approve_cancel", expected="pending")
        self.assertEqual(self.free(), 100)
        self.call("tariff", service="unit", price=3000)
        self.call("tariff", service="box", price=20000)
        args["lines"] = [dict(position=p, qty=5), dict(position=q, qty=7)]
        for i, total in enumerate([56000, 23000]):
            if i:
                self.call("tariff", service="box", shop=self.a, price=10000)
                self.call("discount", shop=self.a, market=O, unit=50, box=50)
            key = self.call("shipment", self.a, **args)
            for step in ["pending", "confirmed", "packing"]:
                self.call("progress", key=key, step="next", expected=step)
            with self.assertRaises(Problem):
                self.call("progress", key=key, step="next", expected="ready")
            accept_job(key)
            with self.assertRaises(Problem):
                self.call(
                    "progress", self.a, key=key, step="request_cancel", expected="sent"
                )
            self.assertEqual(self.view()["jobs"][-1]["invoice"]["total"], total)
        self.assertEqual(self.view()["jobs"][1]["invoice"]["total"], 56000)
        self.assertEqual(self.view()["shipped"], 24)

    def test_payment(self):
        with patch("time.time", return_value=1796111800):
            p = self.receive(460)
        self.allocate(p, 460)
        self.call("tariff", service="unit", price=3000, now=1796111900)
        key = self.order(p, 460, now=1796111950)
        accept_job(key, 1796112000)

        def bill(now=1796112000):
            return [
                r for r in self.view(self.a, now)["statements"] if r["market"] == O
            ][-1]

        self.assertEqual(bill()["closing"], 1380000)
        nonce = uid()
        k = self.call("payment", self.a, market=O, amount=1380000, nonce=nonce)
        self.assertIsNone(
            self.call("payment", self.a, market=O, amount=1380000, nonce=nonce)
        )
        with self.assertRaises(Problem):
            self.call("payment", self.a, market=O, amount=1, nonce=nonce)
        self.assertEqual(bill()["closing"], 1380000)
        self.call("confirm", key=k, received=1360000, now=1796112000)
        with self.assertRaises(Problem):
            self.call("confirm", key=k, received=1360000)
        self.assertEqual(bill()["closing"], 20000)
        k = self.call("payment", self.a, market=O, amount=220000)
        self.call("confirm", key=k, received=220000, now=1796112000)
        self.assertEqual(bill(1798790400)["opening"], -200000)
        self.assertEqual(bill(1798790400)["closing"], -200000)

    def test_isolation(self):
        from server.views import colleague, demand

        p = self.receive(10000)
        self.call("share", self.a, kind="stock", everyone=False, viewers=[self.b])
        with transaction(False) as db:
            self.assertEqual(colleague(Work(db, self.b), self.a), [])
        self.call("share", self.a, kind="free", everyone=False, viewers=[self.b])
        with transaction(False) as db:
            self.assertEqual(colleague(Work(db, self.b), self.a)[0]["free"], 10000)
        self.call("share", self.a, kind="free", everyone=False, viewers=[])
        self.call("share", self.a, kind="stock", everyone=False, viewers=[])
        with transaction(False) as db, self.assertRaises(Problem):
            colleague(Work(db, self.b), self.a)
        self.assertNotIn("10000", dump(self.view(self.b)))
        with self.assertRaises(Problem):
            self.call(
                "allocate",
                self.b,
                market=O,
                bucket="listed",
                position=p,
                qty=10,
                previous=0,
                verified=True,
            )
        self.allocate(p, 25)
        self.order(p, 25)
        with transaction(False) as db:
            for who, total in [(self.a, 25), (self.b, 0)]:
                self.assertEqual(
                    demand(Work(db, who), "2000-01-01", "2100-01-01", "")["total"],
                    total,
                )
        self.call("access", target=self.a, enabled=True, flags=[])
        with transaction(False) as db, self.assertRaises(Problem):
            demand(Work(db, self.a), "2000-01-01", "2100-01-01", "")
        channel = self.call("room", self.a, market=O, title="частная", members=[self.b])
        self.call("post", self.b, channel=channel, body="скрыто")
        self.assertEqual(self.view()["messages"][0]["body"], "скрыто")
        self.assertNotIn("скрыто", dump(self.view(self.c)))
        for who in [self.lead, self.c]:
            with self.assertRaises(Problem):
                self.call("post", who, channel=channel, body="нет")
