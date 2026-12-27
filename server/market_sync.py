"""One scheduled pass for a single verified shop. No HTTP entry point."""

import http.client
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import market_facts as facts
from .acceptance import assigned, record_fact, review
from .accounts import Market
from .core import Id, Problem, Text, check, require, transaction
from .shop_names import _read, seller_id


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Product(Strict):
    model: Text
    sku: Text
    size: str = Field(max_length=60)


class Manifest(Strict):
    job: Id
    destination: int = Field(gt=0)
    packages: list[int] = Field(min_length=1)


class Account(Strict):
    user: Id
    seller: str
    market: Market
    warehouse: int = Field(gt=0)
    token: SecretStr
    products: dict[str, Product] = Field(min_length=1)
    fbw: dict[str, Manifest] = {}
    box: Text | None = None


OZON_READ = frozenset(
    {
        "/v1/roles",
        "/v3/posting/fbs/get",
        "/v3/supply-order/get",
        "/v1/supply-order/act/product/get",
        "/v1/cargoes/supplies/get",
        "/v2/cargoes/get",
    }
)


def unique_pairs(items):
    result = {}
    for key, value in items:
        check(key not in result)
        result[key] = value
    return result


class Unavailable(Exception):
    pass


class Reader:
    def __init__(self, account):
        self.account = account
        self.methods = {"/v1/roles"}
        self.orders = None
        self.end = int(time.time())
        self.start = self.end - 28 * 86400
        self.next_call = 0

    def _request(self, host, path, body=None):
        token = self.account.token.get_secret_value()
        headers = {"Content-Type": "application/json"}
        if self.account.market == "Ozon":
            require(
                host == "api-seller.ozon.ru" and path in OZON_READ and body is not None
            )
            headers.update({"Client-Id": self.account.seller, "Api-Key": token})
        else:
            require(
                host
                in ("marketplace-api.wildberries.ru", "supplies-api.wildberries.ru")
            )
            headers["Authorization"] = token
        time.sleep(max(0, self.next_call - time.monotonic()))
        self.next_call = time.monotonic() + (
            2.1 if host.startswith("supplies-") else 1.1
        )
        conn = http.client.HTTPSConnection(host, timeout=15)
        try:
            conn.request(
                "GET" if body is None else "POST",
                path,
                body=None if body is None else json.dumps(body).encode(),
                headers=headers,
            )
            response = conn.getresponse()
            if response.status in (400, 404, 422):
                check(False)
            if response.status != 200:
                raise Unavailable()
            raw = response.read(4_194_305)
            check(len(raw) <= 4_194_304)
            return json.loads(raw, object_pairs_hook=unique_pairs)
        finally:
            conn.close()

    def ozon(self, path, **body):
        require(
            self.account.market == "Ozon" and path in self.methods and path in OZON_READ
        )
        return self._request("api-seller.ozon.ru", path, body)

    def wb(self, route, sid=None, **params):
        require(self.account.market == "Wildberries")
        if route == "status":
            return self._request(
                "marketplace-api.wildberries.ru", "/api/v3/orders/status", params
            )
        if route == "orders":
            return self._request(
                "marketplace-api.wildberries.ru", "/api/v3/orders?" + urlencode(params)
            )
        suffix = {"goods": "/goods", "package": "/package", "supply": ""}[route]
        path = "/api/v1/supplies/" + str(facts.positive(sid)) + suffix
        if params:
            path += "?" + urlencode(params)
        return self._request("supplies-api.wildberries.ru", path)


def verify_account(api):
    account = api.account
    with transaction(False) as db:
        assigned(db, account)
    token = account.token.get_secret_value()
    check(token.isascii() and token.isprintable() and token.strip())
    require(seller_id(account.market, account.seller) == account.seller)
    if account.market == "Ozon":
        # Client-Id is the assigned seller on EVERY call. The v1 seller
        # profile contains company data, not a verifiable seller.id.
        roles = api.ozon("/v1/roles")
        methods = {method for role in roles["roles"] for method in role["methods"]}
        require(methods and methods <= OZON_READ)
        if roles.get("expires_at"):
            require(facts.stamp(roles["expires_at"]) > api.end)
        api.methods = methods
    else:
        require(
            _read(account.market, account.seller, token)["sid"].lower()
            == account.seller
        )
    check(
        len({(p.sku, p.model, p.size) for p in account.products.values()})
        == len(account.products)
    )
    for manifest in account.fbw.values():
        check(len(set(manifest.packages)) == len(manifest.packages))


def sync(account):
    api = Reader(account)
    verify_account(api)
    with transaction(False) as db:
        w = assigned(db, account)
        jobs = [
            (j["id"], j["mode"], j["ref"])
            for j in w.of("job").values()
            if j["market"] == account.market
            and j["shop"] == account.user
            and not j.get("parentJob")
            and j["state"] != "cancelled"
            and (
                j["state"] != "sent"
                or (
                    j.get("source") == "api"
                    and j["mode"] == "fbs"
                    and not j.get("cancelSeen")
                    and j["sent"] >= api.start
                )
            )
        ]
    counts = Counter()
    for key, mode, ref in jobs:
        try:
            if account.market == "Ozon":
                fact = (facts.ozon_fbs if mode == "fbs" else facts.ozon_fbo)(api, ref)
            else:
                fact = (
                    facts.wb_fbs(api, ref)
                    if mode == "fbs"
                    else facts.wb_fbo(api, ref, key)
                )
            result = (
                "pending"
                if fact is None
                else record_fact(account, key, mode, ref, fact)
            )
        except (
            Problem,
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
            AttributeError,
            RecursionError,
        ):
            review(account, key)
            result = "review"
        counts[result] += 1
    return counts


def main():
    try:
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "account"
        account = Account.model_validate(
            json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)
        )
        counts = sync(account)
    except Exception:
        sys.exit("Сверка приостановлена. Проверь подключение и лимиты площадки.")
    print(json.dumps(counts, sort_keys=True))
    if counts["review"] or counts["partial"]:
        sys.exit("Есть неполные или противоречивые данные. Нужна сверка.")


if __name__ == "__main__":
    main()
