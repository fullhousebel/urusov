"""Restrictions on credentials. No network, storage or self-issued permissions."""

import base64
import json
import re
import time
from datetime import datetime

from .contracts import MARKETS, check, require

ROLES = "/v1/roles"
PROFILE = "/v1/seller/info"
OZON_FBS = frozenset({"/v3/posting/fbs/get", "/v4/posting/fbs/list"})
OZON_FBO = frozenset(
    {
        "/v3/supply-order/list",
        "/v3/supply-order/get",
        "/v1/supply-order/act/product/get",
        "/v1/cargoes/supplies/get",
        "/v2/cargoes/get",
    }
)
OZON_READ = OZON_FBS | OZON_FBO | {ROLES}


def seller_id(market, value):
    check(market in MARKETS and isinstance(value, str))
    pattern = (
        r"[1-9][0-9]{0,19}"
        if market == "Ozon"
        else r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
    )
    check(re.fullmatch(pattern, value), "Проверь ID продавца " + market)
    return value.lower()


def stamp(value):
    check(
        isinstance(value, str)
        and re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-][0-9]{2}:[0-5][0-9])",
            value,
            re.ASCII,
        )
        and not value.endswith("-00:00")
    )
    return int(datetime.fromisoformat(value).timestamp())


def unique_pairs(items):
    result = {}
    for key, value in items:
        check(key not in result)
        result[key] = value
    return result


def ozon_methods(response, required, allowed):
    """The roles call may omit itself. Reject even unrelated extra read access."""
    require(isinstance(response, dict) and isinstance(response.get("roles"), list))
    methods = set()
    for role in response["roles"]:
        require(
            isinstance(role, dict)
            and isinstance(role.get("methods"), list)
            and role["methods"]
        )
        for method in role["methods"]:
            require(isinstance(method, str) and method in allowed)
            methods.add(method)
    require(required <= methods)
    if "expires_at" in response:
        require(stamp(response["expires_at"]) > time.time())
    return frozenset(methods)


def wb_restrict(token, seller, *, orders=False, supplies=False):
    """Negative filter only. WB must still authenticate this exact token and SID."""
    try:
        require(
            len(token) <= 8192
            and re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token)
        )
        payload = token.split(".")[1]
        data = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode(
                "utf8"
            ),
            object_pairs_hook=unique_pairs,
        )
        require(isinstance(data, dict) and data.get("t") is False)
        require(isinstance(data.get("sid"), str) and data["sid"].lower() == seller)
        require(type(data.get("exp")) is int and time.time() < data["exp"] <= 2**63 - 1)
        # Exact, zero-based candidate mask. Unknown rights are never ignored.
        mask = (1 << 30) | ((1 << 4) if orders else 0) | ((1 << 10) if supplies else 0)
        require(type(data.get("s")) is int and data["s"] == mask)
    except (ValueError, RecursionError):
        require(False)
