import json
import os
import secrets
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from server import accounts, documents, shop_names
from server.core import Problem, transaction, uid
from tests.legal_fixture import accept, bundle, choice
from tests.sync_fixture import wb_token
from tests.test_live import Base, O, Z, client


def profile(login, password):
    return dict(
        login=login,
        password=password,
        repeat=password,
        name="Имя",
        surname="Фамилия",
        patronymic="Отчество",
        email="example@example.invalid",
        phone="+7 (000) 000-00-00",
    )


class Activation(Base):
    def setUp(self):
        super().setUp()
        self.a = client()
        with transaction() as db:
            documents.publish(db, bundle())
            token = accounts.session(db, self.lead, int(time.time()))
        self.a.cookies.set("__Host-urusov", token, domain="warehouse.invalid", path="/")
        accept(self.a)

    def issue(self, **params):
        return self.post(self.a, "invite", role="seller", markets=[O], **params)

    def test_consumed_at_login_once_and_reissued(self):
        header = {"idempotency-key": uid()}

        def issue():
            return self.a.post(
                "/api/invite", json={"role": "seller", "markets": [O]}, headers=header
            ).json()

        first = issue()
        self.assertEqual(issue(), {"repeated": True})
        other = self.issue()
        self.assertNotEqual(first["login"], other["login"])
        self.assertNotEqual(first["temporary"], other["temporary"])
        self.assertGreaterEqual(len(first["temporary"]), 24)
        auth = dict(login=first["login"], password=first["temporary"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(
                pool.map(
                    lambda c: c.post("/api/login", json=auth), [client(), client()]
                )
            )
        self.assertEqual(sorted(r.status_code for r in responses), [200, 401])
        new = self.post(self.a, "reset", target=first["id"])
        self.assertEqual(new["login"], first["login"])
        b = client()
        self.post(b, "login", login=new["login"], password=new["temporary"])
        accept(b)
        self.assertFalse(b.get("/api/state").json()["recovery"])
        self.post(b, "logout")
        self.post(b, "login", 401, login=new["login"], password=new["temporary"])
        with transaction() as db:
            db.execute("UPDATE users SET expires=1 WHERE id=?", (other["id"],))
        self.post(b, "login", 401, login=other["login"], password=other["temporary"])

    def test_no_profile_before_current_documents(self):
        issued = self.issue()
        b = client()
        self.post(b, "login", login=issued["login"], password=issued["temporary"])
        fields = profile("МоЙЛогин", secrets.token_urlsafe(16))
        pending = b.get("/api/state").json()
        self.assertEqual(set(pending), {"pending"})
        self.post(b, "setup", 428, **fields)
        self.post(
            b, "credentials", 428, currentPassword=issued["temporary"], login="новый1"
        )
        docs = pending["pending"]
        self.post(
            b,
            "agreements",
            **{
                k: choice(docs[k], "declined" if k == "personal" else status)
                for k, status in documents.REQUIRED.items()
            },
        )
        self.post(b, "setup", 428, **fields)
        grant = b.get("/api/state").json()["pending"]["personal"]
        self.post(b, "agreements", personal=choice(grant, "granted"))
        self.assertTrue(b.get("/api/state").json()["setup"])
        self.post(
            b, "credentials", 403, currentPassword=issued["temporary"], login="новый1"
        )
        revised = bundle()
        revised["documents"]["terms"].update(
            version=2, body="Другая редакция для проверки"
        )
        with transaction() as db:
            documents.publish(db, revised)
        self.post(b, "setup", 428, **fields)
        with transaction(False) as db:
            row = db.execute(
                "SELECT login,profile,temporary FROM users WHERE id=?", (issued["id"],)
            ).fetchone()
            self.assertEqual(tuple(row), (issued["login"], "{}", accounts.ACTIVATING))
        new = b.get("/api/state").json()["pending"]["terms"]
        self.post(b, "agreements", terms=choice(new, "accepted"))
        self.post(b, "setup", **fields)
        self.assertEqual(b.get("/api/state").json()["me"]["login"], fields["login"])

    def test_activation_recovery_and_rotation(self):
        invite = self.issue()
        b, c = client(), client()
        self.post(b, "login", login=invite["login"], password=invite["temporary"])
        accept(b)
        password = "Ab*5-Testz"
        fields = profile("ЁжИк-А", password)
        for invalid in [
            dict(login="abcde"),
            dict(login=invite["login"].upper()),
            dict(name=""),
            dict(surname=""),
            dict(phone=""),
            dict(email="not-an-email"),
            dict(password="12345", repeat="12345"),
            dict(password="Яabc123", repeat="Яabc123"),
            dict(password="abc 123", repeat="abc 123"),
            dict(password="abc😀123", repeat="abc😀123"),
            dict(repeat=password.lower()),
            dict(shops={O: "Подмена"}),
            dict(role="lead"),
        ]:
            self.post(b, "setup", 422, **(fields | invalid))
        self.post(b, "setup", **fields)
        state = b.get("/api/state").json()["me"]
        self.assertEqual(state["login"], "ЁжИк-А")
        self.assertNotIn("loginDisplay", state["profile"])
        other = self.issue()
        d = client()
        self.post(d, "login", login=other["login"], password=other["temporary"])
        accept(d)
        self.post(d, "setup", 409, **profile("ёжИК-А", password))
        self.assertEqual(state["profile"]["email"], fields["email"])
        self.assertEqual(state["profile"]["patronymic"], fields["patronymic"])
        self.assertEqual(state["profile"]["phone"], "+70000000000")
        # A previously saved Unicode password remains usable until the owner changes it.
        password = "Я* 5😀z"
        with transaction() as db:
            db.execute("UPDATE users SET password=? WHERE id=?", (accounts.password_hash(password), invite["id"]))
        self.post(c, "login", 401, login="ёжик-а", password=password.lower())
        self.post(c, "login", login="ЁЖик-А", password=password)
        self.post(b, "credentials", 403, currentPassword="wrong!", login="Другой")
        self.post(
            b,
            "credentials",
            422,
            currentPassword=password,
            login="Другой",
            target=self.lead,
        )
        self.post(b, "credentials", currentPassword=password, login="ЁЖик-а")
        self.assertEqual(b.get("/api/state").json()["me"]["login"], "ЁЖик-а")
        self.post(b, "credentials", currentPassword=password, login="Другой")
        self.assertEqual(c.get("/api/state").status_code, 401)
        self.post(c, "login", 401, login="ЁЖИК-А", password=password)
        self.post(c, "login", login="Другой", password=password)
        self.post(b, "credentials", 422, currentPassword=password, password="Новый123", repeat="Новый123")
        replacement = secrets.token_urlsafe(16)
        self.post(
            b,
            "credentials",
            currentPassword=password,
            password=replacement,
            repeat=replacement,
        )
        self.assertEqual(c.get("/api/state").status_code, 401)
        self.post(c, "login", 401, login="Другой", password=password)
        self.post(c, "login", login="Другой", password=replacement)
        self.post(c, "reset", 403, target=self.lead)
        reset = self.post(self.a, "reset", target=invite["id"])
        self.assertEqual(reset["login"], "Другой")
        for tab in (b, c):
            self.assertEqual(tab.get("/api/state").status_code, 401)
        self.post(c, "login", 401, login=reset["login"], password=replacement)
        self.post(c, "login", login=reset["login"], password=reset["temporary"])
        self.assertTrue(c.get("/api/state").json()["recovery"])
        self.post(c, "setup", 422, **fields)
        self.post(b, "login", 401, login=reset["login"], password=reset["temporary"])
        self.post(
            c, "setup", 422, password=reset["temporary"], repeat=reset["temporary"]
        )
        self.post(c, "setup", 422, password="Новый123", repeat="Новый123")
        fresh = secrets.token_urlsafe(18)
        self.post(c, "setup", password=fresh, repeat=fresh)
        recovered = c.get("/api/state").json()["me"]
        self.assertEqual(recovered, state | {"login": "Другой"})
        with transaction(False) as db:
            raw = "".join(db.iterdump())
        leader = self.a.get("/api/state").text
        for secret in (
            invite["temporary"],
            reset["temporary"],
            password,
            replacement,
            fresh,
        ):
            self.assertNotIn(secret, raw)
            self.assertNotIn(secret, leader)
        self.assertNotIn('"password":', leader)
        self.post(
            self.a, "credentials", 409, currentPassword=self.secret, login="ДРУГОЙ"
        )

    def test_reauthentication_throttle_and_owner_guard(self):
        with transaction() as db:
            with self.assertRaises(Problem):
                accounts.reissue_owner(db, secrets.token_urlsafe(18))
            db.executemany(
                "INSERT INTO failures VALUES(?,?)",
                [(accounts.digest("chief"), int(time.time()))] * 7,
            )
        self.post(self.a, "credentials", 403, currentPassword="wrong!", login="ДРУГОЙ")
        self.post(self.a, "credentials", 429, currentPassword="wrong!", login="ДРУГОЙ")
        self.post(client(), "login", 429, login="CHIEF", password=self.secret)

    @patch("http.client.HTTPSConnection")
    def test_scoped_name_sync(self, https):
        sid = "12345678-0000-0000-0000-000000000001"
        user = self.post(
            self.a, "invite", role="seller", markets=[O, Z], storeIds={O: "123", Z: sid}
        )["id"]
        self.post(
            self.a, "invite", 409, role="seller", markets=[O], storeIds={O: "123"}
        )
        self.post(
            self.a, "invite", 422, role="seller", markets=[O], shops={O: "Подмена"}
        )
        self.post(self.a, "connected", 403)
        token = secrets.token_urlsafe(30)
        with transaction() as db:
            db.execute("UPDATE users SET temporary=0,expires=NULL WHERE id=?", (user,))
        with self.assertRaises(Problem):
            shop_names.connected(user, O, "999", read_only_token=token)
        https.assert_not_called()
        response = https.return_value.getresponse.return_value
        response.status = 200
        roles = json.dumps({"roles": [{"methods": ["/v1/seller/info"]}]}).encode()
        response.read.side_effect = [
            roles,
            json.dumps({"seller": {"id": 999, "name": "Чужой"}}).encode(),
        ]
        with self.assertRaises(Problem):
            shop_names.connected(user, O, "123", read_only_token=token)
        self.assertEqual(self.view(user)["me"]["shops"][O], "")
        response.read.side_effect = [
            roles,
            json.dumps({"company": {"name": "Из API"}}).encode(),
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=tmp),
        ):
            (Path(tmp) / "seller-connection").write_text(
                json.dumps(dict(user=user, market=O, seller="123", token=token))
            )
            shop_names.after_connection()
        self.assertEqual(
            https.return_value.request.call_args.args, ("POST", "/v1/seller/info")
        )
        response.read.side_effect = None
        wb_secret = wb_token(sid)
        response.read.return_value = json.dumps(
            {"sid": sid, "tradeMark": "Из WB"}
        ).encode()
        shop_names.connected(user, Z, sid, read_only_token=wb_secret)
        self.assertEqual(
            https.return_value.request.call_args.args, ("GET", "/api/v1/seller-info")
        )
        response.status = 302
        with self.assertRaises(Problem):
            shop_names.connected(user, Z, sid, read_only_token=wb_secret)
        self.assertEqual(self.view(user)["me"]["shops"], {O: "Из API", Z: "Из WB"})
        self.assertNotIn(token, self.a.get("/api/state").text)
        with transaction(False) as db:
            self.assertNotIn(token, "".join(db.iterdump()))
            self.assertNotIn(wb_secret, "".join(db.iterdump()))
