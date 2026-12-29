"""Local operator control. No web endpoint, tokens or automatic activation."""

import json
import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .accounts import Market
from .core import Id, Work, conflict, require, transaction
from .market_access import unique_pairs
from .shop_names import seller_id

# A pair can enter this reviewed list only after independent evidence and approval.
VERIFIED_CHANNELS = frozenset()
MODES = ("fbs", "fbo")


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    shop: Id
    market: Market
    seller: str
    warehouse: int = Field(gt=0)
    mode: Literal["fbs", "fbo"]
    enabled: bool
    epoch: int = Field(ge=0)


def scope_for(account, mode):
    return dict(
        shop=account.user,
        market=account.market,
        seller=account.seller,
        warehouse=account.warehouse,
        mode=mode,
    )


def source(w, scope):
    rows = [r for r in w.of("market_coverage").values() if r["scope"] == scope]
    require(len(rows) <= 1)
    return rows[0] if rows else None


def switch(change):
    scope = change.model_dump(exclude={"epoch", "enabled"})
    require(seller_id(change.market, change.seller) == change.seller)
    with transaction() as db:
        w = Work(db, change.shop)
        if change.enabled:
            require((change.market, change.mode) in VERIFIED_CHANNELS)
            w.shop(change.shop, change.market)
            require(
                db.execute(
                    "SELECT 1 FROM shop_bindings WHERE uid=? AND market=? AND seller=?",
                    (change.shop, change.market, change.seller),
                ).fetchone()
            )
        row = source(w, scope)
        conflict((row or {}).get("epoch", 0) == change.epoch)
        if row is None:
            require(change.enabled)
            key = w.new("market_coverage", scope=scope, problems={})
            row = w.get("market_coverage", key)
        if row.get("enabled", False) == change.enabled:
            return change.epoch
        row.update(
            enabled=change.enabled,
            epoch=change.epoch + 1,
            revision=row.get("revision", 0) + 1,
            switched=w.now,
            running=False,
            needsCheck=True,
        )
        w.details = dict(
            mode=change.mode,
            market=change.market,
            enabled=change.enabled,
            epoch=row["epoch"],
        )
        w.save("market_channel_admin", row["id"], None, None)
        return row["epoch"]


def main():
    try:
        require(len(sys.argv) == 1)
        raw = sys.stdin.buffer.read(4097)
        require(len(raw) <= 4096)
        change = Switch.model_validate(json.loads(raw, object_pairs_hook=unique_pairs))
        epoch = switch(change)
    except Exception:
        sys.exit("Канал не изменён. Проверь допуск, привязку и версию настройки.")
    print(json.dumps(dict(enabled=change.enabled, epoch=epoch)))


if __name__ == "__main__":
    main()
