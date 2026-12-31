"""Only disposable credentials, approvals and SQLite files. Never contact a VPS."""

import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import accounts, core, documents, lead_recovery as recovery, maintenance
from tests.legal_fixture import accept, bundle, choice
from tests.test_live import Base, client


def code():
    return secrets.token_urlsafe(32)


class LeadRecovery(Base):
    def setUp(self):
        super().setUp()
        self.a = client()
        self.packet = bundle()
        self.proof, self.next, self.temp = code(), code(), code()
        with core.transaction() as db:
            documents.publish(db, self.packet)
        self.login(self.a, self.secret)
        accept(self.a)

    def login(self, browser, password, status=200):
        self.post(browser, "login", status, login="ChIeF", password=password)

    def enroll(self):
        self.assertTrue(recovery.change(self.packet, "chief", self.secret, self.proof))

    def issue(self):
        return recovery.change(self.packet, "chief", self.proof, self.next, self.temp)

    def test_denies_non_console_and_public_routes(self):
        for command in ("enroll", "recover"):
            result = subprocess.run(
                [sys.executable, "-B", "-m", "server.lead_recovery", command, "unused"],
                input=b"",
                capture_output=True,
                timeout=10,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("закрытая консоль", result.stderr.decode())
        for op in ("recover", "enroll", "recover-owner", "replace_temporary"):
            self.assertNotIn(op, core.ACTIONS)
            self.post(self.a, op, 403)
        self.post(self.a, "reset", 403, target=self.lead)
        with core.transaction() as db:
            with self.assertRaises(core.Problem):
                accounts.reissue_owner(db, self.temp)
        with self.assertRaises(core.Problem):
            self.issue()
        self.login(client(), self.secret)

    def test_identity_gates_and_transactional_rollback(self):
        self.assertFalse(recovery.change(self.packet, "chief", code(), self.proof))
        self.enroll()
        other = self.member()
        with self.assertRaises(core.Problem):
            recovery.change(self.packet, other, self.proof, self.next, self.temp)
        with self.assertRaises(core.Problem):
            recovery.change(self.packet, "chief", self.proof, self.next, self.next)
        with (
            patch.object(core, "audit", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.issue()
        self.assertEqual(self.a.get("/api/state").status_code, 200)
        with core.transaction() as db:
            db.execute("UPDATE users SET enabled=0 WHERE id=?", (self.lead,))
        with self.assertRaises(core.Problem):
            self.issue()
        with core.transaction() as db:
            db.execute(
                "UPDATE users SET enabled=1,temporary=1 WHERE id=?", (self.lead,)
            )
        with self.assertRaises(core.Problem):
            self.issue()
        with core.transaction() as db:
            db.execute("UPDATE users SET temporary=0 WHERE id=?", (self.lead,))
        self.login(client(), self.secret)
        maintenance.freeze()
        with self.assertRaises(core.Problem):
            self.issue()

    def test_recovery_throttle_independent_of_login(self):
        self.enroll()
        with core.transaction() as db:
            db.executemany(
                "INSERT INTO failures VALUES(?,?)",
                [("lead-recovery:" + self.lead, int(time.time()))] * 7,
            )
        self.assertFalse(
            recovery.change(self.packet, "chief", code(), self.next, self.temp)
        )
        with self.assertRaises(core.Problem) as denied:
            self.issue()
        self.assertEqual(denied.exception.status, 429)
        self.login(client(), self.secret)

    def test_races_and_replay(self):
        other = self.member()
        with core.transaction() as db:
            other_token = accounts.session(db, other, int(time.time()))
        second = client()
        self.login(second, self.secret)
        self.enroll()
        self.assertEqual(self.a.get("/api/state").status_code, 200)
        self.assertEqual(second.get("/api/state").status_code, 200)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(
                sorted(pool.map(lambda _: self.issue(), range(2))), [False, True]
            )
        for c in (self.a, second):
            self.assertEqual(c.get("/api/state").status_code, 401)
        self.login(client(), self.secret, 401)
        with core.transaction(False) as db:
            self.assertEqual(
                accounts.current(db, other_token, int(time.time())).me, other
            )
        candidates = [client(), client()]
        with ThreadPoolExecutor(2) as pool:
            statuses = list(
                pool.map(
                    lambda c: (
                        c.post(
                            "/api/login", json=dict(login="chief", password=self.temp)
                        ).status_code
                    ),
                    candidates,
                )
            )
        self.assertEqual(sorted(statuses), [200, 401])
        active = candidates[statuses.index(200)]
        self.assertTrue(active.get("/api/state").json()["recovery"])
        self.post(active, "invite", 403, role="owner", markets=[])
        self.post(active, "setup", 422, password=self.temp, repeat=self.temp)
        password = code()
        self.post(active, "setup", password=password, repeat=password)
        self.login(client(), self.temp, 401)
        self.login(client(), password)
        state = active.get("/api/state")
        self.assertEqual(state.json()["me"]["id"], self.lead)
        with core.transaction(False) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM users WHERE role='lead'").fetchone()[
                    0
                ],
                1,
            )
            raw = "".join(db.iterdump())
            ref = recovery.registration(db, self.lead)
            self.assertEqual(recovery.verifier_path(ref).stat().st_mode & 0o777, 0o600)
            self.assertNotIn(ref, state.text)
            for value in (self.secret, self.proof, self.next, self.temp, password):
                self.assertNotIn(value, raw + state.text)
            for event in (recovery.ENROLLED, recovery.ISSUED, "password_recovered"):
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM journal WHERE action=? AND uid=? AND target=?",
                        (event, self.lead, self.lead),
                    ).fetchone()[0],
                    1,
                )

    def test_unused_password_expires_and_new_code_can_restart(self):
        self.enroll()
        self.assertTrue(self.issue())
        with patch("time.time", return_value=time.time() + recovery.WINDOW + 1):
            self.login(client(), self.temp, 401)
            with self.assertRaises(core.Problem):
                recovery.change(self.packet, "chief", self.secret, code())
            fresh = code()
            self.assertTrue(
                recovery.change(self.packet, "chief", self.next, code(), fresh)
            )
            self.login(client(), fresh)

    def test_expired_lost_session_and_new_proof(self):
        self.enroll()
        self.assertTrue(self.issue())
        self.login(self.a, self.temp)
        with patch("time.time", return_value=time.time() + recovery.WINDOW + 1):
            self.assertEqual(self.a.get("/api/state").status_code, 401)
            self.login(client(), self.temp, 401)
        self.assertFalse(self.issue())
        second = code()
        self.assertTrue(
            recovery.change(self.packet, "chief", self.next, code(), second)
        )
        self.assertEqual(self.a.get("/api/state").status_code, 401)
        self.login(client(), second)

    def test_changed_terms_and_optional_photo(self):
        docs = self.a.get("/api/agreements").json()
        self.post(self.a, "agreements", portrait=choice(docs["portrait"], "declined"))
        self.enroll()
        revised = bundle()
        revised["documents"]["terms"].update(version=2, body="Учебная редакция №2")
        with core.transaction() as db:
            documents.publish(db, revised)
        with self.assertRaises(core.Problem):
            self.issue()
        self.packet = revised
        self.assertTrue(self.issue())
        c = client()
        self.login(c, self.temp)
        new = code()
        self.post(c, "setup", 428, password=new, repeat=new)
        pending = c.get("/api/state").json()["pending"]
        self.assertEqual(pending["terms"]["version"], 2)
        self.post(c, "agreements", terms=choice(pending["terms"], "accepted"))
        self.post(c, "setup", password=new, repeat=new)
        self.assertFalse(c.get("/api/state").json()["portrait"])
        self.assertEqual(
            c.get("/api/agreements").json()["portrait"]["status"], "declined"
        )

    def test_approval_and_missing_verifier_fail_closed(self):
        wrong = bundle()
        wrong["documents"]["privacy"]["body"] += "!"
        with self.assertRaises(core.Problem):
            recovery.change(wrong, "chief", self.secret, self.proof)
        with core.transaction() as db:
            db.execute("DELETE FROM decisions")
        with self.assertRaises(core.Problem):
            self.enroll()
        accept(self.a)
        self.enroll()
        with core.transaction(False) as db:
            ref = recovery.registration(db, self.lead)
        path = recovery.verifier_path(ref)
        path.write_text("changed")
        with self.assertRaises(core.Problem):
            self.issue()
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.issue()
        self.login(client(), self.secret)
