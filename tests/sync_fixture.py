"""Loopback tests only. No marketplace connection."""

import json
import secrets
import time
from datetime import datetime, timezone
from unittest.mock import patch

from server import market_sync
from server.acceptance import Fact, record_fact
from server.core import Work, conflict, transaction
from server.shop_names import bind
from server.stock import item, verify_lots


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


def setup(job, seller="123456"):
    with transaction() as db:
        bind(db, job["shop"], job["market"], seller)
    return market_sync.Account(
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


def mock_browser_sync():
    with transaction(False) as db:
        assert not db.execute("SELECT 1 FROM records WHERE kind='job'").fetchone()
        position = json.loads(
            db.execute("SELECT data FROM records WHERE kind='position'").fetchone()[0]
        )
    account = setup(dict(shop=position["holder"], market="Ozon", lines=[position]))
    answer = ozon_item("100-20-1", 6, int(time.time()))

    def read(host, path, body):
        assert host == "api-seller.ozon.ru"
        if path == "/v1/roles":
            return {
                "roles": [{"methods": ["/v3/posting/fbs/get", "/v4/posting/fbs/list"]}]
            }
        if path == "/v4/posting/fbs/list":
            assert body["filter"]["warehouse_ids"] == ["777"]
            return dict(has_next=False, postings=[answer["result"]])
        assert path == "/v3/posting/fbs/get" and body == {"posting_number": "100-20-1"}
        return answer

    with patch.object(market_sync.Reader, "_request", side_effect=read):
        assert market_sync.sync(account) == {"accepted": 1}
        assert market_sync.sync(account) == {"duplicate": 1}
