"""Only fabricated credentials and local mock transports."""

import json
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import market_sync as worker
from server.core import Problem
from server.market_access import OZON_FBS, ROLES, ozon_methods
from tests.sync_fixture import wb_token

SID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
READ, ORDERS, SUPPLIES = 1 << 30, 1 << 4, 1 << 10


def account(token, **options):
    return worker.Account(
        user="1" * 24,
        market="Wildberries",
        seller=SID,
        warehouse=777,
        token=token,
        products={"1": dict(sku="1", model="sample", size="42")},
        import_from="2025-01-01T00:00:00Z",
        **options,
    )


class Credentials(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.profile = self.enterContext(
            patch("server.market_reader.read_profile", return_value={"sid": SID})
        )

    def test_sid_alone_or_unverified_scope_never_suffices(self):
        scope = READ | ORDERS
        for token in (
            "opaque",
            "bad.broken.invalid",
            wb_token(SID, ORDERS),
            wb_token(SID, scope | 2),
            wb_token(SID, scope | SUPPLIES),
            wb_token(SID, scope, exp=int(time.time()) - 1),
            wb_token(SID, scope, t=True),
            wb_token("b" * 36, scope),
            wb_token(SID, str(scope)),
        ):
            api = worker.Reader(account(token))
            with self.assertRaises(Problem):
                worker.verify_reader(api)
            with self.assertRaises(Problem):
                api.wb("orders")
        self.profile.assert_not_called()
        self.https.assert_not_called()

    def test_exact_token_still_requires_authenticated_seller_and_route(self):
        token = wb_token(SID, READ | ORDERS)
        api = worker.Reader(account(token))
        worker.verify_reader(api)
        self.profile.assert_called_once_with("Wildberries", SID, token)
        with self.assertRaises(Problem):
            api.wb("supply", 42)
        with self.assertRaises(Problem):
            api._request(
                "marketplace-api.wildberries.ru", "/api/v3/orders/42/cancel", {}
            )
        self.profile.return_value = {"sid": "b" * 36}
        with self.assertRaises(Problem):
            worker.verify_reader(api)
        with self.assertRaises(Problem):
            api.wb("orders")
        self.https.assert_not_called()

    def test_wb_manifest_requires_exact_supply_scope_and_no_redirect(self):
        fbw = {"30": dict(destination=2, packages=[45])}
        with self.assertRaises(Problem):
            worker.verify_reader(
                worker.Reader(account(wb_token(SID, READ | ORDERS), fbw=fbw))
            )
        api = worker.Reader(account(wb_token(SID, READ | ORDERS | SUPPLIES), fbw=fbw))
        worker.verify_reader(api)
        connection = self.https.return_value
        connection.getresponse.return_value.status = 307
        with self.assertRaises(worker.Unavailable):
            api.wb("goods", 30, limit=1000, offset=0)
        self.assertEqual(
            connection.request.call_args.args,
            ("GET", "/api/v1/supplies/30/goods?limit=1000&offset=0"),
        )
        self.https.assert_called_once()

    def test_bad_ozon_permissions(self):
        allowed = OZON_FBS | {ROLES}
        for data in (
            {"roles": []},
            {"roles": [{"methods": [ROLES]}]},
            {"roles": [{"methods": dict.fromkeys(allowed)}]},
            {"roles": [{"methods": list(allowed)}, {"methods": []}]},
            {
                "roles": [{"methods": list(allowed)}],
                "expires_at": "2020-01-01T00:00:00Z",
            },
        ):
            with self.assertRaises(Problem):
                ozon_methods(data, OZON_FBS, allowed)

    def test_scheduled_credential_cannot_enable_unverified_market(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=tmp),
            patch.object(worker, "sync") as sync,
        ):
            data = account(wb_token(SID, READ | ORDERS)).model_dump(mode="json")
            for market, seller in (("Wildberries", SID), ("Ozon", "123")):
                data.update(market=market, seller=seller)
                Path(tmp, "account").write_text(json.dumps(data))
                with self.assertRaisesRegex(SystemExit, "закрыта"):
                    worker.main()
            sync.assert_not_called()
            self.https.assert_not_called()
