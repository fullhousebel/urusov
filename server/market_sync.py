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
from .acceptance import (
    assigned,
    import_fbs,
    link_supplies,
    record_fact,
    retry_fbs,
    review,
)
from .accounts import Market
from .core import Id, Problem, Text, check, require, transaction
from .shop_names import _read, seller_id


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Product(Strict):
    model: Text
    sku: Text
    size: str = Field(max_length=60)


class FbsCorrection(Strict):
    """An approved revision in this shop's protected configuration."""

    revision: int = Field(gt=0)
    previous: Product
    corrected: Product
    effective_from: str
    decision: int = Field(gt=0)

    @property
    def start(self):
        return facts.stamp(self.effective_from)


class Manifest(Strict):
    job: Id | None = None
    destination: int = Field(gt=0)
    packages: list[int] = Field(min_length=1)


class Account(Strict):
    user: Id
    seller: str
    market: Market
    warehouse: int = Field(gt=0)
    token: SecretStr
    products: dict[str, Product] = Field(min_length=1)
    fbs_corrections: dict[str, FbsCorrection] = {}
    fbw: dict[str, Manifest] = {}
    box: Text | None = None
    import_from: str | None = None


OZON_READ = frozenset(
    {
        "/v1/roles",
        "/v3/posting/fbs/get",
        "/v4/posting/fbs/list",
        "/v3/supply-order/list",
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
        if account.import_from:
            self.start = max(self.start, facts.stamp(account.import_from))
            check(self.start <= self.end)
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


def verify_reader(api):
    account = api.account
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


def verify_account(api):
    account = api.account
    with transaction(False) as db:
        assigned(db, account)
    verify_reader(api)
    check(
        len({(p.sku, p.model, p.size) for p in account.products.values()})
        == len(account.products)
    )
    for correction in account.fbs_corrections.values():
        check(correction.start > 0)
    for manifest in account.fbw.values():
        check(len(set(manifest.packages)) == len(manifest.packages))


INVALID = (
    Problem,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    AttributeError,
    RecursionError,
)


def discover_fbs(api, existing, attempted, unresolved, posted):
    """One pass per reference, including legacy reservations missing from the list."""
    counts = Counter()
    ozon = api.account.market == "Ozon"
    if ozon:
        refs = facts.ozon_postings(api)
    else:
        api.orders = facts.wb_orders(api)
        refs = facts.wb_statuses(api, list(api.orders))

    # A local cancellation releases a reservation. Only the API can rule out
    # handover. Never re-open historical manual postings or confirmed cancellations.
    for ref, job in existing.items():
        if (
            not job.get("discovered")
            and not job.get("cancelSeen")
            and (
                job["state"] != "sent"
                or (job.get("source") == "api" and job["sent"] >= api.start)
            )
        ):
            refs.setdefault(ref, None)

    for ref, status in refs.items():
        known = existing.get(ref)
        if known:
            if known.get("cancelSeen") or (
                known["state"] == "sent" and known.get("source") != "api"
            ):
                continue
            if known.get("discovered") and status != "cancelled":
                # A local number alone is not a replay after a shop or warehouse move.
                if (ref, known["id"]) not in posted:
                    counts["review"] += 1
                    continue
                if ref not in unresolved:
                    counts["duplicate"] += 1
                continue
        try:
            fact = facts.ozon_fbs(api, ref) if ozon else facts.wb_fbs(api, ref, status)
            if ozon and status is not None and fact is not None:
                check(fact.cancelled == (status == "cancelled"))
            if fact is None:
                result = "pending"
            elif fact.accepted is not None and fact.accepted < api.start:
                # The same cutoff applies to direct legacy lookups and discovery.
                # Already recorded facts can still be reconciled from stored evidence.
                if known and known["state"] not in ("sent", "cancelled"):
                    review(api.account, known["id"])
                    counts["review"] += 1
                continue
            else:
                attempted.add(ref)
                result = import_fbs(api.account, fact)
        except INVALID:
            attempted.add(ref)
            if known:
                review(api.account, known["id"])
            result = "review"
        counts[result] += 1
    return counts


def discover_fbo(api, reserved, earliest):
    account = api.account
    candidates = {}
    if account.market == "Ozon":
        for ref, order in facts.ozon_supplies(api).items():
            if (
                ref in reserved
                or (order.get("order_tags") or {}).get("seller_warehouse_id")
                != account.warehouse
            ):
                continue
            if (
                order.get("state_updated_date")
                and facts.stamp(order["state_updated_date"]) < earliest
            ):
                continue
            fact = facts.ozon_fbo(api, ref, order)
            if fact and fact.accepted:
                check(
                    isinstance(fact.destination, str)
                    and fact.destination
                    and fact.declared
                )
                candidates[ref] = fact
    else:
        # The independent package register identifies URUSOV, the WB destination does not.
        for ref, manifest in account.fbw.items():
            if ref in reserved:
                continue
            fact = facts.wb_fbo(api, ref, manifest.job)
            if fact and fact.accepted:
                check(isinstance(fact.destination, str) and fact.destination)
                candidates[ref] = fact
    if account.import_from:
        boundary = facts.stamp(account.import_from)
        candidates = {
            ref: fact for ref, fact in candidates.items() if fact.accepted >= boundary
        }
    return link_supplies(account, candidates)


def sync(account):
    api = Reader(account)
    verify_account(api)
    with transaction(False) as db:
        w = assigned(db, account)
        local = [
            j
            for j in w.of("job").values()
            if j["market"] == account.market
            and j["shop"] == account.user
            and not j.get("parentJob")
        ]
        existing = {}
        for j in local:
            if j["mode"] == "fbs" and (
                j["state"] != "cancelled" or j["ref"] not in existing
            ):
                existing[j["ref"]] = j
        receipts = [
            r
            for r in w.of("receipt").values()
            if r["mode"] == "fbs"
            and r.get("shop") == w.me
            and r["market"] == account.market
            and r["seller"] == account.seller
            and r["warehouse"] == account.warehouse
        ]
        posted = {(r["reference"], r["posted"]) for r in receipts if r["posted"]}
        unresolved = {r["reference"]: r["id"] for r in receipts if r.get("issues")}
        reserved = {
            j.get("externalRef", j["ref"])
            for j in local
            if j["mode"] == "fbo" and (not j.get("internal") or j.get("externalRef"))
        }
        pending = [
            j["at"]
            for j in local
            if j.get("internal")
            and not j.get("externalRef")
            and j["state"] not in ("sent", "cancelled")
        ]
        jobs = [
            (j["id"], j["ref"])
            for j in local
            if j["mode"] == "fbo"
            and not j.get("internal")
            and j["state"] not in ("sent", "cancelled")
        ]
    counts = Counter()
    attempted = set()
    try:
        counts.update(discover_fbs(api, existing, attempted, unresolved, posted))
    except INVALID:
        counts["review"] += 1
    if pending:
        try:
            counts.update(discover_fbo(api, reserved, min(pending)))
        except INVALID:
            counts["review"] += 1
    for key, ref in jobs:
        try:
            fact = (
                facts.ozon_fbo(api, ref)
                if account.market == "Ozon"
                else facts.wb_fbo(api, ref, key)
            )
            result = (
                "pending"
                if fact is None
                else record_fact(account, key, "fbo", ref, fact)
            )
        except INVALID:
            review(account, key)
            result = "review"
        counts[result] += 1
    for ref, key in unresolved.items():
        if ref not in attempted:
            counts[retry_fbs(account, key)] += 1
    return counts


def main():
    try:
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "account"
        account = Account.model_validate(
            json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)
        )
        check(account.import_from)
        counts = sync(account)
    except Exception:
        sys.exit("Сверка приостановлена. Проверь подключение и лимиты площадки.")
    print(json.dumps(counts, sort_keys=True))
    if counts["review"] or counts["partial"]:
        sys.exit("Есть неполные или противоречивые данные. Нужна сверка.")


if __name__ == "__main__":
    main()
