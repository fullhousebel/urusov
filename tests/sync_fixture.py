"""Loopback tests only. No marketplace connection."""

import base64
import json
import secrets
import time
from datetime import datetime, timezone
from unittest.mock import patch

from server import market_channels, market_sync
from server.acceptance import Fact, record_fact
from server.core import Work, conflict, transaction
from server.shop_names import bind
from server.stock import item, verify_lots


def wb_token(sid, mask=1 << 30, **changes):
    """Unsigned test data. Only the simulator can accept this credential."""
    data = dict(sid=sid, s=mask, exp=int(time.time()) + 600, t=False)
    data.update(changes)
    body = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return f"fixture.{body}.invalid"


def legacy_order(lead, shop, position, qty, ref="123", market="Ozon", now=None):
    """Seed a historical reservation directly. Production has no FBS creation command."""
    with transaction() as db:
        w = Work(db, lead, now)
        conflict(
            not any(
                j["ref"] == ref
                and j["market"] == market
                and j["shop"] == shop
                and j["mode"] == "fbs"
                for j in w.of("job").values()
            )
        )
        p = w.get("position", position)
        a = next(
            a
            for a in w.of("allocation").values()
            if a["position"] == position and a["market"] == market
        )
        assert p["holder"] == shop and a["listed"] >= qty
        a["listed"] -= qty
        a.pop("reported", None)
        a.pop("status", None)
        key = w.new(
            "job",
            shop=shop,
            market=market,
            mode="fbs",
            ref=ref,
            destination=None,
            state="ordered",
            history=[],
            cancellation=False,
            lines=[
                dict(
                    position=position,
                    qty=qty,
                    fromHeld=0,
                    owner=p["owner"],
                    lot=p["lot"],
                    returned=0,
                    **item(p),
                )
            ],
        )
        verify_lots(w)
        w.save("shipment", key, None, None)
        return key


def pending_fbs(state):
    return [s for s in state["shipments"] if s["mode"] == "fbs" and not s["posted"]]


def simulated_channels():
    return patch.object(
        market_channels,
        "VERIFIED_CHANNELS",
        frozenset((m, k) for m in ("Ozon", "Wildberries") for k in ("fbs", "fbo")),
    )


def enable_fixture(account):
    with simulated_channels():
        for mode in market_channels.MODES:
            scope = market_channels.scope_for(account, mode)
            with transaction(False) as db:
                row = market_channels.source(Work(db, account.user), scope)
            if row is None:
                market_channels.switch(
                    market_channels.Switch(**scope, enabled=True, epoch=0)
                )
    return account


def setup(job, seller="123456"):
    with transaction() as db:
        bind(db, job["shop"], job["market"], seller)
    return enable_fixture(
        market_sync.Account(
            user=job["shop"],
            market=job["market"],
            seller=seller,
            warehouse=777,
            token=secrets.token_urlsafe(24),
            products={
                str(i): {k: line[k] for k in ("sku", "model", "size")}
                for i, line in enumerate(job["lines"], 1)
            },
        )
    )


def accept_job(key, now=None):
    with transaction(False) as db:
        job = json.loads(
            db.execute(
                "SELECT data FROM records WHERE kind='job' AND id=?", (key,)
            ).fetchone()[0]
        )
    fact = Fact(
        job["ref"],
        now or int(time.time()),
        tuple((str(i), x["qty"]) for i, x in enumerate(job["lines"], 1)),
        (key,) if job["mode"] == "fbo" else (),
    )
    return record_fact(setup(job), key, job["mode"], job["ref"], fact)


def ozon_item(ref, qty, actual):
    return dict(
        result=dict(
            posting_number=ref,
            status="delivering",
            integration_type_flow="ozon",
            delivery_method=dict(warehouse_id=777),
            products=[dict(sku=1, quantity=qty)],
            fact_delivery_date=datetime.fromtimestamp(actual, timezone.utc).isoformat(),
        )
    )


def mock_browser_sync(*, empty=False):
    with transaction(False) as db:
        assert not db.execute("SELECT 1 FROM records WHERE kind='job'").fetchone()
        position = json.loads(
            db.execute("SELECT data FROM records WHERE kind='position'").fetchone()[0]
        )
    account = setup(dict(shop=position["holder"], market="Ozon", lines=[position]))
    account.mode = "fbs"
    account.import_from = datetime.fromtimestamp(
        int(time.time()) - 32 * 86400, timezone.utc
    ).isoformat()
    answer = ozon_item("100-20-1", 6, int(time.time()))

    def read(host, path, body):
        assert host == "api-seller.ozon.ru"
        if path == "/v1/roles":
            return {
                "roles": [{"methods": ["/v3/posting/fbs/get", "/v4/posting/fbs/list"]}]
            }
        if path == "/v4/posting/fbs/list":
            assert body["filter"]["warehouse_ids"] == ["777"]
            return dict(has_next=False, postings=[] if empty else [answer["result"]])
        assert path == "/v3/posting/fbs/get" and body == {"posting_number": "100-20-1"}
        return answer

    with (
        simulated_channels(),
        patch.object(market_sync.Reader, "_request", side_effect=read),
    ):
        if empty:
            assert market_sync.sync(account) == {}
            return
        assert market_sync.sync(account) == {"accepted": 1}
        assert market_sync.sync(account) == {"duplicate": 1}


def ozon_supply():
    return {
        "/v3/supply-order/get": {
            "orders": [
                dict(
                    order_id=123,
                    state="COMPLETED",
                    order_tags=dict(seller_warehouse_id=777),
                    supplies=[dict(supply_id=90, state="COMPLETED")],
                )
            ]
        },
        "/v1/supply-order/act/product/get": dict(
            supply_id=90,
            supply_acts=[
                dict(
                    act_id=42,
                    type="ACCEPTANCE",
                    unidentified_quantity=0,
                    items=[
                        dict(
                            sku_info=dict(sku=1),
                            fact_quantity=6,
                            declared_quantity=10,
                        )
                    ],
                )
            ],
        ),
        "/v1/cargoes/supplies/get": dict(
            supplies_cargoes=[
                dict(
                    supply_id=90,
                    cargoes_without_transport_cargoes=[dict(cargo_id=88)],
                )
            ]
        ),
        "/v2/cargoes/get": dict(
            supplies=[
                dict(
                    supply_id=90,
                    cargoes=[
                        dict(
                            cargo_id=88,
                            type="BOX",
                            tracking_info=dict(
                                status="PROCESSED",
                                type="ACTUAL_ARRIVAL",
                                arrival_at=dict(date="2026-01-01T00:00:00+03:00"),
                            ),
                        )
                    ],
                )
            ]
        ),
    }


def wb_supply():
    return {
        "/api/v1/supplies/123": dict(
            statusID=5,
            boxTypeID=1,
            actualWarehouseID=3,
            actualWarehouseName="Склад",
            quantity=10,
            factDate="2025-12-31T20:59:59Z",
            acceptedQuantity=10,
        ),
        "/api/v1/supplies/123/goods?limit=1000&offset=0": [
            dict(barcode="1", acceptedQuantity=10, quantity=10)
        ],
        "/api/v1/supplies/123/package": [
            dict(packageId=44, quantity=10, barcodes=[dict(barcode="1", quantity=10)])
        ],
    }
