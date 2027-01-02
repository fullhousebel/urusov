import io
import json
import tempfile
import time
from pathlib import Path

from PIL import Image

from server import documents as legal
from server import migrations
from server.accounts import session
from server.core import Problem, init, transaction, uid
from tests.legal_fixture import accept, bundle, choice
from tests.test_live import Base, client


class Documents(Base):
    def logged(self, user=None):
        c = client()
        with transaction() as db:
            c.cookies.set(
                "__Host-urusov", session(db, user or self.lead, int(time.time()))
            )
        return c

    def publish(self, docs=None):
        with transaction() as db:
            legal.publish(db, docs or bundle())

    def test_closed_and_declined(self):
        c = self.logged()
        self.assertEqual(c.get("/api/state").json(), {"pending": {}})
        self.post(c, "agreements", 403)
        self.post(c, "invite", 428)
        with self.assertRaises(Problem):
            legal.load("docs/documents.template.json")
        self.publish()
        public = client()
        self.assertEqual(public.get("/api/agreements").status_code, 401)
        self.post(public, "agreements", 401)
        response = public.get("/api/documents")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(set(response.json()), set(legal.KINDS))
        for d in response.json().values():
            self.assertEqual(set(d), {"kind", "body", "title", "version", "required"})
        state = c.get("/api/state").json()
        self.assertEqual(set(state), {"pending"})
        docs = state["pending"]
        self.post(c, "agreements", 422, privacy=choice(docs["privacy"], "accepted"))
        self.post(c, "agreements", 422, uid=self.member())
        self.post(c, "agreements", terms=choice(docs["terms"], "declined"))
        for path in ["demand", "colleague/" + uid(), "photo/" + uid(), "avatar"]:
            self.assertEqual(c.get("/api/" + path).status_code, 428)
        for op in ["invite", "setup", "payment", "photo/" + uid(), "avatar"]:
            self.post(c, op, 428)
        self.assertEqual(
            c.get("/api/state").json()["pending"]["terms"]["status"], "declined"
        )
        accept(c)
        self.assertEqual(set(docs), {"terms", "personal", "privacy", "cookies"})
        self.post(c, "agreements", 422, cookies=choice(docs["cookies"], "granted"))
        self.post(c, "agreements", 422, publication=choice(docs["cookies"], "granted"))
        self.assertIn("people", c.get("/api/state").json())
        self.post(c, "logout")
        self.post(c, "login", login="chief", password=self.secret)
        self.assertFalse(c.get("/api/state").json()["setup"])
        with transaction(False) as db:
            events = db.execute("""SELECT status,version,decisions.stamp,uid FROM decisions JOIN editions
                 ON decisions.edition=editions.id ORDER BY seq""").fetchall()
            self.assertEqual(len(events), 4)
            self.assertEqual(
                [x["status"] for x in events[:4]],
                ["declined", "accepted", "acknowledged", "granted"],
            )
            self.assertTrue(
                all(
                    x["uid"] == self.lead and x["stamp"] > 0 and x["version"] == 1
                    for x in events
                )
            )

    def test_version_and_concurrent_changes(self):
        self.publish()
        c = self.logged()
        accept(c)
        stranger = self.logged(self.member())
        docs = c.get("/api/agreements").json()
        refusal = choice(docs["portrait"], "declined")
        self.post(stranger, "agreements", 409, portrait=refusal)
        self.post(c, "agreements", portrait=refusal)
        self.post(c, "agreements", 409, portrait=refusal)
        changed = bundle()
        changed["documents"]["portrait"].update(version=2, body="Только тест 2")
        self.publish(changed)
        self.assertIn("people", c.get("/api/state").json())
        self.assertIsNone(c.get("/api/agreements").json()["portrait"]["status"])
        changed["documents"]["terms"].update(version=2, body="Только тест 2")
        self.publish(changed)
        self.publish(changed)
        self.post(c, "invite", 428)
        pending = c.get("/api/state").json()["pending"]
        self.assertIsNone(pending["terms"]["status"])
        self.assertEqual(pending["privacy"]["status"], "acknowledged")
        self.post(c, "agreements", 409, terms=choice(docs["terms"], "accepted"))
        self.post(c, "agreements", terms=choice(pending["terms"], "accepted"))
        self.assertIn("people", c.get("/api/state").json())
        with self.assertRaises(Problem):
            self.publish()
        changed["documents"]["terms"]["version"] = 3
        changed["documents"]["privacy"]["title"] = "Запрещённая подмена"
        with self.assertRaises(Problem):
            self.publish(changed)
        with transaction(False) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM editions").fetchone()[0], 7
            )
        self.assertIn("people", c.get("/api/state").json())

    def test_portrait_withdrawal(self):
        self.publish()
        c = self.logged()
        accept(c)
        path = "/api/avatar"
        raw = io.BytesIO()
        Image.new("RGB", (2, 2)).save(raw, "PNG")
        self.assertFalse(c.get("/api/state").json()["avatar"])
        self.assertEqual(c.post(path, content=raw.getvalue()).status_code, 403)
        docs = c.get("/api/agreements").json()
        self.assertNotIn("publication", docs)
        self.post(c, "agreements", 403, portrait=choice(docs["portrait"], "granted"))

        def upload(photo, doc=docs["portrait"]):
            return c.post(
                path,
                content=photo,
                headers={"x-urusov-portrait-consent": doc["revision"]},
            ).status_code

        stranger = self.logged(self.member())
        accept(stranger)
        self.assertEqual(
            upload(raw.getvalue(), stranger.get("/api/agreements").json()["portrait"]),
            409,
        )
        self.assertEqual(upload(b""), 422)
        self.assertEqual(upload(b"bad"), 422)
        self.assertIsNone(c.get("/api/agreements").json()["portrait"]["status"])
        self.post(c, "agreements", portrait=choice(docs["portrait"], "declined"))
        self.assertIn("people", c.get("/api/state").json())
        self.assertEqual(upload(raw.getvalue()), 409)
        updated = c.get("/api/agreements").json()["portrait"]
        self.assertEqual(upload(raw.getvalue(), updated), 200)
        self.assertEqual(c.post(path, content=raw.getvalue()).status_code, 200)
        self.assertEqual(c.get(path).headers["cache-control"], "no-store")
        self.assertTrue(c.get("/api/state").json()["avatar"])
        self.assertEqual(client().get(path).status_code, 401)
        other = self.logged(self.member())
        accept(other)
        self.assertEqual(other.get(path + "?uid=" + self.lead).status_code, 403)
        docs = c.get("/api/agreements").json()
        self.post(c, "agreements", portrait=choice(docs["portrait"], "revoked"))
        self.assertEqual(upload(raw.getvalue(), updated), 409)
        self.assertEqual(c.post(path, content=raw.getvalue()).status_code, 403)
        self.assertEqual(c.get(path).status_code, 403)
        self.assertFalse(c.get("/api/state").json()["avatar"])
        with transaction(False) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM avatars").fetchone()[0], 0
            )
            self.assertEqual(
                legal.current(db, self.lead)["portrait"]["status"], "revoked"
            )
        renewed = c.get("/api/agreements").json()["portrait"]
        self.assertEqual(upload(raw.getvalue(), renewed), 200)
        new = bundle()
        new["documents"]["portrait"]["version"] = 2
        self.publish(new)
        self.assertEqual(c.get(path).status_code, 403)
        self.assertFalse(c.get("/api/state").json()["avatar"])
        self.assertEqual(upload(raw.getvalue(), renewed), 409)
        with transaction(False) as db:
            self.assertFalse(db.execute("SELECT 1 FROM avatars").fetchone())

    def test_optional_cookie_opt_in_is_independent(self):
        self.publish()
        c = self.logged()
        accept(c)
        docs = c.get("/api/agreements").json()
        self.assertNotIn("optional_cookies", docs)
        self.post(
            c, "agreements", 422, optional_cookies=choice(docs["cookies"], "granted")
        )
        packet = bundle()
        packet["documents"]["optional_cookies"] = dict(
            version=1, title="Проверка", body="Тест"
        )
        self.publish(packet)

        def select(status, expected=200):
            doc = c.get("/api/agreements").json()["optional_cookies"]
            self.assertFalse(doc["required"])
            self.post(c, "agreements", expected, optional_cookies=choice(doc, status))
            self.assertIn("people", c.get("/api/state").json())

        self.assertIsNone(c.get("/api/agreements").json()["optional_cookies"]["status"])
        select("declined")
        select("granted")
        select("revoked")
        with self.assertRaises(Problem):
            self.publish()
        with transaction(False) as db:
            self.assertIsNone(legal.current(db, self.lead)["cookies"]["status"])

    def test_old_publication_is_history_only(self):
        self.publish()
        c = self.logged()
        accept(c)
        with transaction() as db:
            old = db.execute(
                "INSERT INTO editions VALUES(NULL,'publication',1,'old','old','legacy',1)"
            ).lastrowid
            db.execute(
                "INSERT INTO decisions(uid,edition,status,stamp) VALUES(?,?,'granted',2)",
                (self.lead, old),
            )
            db.execute(
                "INSERT INTO decisions(uid,edition,status,stamp) SELECT ?,id,'granted',2 FROM editions WHERE kind='cookies'",
                (self.lead,),
            )
        init()
        self.publish()
        for path in ("documents", "agreements"):
            self.assertNotIn("publication", c.get("/api/" + path).json())
        self.assertFalse(c.get("/api/state").json()["portrait"])
        cookie = c.get("/api/agreements").json()["cookies"]
        self.post(c, "agreements", cookies=choice(cookie, "revoked"))
        self.post(c, "agreements", 422, publication=choice(cookie, "granted"))
        with transaction(False) as db:
            self.assertEqual(
                [
                    tuple(r)
                    for r in db.execute(
                        "SELECT status,stamp FROM decisions WHERE edition=?", (old,)
                    )
                ],
                [("granted", 2)],
            )

    def test_import_only_approved_editions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bundle.json"
            packet = bundle()
            path.write_text(json.dumps(packet))
            self.publish(legal.load(path))
            for invalid in (
                '{"approved":false,' + json.dumps(packet)[1:],
                json.dumps(dict(packet, approved=False)),
                json.dumps(dict(packet, documents={})),
                "[]",
            ):
                path.write_text(invalid)
                with self.assertRaises(Problem):
                    legal.load(path)
            with self.assertRaises(Problem):
                self.publish(
                    dict(
                        packet,
                        documents=dict(
                            packet["documents"],
                            publication=packet["documents"]["portrait"],
                        ),
                    )
                )
            for key in legal.KINDS:
                broken = bundle()
                del broken["documents"][key]
                with self.assertRaises(Problem):
                    self.publish(broken)
            packet["documents"]["portrait"]["body"] = " "
            with self.assertRaises(Problem):
                self.publish(packet)

    def test_existing_database(self):
        self.member()
        with transaction() as db:
            for table in ("avatars", "decisions", "editions", "shop_bindings"):
                db.execute("DROP TABLE " + table)
            db.execute("UPDATE users SET consent='legacy'")
            db.execute("INSERT INTO records VALUES('product','test','{}')")
            users = db.execute("SELECT * FROM users").fetchall()
            # Recreate the real 6425312 layout, including its legacy version.
            db.execute("DROP INDEX unique_fbs_receipt")
            db.execute("DROP TABLE migrations")
            db.execute("PRAGMA user_version=1")
            migrations.apply(db)
        init()
        init()
        self.publish()
        c = client()
        self.post(c, "login", login="chief", password=self.secret)
        self.assertIn("pending", c.get("/api/state").json())
        accept(c)
        self.assertFalse(c.get("/api/state").json()["setup"])
        with transaction(False) as db:
            self.assertEqual(users, db.execute("SELECT * FROM users").fetchall())
            self.assertEqual(
                db.execute("SELECT id FROM records").fetchone()[0], "product"
            )
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_install_assets(self):
        c = client()
        base = "/maket/operations/"
        r = c.get(base + "manifest.webmanifest")
        self.assertIn("application/manifest+json", r.headers["content-type"])
        manifest = r.json()
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual({manifest[k] for k in ("start_url", "scope", "id")}, {base})
        self.assertEqual(manifest["name"], "ФФ УРУСОВ")
        self.assertEqual(manifest["short_name"], "ФФ УРУСОВ")
        self.assertEqual(
            {(icon["sizes"], icon["purpose"]) for icon in manifest["icons"]},
            {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")},
        )
        html = c.get(base).text
        self.assertIn('name="apple-mobile-web-app-title" content="ФФ УРУСОВ"', html)
        self.assertIn(
            'rel="apple-touch-icon" sizes="180x180" href="media/touch-180.png"', html
        )
        self.assertIn('rel="icon" href="media/emblem.png"', html)
        for icon in manifest["icons"] + [
            dict(src="media/touch-180.png", sizes="180x180"),
            dict(src="media/emblem.png", sizes="512x512"),
        ]:
            response = c.get(base + icon["src"])
            self.assertEqual(response.headers["content-type"], "image/png")
            with Image.open(io.BytesIO(response.content)) as im:
                im.load()
                self.assertEqual(icon["sizes"], f"{im.width}x{im.height}")
                self.assertEqual(im.mode, "RGB")
                if icon.get("purpose") == "maskable":
                    # The light silhouette must survive every Android icon mask.
                    diameter = im.width
                    radius_squared = max(
                        (x + 0.5 - diameter / 2) ** 2 + (y + 0.5 - diameter / 2) ** 2
                        for y in range(diameter)
                        for x in range(diameter)
                        if min(im.getpixel((x, y))) >= 180
                    )
                    self.assertLessEqual(radius_squared, (diameter * 0.4) ** 2)
        self.assertIn(c.get("/api/build").json()["build"], c.get(base).text)
        for path in (base, base + "sw.js", "/api/state", "/api/agreements"):
            self.assertEqual(c.get(path).headers["cache-control"], "no-store")
        self.assertEqual(
            c.post(
                "/api/login", headers={"x-urusov-build": "old"}, json={}
            ).status_code,
            409,
        )
