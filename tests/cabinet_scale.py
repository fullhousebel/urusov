"""Optional reproducible read benchmark. Only temporary SQLite and synthetic API fixtures."""

import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from math import ceil
from statistics import median
from time import perf_counter

from server import core, views
from tests.test_market_sync import AFTER, MarketCase


def populate(case, count):
    case.discovery()
    case.sync()
    with core.transaction() as db:
        w = core.Work(db, case.lead)
        original = next(iter(w.of("job").values()))
        position = w.get("position", original["lines"][0]["position"])
        batch = w.get("batch", position["batch"])
        receipt = next(iter(w.of("receipt").values()))
        for i in range(1, count):
            p, j, b, r = deepcopy((position, original, batch, receipt))
            p["id"] = p["lot"] = b["lines"][0]["lot"] = core.uid()
            b["id"] = p["batch"] = core.uid()
            j["lines"][0].update(position=p["id"], lot=p["lot"])
            j["id"] = r["job"] = r["posted"] = core.uid()
            j["ref"] = r["reference"] = f"synthetic-{i}"
            r["id"] = core.uid()
            j["sent"] = r["accepted"] = AFTER - (i % 90) * 86400
            records = dict(position=p, batch=b, job=j, receipt=r)
            if i % 3 == 0:
                records["allocation"] = dict(
                    id=core.uid(), position=p["id"], market="Ozon", listed=1, held=2
                )
            db.executemany(
                "INSERT INTO records VALUES (?,?,?)",
                [(v["id"], k, core.dump(v)) for k, v in records.items()],
            )


def measure(n, who, screen, workers):
    def read(_):
        start = perf_counter()
        with core.transaction(False) as db:
            w = core.Work(db, who, AFTER + 600)
            result = (
                views.snapshot(w, screen=screen, market="Ozon")
                if screen
                else views.snapshot(w)
            )
            size = len(core.dump(result).encode())
        return (perf_counter() - start) * 1000, size

    read(0)
    with ThreadPoolExecutor(workers) as pool:
        samples, sizes = zip(*pool.map(read, range(20)))
    assert len(set(sizes)) == 1
    print(
        n,
        screen or "full",
        workers,
        round(median(samples), 1),
        round(sorted(samples)[ceil(len(samples) * 0.95) - 1], 1),
        sizes[0],
        flush=True,
    )


def main():
    if "URUSOV_DB" in os.environ:
        raise SystemExit("Run in a clean environment")
    print("rows view readers median_ms p95_ms bytes")
    for n in (100, 500, 1000, 2000):
        case = MarketCase()
        try:
            case.setUp()
            populate(case, n)
            for view in ["", "home", "hub"] if hasattr(views, "SCREENS") else [""]:
                measure(n, case.lead, view, 1)
                if n == 2000 and view != "hub":
                    measure(n, case.lead, view, 4)
        finally:
            case.doCleanups()


if __name__ == "__main__":
    main()
