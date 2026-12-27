"""One isolated Ozon read. No DB, job processing, credentials in argv or raw output."""

import json
import os
import sys
from collections import Counter
from pathlib import Path

from pydantic import Field, SecretStr

from . import market_facts as facts
from .acceptance import validate_units
from .core import check, when
from .market_sync import INVALID, Reader, Strict, unique_pairs, verify_reader


class Probe(Strict):
    seller: str
    token: SecretStr
    warehouse: int = Field(gt=0)
    market: str = Field(default="Ozon", pattern="^Ozon$")
    import_from: str = Field(min_length=1)


def inspect(config):
    api = Reader(config)
    check(0 < api.end - facts.stamp(config.import_from) <= 28 * 86400)
    verify_reader(api)
    check({"/v4/posting/fbs/list", "/v3/posting/fbs/get"} <= api.methods)
    postings = facts.ozon_postings(api)
    # This is a bounded compatibility check, not a bulk historical export.
    check(len(postings) <= 100)
    days, totals = Counter(), Counter()
    for ref, status in postings.items():
        try:
            fact = facts.ozon_fbs(api, ref)
            check(fact is not None and fact.cancelled == (status == "cancelled"))
            if fact.accepted is None:
                totals["cancelled_before"] += 1
                continue
            check(api.start <= fact.accepted <= api.end)
            validate_units(fact)
            days[str(when(fact.accepted).date())] += sum(q for _, q in fact.quantities)
            totals["accepted"] += 1
            if fact.cancelled:
                totals["cancelled_after"] += 1
        except INVALID:
            totals["review"] += 1
    return dict(pairs_by_moscow_day=dict(days), counts=dict(totals))


def main():
    try:
        check(len(sys.argv) == 1 and "URUSOV_DB" not in os.environ)
        check("SSLKEYLOGFILE" not in os.environ)
        directory = Path(os.environ["CREDENTIALS_DIRECTORY"])
        check(directory.is_absolute())
        path = directory / "probe"
        check(not path.is_symlink() and path.is_file() and path.stat().st_size <= 8192)
        config = Probe.model_validate(
            json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)
        )
        result = inspect(config)
    except Exception:
        sys.exit("Проверка Ozon остановлена. Проверь права, окно дат и формат ответа.")
    print(json.dumps(result, sort_keys=True))
    if result["counts"].get("review") or not result["counts"].get("accepted"):
        sys.exit("Недостаточно подтверждённых данных для допуска.")


if __name__ == "__main__":
    main()
