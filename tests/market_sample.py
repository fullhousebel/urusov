"""Synthetic response usable without SQLite, the web server or sync workers."""

from datetime import datetime, timezone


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
