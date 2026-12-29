"""No live connection. Refuse the application DB and limit output to daily totals."""

import io
import json
import os
import secrets
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import ozon_probe
from server.market_facts import stamp
from server.market_sync import Reader
from tests.sync_fixture import ozon_item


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
        self.enterContext(
            patch("sqlite3.connect", side_effect=AssertionError("sqlite"))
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
