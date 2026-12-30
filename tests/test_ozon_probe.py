"""No live connection. Refuse the application DB and limit output to daily totals."""

import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import ozon_probe
from server.contracts import Problem
from server.market_access import ROLES, stamp
from server.market_reader import Reader, Unavailable, read_profile
from tests.market_sample import ozon_item


class ProbeTest(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = directory / "probe"
        self.secret = secrets.token_urlsafe(24)
        self.path.write_text(
            json.dumps(
                dict(
                    seller="987654321",
                    warehouse=777,
                    token=self.secret,
                    import_from="2025-12-31T00:00:00+03:00",
                )
            )
        )
        self.enterContext(
            patch.dict(
                os.environ, {"CREDENTIALS_DIRECTORY": str(directory)}, clear=True
            )
        )
        self.enterContext(patch("sys.argv", ["probe"]))
        self.enterContext(
            patch("time.time", return_value=stamp("2026-01-01T10:00:00+03:00"))
        )
        self.methods = ["/v1/roles", "/v4/posting/fbs/list", "/v3/posting/fbs/get"]
        self.row = ozon_item("123-0001-1", 6, stamp("2025-12-31T20:59:59Z"))["result"]
        self.calls = []
        self.enterContext(patch.object(Reader, "_request", side_effect=self.read))
        self.log = self.enterContext(redirect_stdout(io.StringIO()))

    def read(self, host, path, body):
        self.assertEqual(host, "api-seller.ozon.ru")
        self.calls.append(path)
        if path == "/v1/roles":
            return {"roles": [{"methods": self.methods}]}
        if path == "/v4/posting/fbs/list":
            self.assertEqual(body["filter"]["warehouse_ids"], ["777"])
            foreign = dict(
                self.row, posting_number="222", delivery_method=dict(warehouse_id=778)
            )
            return dict(postings=[self.row, foreign, self.row], has_next=False)
        self.assertEqual(path, "/v3/posting/fbs/get")
        return {"result": self.row}

    def test_isolated_aggregate_only(self):
        ozon_probe.main()
        self.assertEqual(self.calls, self.methods)
        self.assertEqual(
            json.loads(self.log.getvalue()),
            dict(pairs_by_moscow_day={"2025-12-31": 6}, counts={"accepted": 1}),
        )

    def test_refuse_db_and_excess_rights(self):
        with (
            patch.dict(os.environ, URUSOV_DB="forbidden"),
            self.assertRaises(SystemExit),
        ):
            ozon_probe.main()
        self.assertFalse(self.calls)
        self.methods.append("/v2/posting/fbs/ship")
        with self.assertRaises(SystemExit):
            ozon_probe.main()
        self.assertEqual(self.calls, ["/v1/roles"])
        self.assertEqual(self.log.getvalue(), "")

    def test_no_fake_date_or_secret_on_error(self):
        self.row["fact_delivery_date"] = None
        self.row["shipment_date"] = "2025-12-31T20:59:59Z"
        with self.assertRaises(SystemExit):
            ozon_probe.main()
        self.assertEqual(
            json.loads(self.log.getvalue()),
            dict(pairs_by_moscow_day={}, counts={"review": 1}),
        )
        with (
            patch.object(Reader, "_request", side_effect=RuntimeError(self.secret)),
            self.assertRaises(SystemExit) as exc,
        ):
            ozon_probe.main()
        self.assertNotIn(self.secret, str(exc.exception) + self.log.getvalue())

    def test_probe_rejects_even_extra_supply_read_permission(self):
        self.methods.append("/v3/supply-order/get")
        with self.assertRaises(SystemExit):
            ozon_probe.main()
        self.assertEqual(self.calls, ["/v1/roles"])
        self.assertEqual(self.log.getvalue(), "")

    def test_isolated_interpreter_without_sqlite_or_application(self):
        # No checkout on sys.path, no DB driver, no outbound socket or real credentials.
        with TemporaryDirectory() as tmp:
            for package, modules in {
                "server": (
                    "__init__",
                    "contracts",
                    "market_access",
                    "market_contracts",
                    "market_facts",
                    "market_reader",
                    "ozon_probe",
                ),
                "tests": ("__init__", "market_sample", "test_ozon_probe"),
            }.items():
                directory = Path(tmp, package)
                directory.mkdir()
                for name in modules:
                    shutil.copyfile(
                        Path(__file__).parents[1] / package / (name + ".py"),
                        directory / (name + ".py"),
                    )
            script = """
import sys
blocked = []
def guard(event, args):
    if (event == "import" and args[0].split(".")[0] in ("sqlite3", "_sqlite3")) or event in ("socket.connect", "socket.getaddrinfo"):
        blocked.append(event)
        raise RuntimeError(event)
sys.addaudithook(guard)
sys.path.insert(0, ".")
import unittest
from tests.test_ozon_probe import ProbeTest
result=unittest.TestResult()
ProbeTest("test_isolated_aggregate_only").run(result)
if blocked or {"sqlite3", "_sqlite3"}.intersection(sys.modules) or not result.wasSuccessful() or result.skipped:
    sys.exit(1)
"""
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-c", script],
                cwd=tmp,
                env={"HOME": tmp, "TMPDIR": tmp},
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual((proc.stdout, proc.stderr), (b"", b""))

    def test_mismatch_in_detail_never_counted(self):
        foreign = dict(self.row, delivery_method={"warehouse_id": 778})
        with (
            patch.object(
                Reader,
                "_request",
                side_effect=[
                    {"roles": [{"methods": self.methods}]},
                    {"postings": [self.row], "has_next": False},
                    {"result": foreign},
                ],
            ),
            self.assertRaises(SystemExit),
        ):
            ozon_probe.main()
        self.assertEqual(
            json.loads(self.log.getvalue()),
            dict(pairs_by_moscow_day={}, counts={"review": 1}),
        )

    def test_reject_out_of_window_and_over_limit(self):
        config = json.loads(self.path.read_text())
        self.path.write_text(
            json.dumps(dict(config, import_from="2025-11-01T10:00:00+03:00"))
        )
        with self.assertRaises(SystemExit):
            ozon_probe.main()
        self.assertFalse(self.calls)
        self.path.write_text(json.dumps(config))
        rows = [dict(self.row, posting_number=str(i + 1)) for i in range(101)]
        with (
            patch.object(
                Reader,
                "_request",
                side_effect=[
                    {"roles": [{"methods": self.methods}]},
                    {"postings": rows[:100], "has_next": True, "cursor": "second"},
                    {"postings": rows[100:], "has_next": False},
                ],
            ) as request,
            self.assertRaises(SystemExit),
        ):
            ozon_probe.main()
        self.assertEqual(request.call_count, 3)
        self.assertEqual(self.log.getvalue(), "")


class ReadTransport(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.connector = self.enterContext(patch("http.client.HTTPSConnection"))
        self.conn = self.connector.return_value
        self.response = self.conn.getresponse.return_value
        self.secret = secrets.token_urlsafe(24)
        self.config = ozon_probe.Probe(
            seller="987654321",
            token=self.secret,
            warehouse=777,
            import_from="2025-12-31T00:00:00Z",
        )

    def profile(self):
        return read_profile("Ozon", self.config.seller, self.secret)

    def postings(self):
        return Reader(self.config).ozon(ROLES)

    def test_timeout_redirect_and_no_raw_errors(self):
        for call, timeout, error in (
            (self.profile, 8, Problem),
            (self.postings, 15, Unavailable),
        ):
            for failure in (None, TimeoutError(self.secret)):
                with self.subTest(timeout=timeout, redirect=failure is None):
                    self.connector.reset_mock()
                    self.response.status = 307
                    self.conn.getresponse.side_effect = failure
                    with self.assertRaises(error) as caught:
                        call()
                    self.connector.assert_called_once_with(
                        "api-seller.ozon.ru", timeout=timeout
                    )
                    self.conn.set_debuglevel.assert_called_once_with(0)
                    self.conn.request.assert_called_once()
                    self.conn.close.assert_called_once()
                    self.response.read.assert_not_called()
                    self.assertNotIn(self.secret, str(caught.exception))

    def test_response_limits_and_duplicate_keys(self):
        self.response.status = 200
        for call, limit in ((self.profile, 65536), (self.postings, 4194304)):
            for payload in (b"{}" + b" " * (limit - 1), b'{"roles":[],"roles":[]}'):
                self.response.read.return_value = payload
                with self.assertRaises(Problem):
                    call()
                self.response.read.assert_called_with(limit + 1)

    def test_forbidden_destinations_and_tls_logging(self):
        with patch.dict(os.environ, SSLKEYLOGFILE="forbidden"):
            for call in (self.profile, self.postings):
                with self.assertRaises(Problem):
                    call()
        for host, path in (
            ("elsewhere.invalid", ROLES),
            ("api-seller.ozon.ru", "/v1/seller/info"),
            ("api-seller.ozon.ru", "/v4/posting/fbs/list"),
        ):
            with self.assertRaises(Problem):
                Reader(self.config)._request(host, path, {})
        self.connector.assert_not_called()
