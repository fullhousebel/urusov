"""Fixed, read-only API transport. No database or application configuration."""

import http.client
import json
import os
import re
import time
from urllib.parse import urlencode

from .contracts import Problem, check, require
from .market_access import (
    OZON_FBO,
    OZON_FBS,
    OZON_READ,
    PROFILE,
    ROLES,
    ozon_methods,
    seller_id,
    stamp,
    unique_pairs,
    wb_restrict,
)
from .market_contracts import WINDOW, positive

OZON = "api-seller.ozon.ru"
WB_PROFILE = "common-api.wildberries.ru"
WB_ORDERS = "marketplace-api.wildberries.ru"
WB_SUPPLIES = "supplies-api.wildberries.ru"
SELLER_INFO = "/api/v1/seller-info"


class Unavailable(Exception):
    pass


TRANSPORT = (Unavailable, OSError, http.client.HTTPException)


def check_token(token):
    check(
        isinstance(token, str)
        and token.isascii()
        and token.isprintable()
        and token.strip()
    )


def _allowed(host, path, body, methods):
    """The profile reader cannot use order routes, or vice versa."""
    if methods is None:
        return (host == OZON and path in (ROLES, PROFILE) and body == {}) or (
            host == WB_PROFILE and path == SELLER_INFO and body is None
        )
    if host == OZON:
        return body is not None and path in methods and path in OZON_READ
    route = path.partition("?")[0]
    if host == WB_ORDERS:
        return "orders" in methods and (
            (body is None and route == "/api/v3/orders")
            or (body is not None and path == "/api/v3/orders/status")
        )
    return (
        host == WB_SUPPLIES
        and "supplies" in methods
        and body is None
        and re.fullmatch(r"/api/v1/supplies/[1-9][0-9]{0,18}(/goods|/package)?", route)
    )


def _json(market, identity, token, host, path, body, methods):
    require("SSLKEYLOGFILE" not in os.environ)
    require(seller_id(market, identity) == identity)
    require(
        (market == "Ozon") == (host == OZON) and _allowed(host, path, body, methods)
    )
    check_token(token)
    profile = methods is None
    timeout, limit = (8, 65536) if profile else (15, 4_194_304)
    headers = (
        {"Client-Id": identity, "Api-Key": token}
        if host == OZON
        else {"Authorization": token}
    )
    if body is not None:
        headers["Content-Type"] = "application/json"
    # http.client does not follow redirects or read proxy environment variables.
    try:
        conn = http.client.HTTPSConnection(host, timeout=timeout)
        try:
            conn.set_debuglevel(0)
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
                raise Unavailable(
                    "rate_limit"
                    if response.status == 429
                    else "server_error"
                    if 500 <= response.status < 600
                    else "transport"
                )
            raw = response.read(limit + 1)
            check(len(raw) <= limit)
            return json.loads(raw, object_pairs_hook=unique_pairs)
        finally:
            conn.close()
    except (OSError, http.client.HTTPException):
        raise Unavailable("transport") from None
    except (ValueError, RecursionError):
        raise Problem("Некорректный ответ площадки", 422) from None


def read_profile(market, identity, token, *, roles=False):
    if market == "Ozon":
        host, path, body = OZON, ROLES if roles else PROFILE, {}
    else:
        require(market == "Wildberries" and not roles)
        host, path, body = WB_PROFILE, SELLER_INFO, None
    try:
        return _json(market, identity, token, host, path, body, None)
    except TRANSPORT + (Problem,):
        raise Problem("Не удалось получить профиль продавца", 502) from None


class Reader:
    def __init__(self, account):
        self.account = account
        self.methods = {ROLES} if account.market == "Ozon" else set()
        self.orders = None
        self.end = int(time.time())
        self.start = self.end - WINDOW
        if account.import_from:
            self.start = max(self.start, stamp(account.import_from))
            check(self.start <= self.end)
        self.next_call = 0

    def _request(self, host, path, body=None):
        require(self.methods is not None)
        time.sleep(max(0, self.next_call - time.monotonic()))
        self.next_call = time.monotonic() + (2.1 if host == WB_SUPPLIES else 1.1)
        return _json(
            self.account.market,
            self.account.seller,
            self.account.token.get_secret_value(),
            host,
            path,
            body,
            self.methods,
        )

    def ozon(self, path, **body):
        require(
            self.account.market == "Ozon" and path in self.methods and path in OZON_READ
        )
        return self._request(OZON, path, body)

    def wb(self, route, sid=None, **params):
        require(self.account.market == "Wildberries")
        if route == "status":
            return self._request(WB_ORDERS, "/api/v3/orders/status", params)
        if route == "orders":
            return self._request(WB_ORDERS, "/api/v3/orders?" + urlencode(params))
        suffix = {"goods": "/goods", "package": "/package", "supply": ""}[route]
        path = "/api/v1/supplies/" + str(positive(sid)) + suffix
        if params:
            path += "?" + urlencode(params)
        return self._request(WB_SUPPLIES, path)


def verify_reader(api, *, allowed=OZON_READ):
    account = api.account
    api.methods = {ROLES} if account.market == "Ozon" else set()
    token = account.token.get_secret_value()
    check_token(token)
    require(seller_id(account.market, account.seller) == account.seller)
    if account.market == "Ozon":
        mode = getattr(account, "mode", None)
        required = OZON_FBO if mode == "fbo" else OZON_FBS
        if mode:
            allowed = allowed & (required | {ROLES})
        api.methods = ozon_methods(api.ozon(ROLES), required, allowed)
    else:
        supplies = account.mode != "fbs" and bool(account.fbw)
        orders = account.mode != "fbo"
        require(orders or supplies)
        wb_restrict(token, account.seller, orders=orders, supplies=supplies)
        profile = read_profile(account.market, account.seller, token)
        require(
            isinstance(profile, dict)
            and isinstance(profile.get("sid"), str)
            and profile["sid"].lower() == account.seller
        )
        api.methods = ({"orders"} if orders else set()) | (
            {"supplies"} if supplies else set()
        )
