"""Server-only, read-only seller profile lookup. Never a browser action."""

import http.client
import json
import os
import re
import sys
import time
from pathlib import Path

from .core import (
    MARKETS,
    TRADERS,
    Problem,
    audit,
    check,
    conflict,
    dump,
    require,
    transaction,
)
from .market_access import PROFILE, ROLES, ozon_methods, unique_pairs, wb_restrict


def seller_id(market, value):
    check(market in MARKETS and isinstance(value, str))
    pattern = (
        r"[1-9][0-9]{0,19}"
        if market == "Ozon"
        else r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
    )
    check(re.fullmatch(pattern, value), "Проверь ID продавца " + market)
    return value.lower()


def bind(db, user, market, expected):
    identity = seller_id(market, expected)
    row = db.execute(
        "SELECT seller FROM shop_bindings WHERE uid=? AND market=?", (user, market)
    ).fetchone()
    if row:
        conflict(row["seller"] == identity, "К кабинету привязан другой магазин")
        return
    conflict(
        not db.execute(
            "SELECT 1 FROM shop_bindings WHERE market=? AND seller=?",
            (market, identity),
        ).fetchone(),
        "Магазин уже привязан к другому кабинету",
    )
    db.execute("INSERT INTO shop_bindings VALUES(?,?,?)", (user, market, identity))


def _read(market, identity, token, *, roles=False):
    require("SSLKEYLOGFILE" not in os.environ)
    # Fixed destinations only, verified TLS, no redirection or logging of responses.
    if market == "Ozon":
        host, method, path = "api-seller.ozon.ru", "POST", ROLES if roles else PROFILE
        headers = {
            "Client-Id": identity,
            "Api-Key": token,
            "Content-Type": "application/json",
        }
    else:
        host, method, path = "common-api.wildberries.ru", "GET", "/api/v1/seller-info"
        headers = {"Authorization": token}
    connection = http.client.HTTPSConnection(host, timeout=8)
    try:
        connection.request(
            method, path, body=b"{}" if method == "POST" else None, headers=headers
        )
        response = connection.getresponse()
        if response.status == 200:
            payload = response.read(65537)
            if len(payload) <= 65536:
                return json.loads(payload, object_pairs_hook=unique_pairs)
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    raise Problem("Не удалось получить профиль продавца", 502)


def connected(user, market, expected, *, read_only_token):
    """Call from the approved connector after establishing the seller's identity."""
    identity = seller_id(market, expected)
    check(
        isinstance(read_only_token, str)
        and read_only_token.isascii()
        and read_only_token.isprintable()
        and read_only_token.strip()
    )

    def assigned(db):
        row = db.execute(
            "SELECT shops,role,enabled,temporary FROM users WHERE id=?", (user,)
        ).fetchone()
        require(
            row and row["enabled"] and not row["temporary"] and row["role"] in TRADERS
        )
        shops = json.loads(row["shops"])
        require(market in shops)
        link = db.execute(
            "SELECT seller FROM shop_bindings WHERE uid=? AND market=?", (user, market)
        ).fetchone()
        require(link and link["seller"] == identity)
        require(
            not db.execute(
                "SELECT 1 FROM shop_bindings WHERE market=? AND seller=? AND uid<>?",
                (market, identity, user),
            ).fetchone(),
            "Магазин уже привязан к другому кабинету",
        )
        return shops

    with transaction(False) as db:
        assigned(db)
    if market == "Ozon":
        permissions = _read(market, identity, read_only_token, roles=True)
        ozon_methods(permissions, {PROFILE}, {ROLES, PROFILE})
    else:
        wb_restrict(read_only_token, identity)
    profile = _read(market, identity, read_only_token)
    check(isinstance(profile, dict))
    if market == "Ozon":
        # The profile is descriptive. Only an existing Client-Id binding can be
        # refreshed. Never create an identity from the company's display name.
        company = profile.get("company")
        check(isinstance(company, dict) and "seller" not in profile)
        name = company.get("name")
    else:
        require(
            isinstance(profile.get("sid"), str) and profile["sid"].lower() == identity,
            "Площадка вернула другой магазин",
        )
        name = profile.get("tradeMark") or profile.get("name")
    check(
        isinstance(name, str)
        and read_only_token not in name
        and name.isprintable()
        and 1 <= len(name.strip()) <= 160,
        "Нет названия магазина",
    )
    with transaction() as db:
        shops = assigned(db)
        if shops[market] != name.strip():
            shops[market] = name.strip()
            db.execute("UPDATE users SET shops=? WHERE id=?", (dump(shops), user))
            audit(
                db, user, int(time.time()), "shop_name_synced", user, {"market": market}
            )


def after_connection():
    """Oneshot entry for a server connector using systemd LoadCredentialEncrypted."""
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    require(directory, "Нет защищённого подключения")
    try:
        payload = json.loads(
            (Path(directory) / "seller-connection").read_bytes(),
            object_pairs_hook=unique_pairs,
        )
    except (OSError, ValueError, RecursionError):
        raise Problem("Не удалось прочитать подключение") from None
    check(
        isinstance(payload, dict)
        and set(payload) == {"user", "market", "seller", "token"}
    )
    check(
        isinstance(payload["user"], str)
        and re.fullmatch(r"[a-f0-9]{24}", payload["user"])
    )
    connected(
        payload["user"],
        payload["market"],
        payload["seller"],
        read_only_token=payload["token"],
    )


if __name__ == "__main__":
    try:
        after_connection()
    except Problem as error:
        sys.exit(error.msg)
