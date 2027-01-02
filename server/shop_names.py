"""Server-only, read-only seller profile lookup. Never a browser action."""

import json
import os
import re
import sys
import time
from pathlib import Path

from .core import (
    TRADERS,
    Problem,
    audit,
    check,
    conflict,
    dump,
    require,
    transaction,
)
from .market_access import (
    PROFILE,
    ROLES,
    ozon_methods,
    seller_id,
    unique_pairs,
    wb_restrict,
)
from .market_reader import check_token, read_profile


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


def connected(user, market, expected, *, read_only_token):
    """Call from the approved connector after establishing the seller's identity."""
    identity = seller_id(market, expected)
    check_token(read_only_token)

    def assigned(db):
        row = db.execute(
            "SELECT shops,role,enabled,profile FROM users WHERE id=?", (user,)
        ).fetchone()
        require(row and row["enabled"] and row["role"] in TRADERS)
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
        return shops, json.loads(row["profile"])

    with transaction(False) as db:
        assigned(db)
    if market == "Ozon":
        permissions = read_profile(market, identity, read_only_token, roles=True)
        ozon_methods(permissions, {PROFILE}, {ROLES, PROFILE})
    else:
        wb_restrict(read_only_token, identity)
    profile = read_profile(market, identity, read_only_token)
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
        shops, previous = assigned(db)
        synced = set(previous.get("apiMarkets", []))
        if shops[market] != name.strip() or market not in synced:
            previous["apiMarkets"] = sorted(synced | {market})
            shops[market] = name.strip()
            db.execute(
                "UPDATE users SET shops=?,profile=? WHERE id=?",
                (dump(shops), dump(previous), user),
            )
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
