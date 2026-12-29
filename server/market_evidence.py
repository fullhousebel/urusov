"""Offline comparison of an independent warehouse register with sanitized replies."""

import json
import os
import sys
from collections import Counter, deque
from typing import Literal

from pydantic import Field

from . import market_facts as facts
from .acceptance import validate_units
from .accounts import Market
from .core import Count, Qty, check
from .market_access import stamp, unique_pairs
from .market_coverage import WINDOW
from .market_sync import INVALID, Manifest, Strict
from .shop_names import seller_id


class Act(Strict):
    accepted: str | None
    cancelled: bool
    quantities: dict[str, Count]
    declared: dict[str, Qty] = {}
    boxes: list[str] = []


class Reply(Strict):
    route: str
    supply: int | None = None
    body: dict | list


class Sample(Strict):
    seller: str
    warehouse: int = Field(gt=0)
    lookup: str
    replies: list[Reply] = Field(min_length=1, max_length=105)


class Register(Strict):
    market: Market
    mode: Literal["fbs", "fbo"]
    seller: str
    warehouse: int = Field(gt=0)
    as_of: str
    acts: dict[str, Act] = Field(min_length=1, max_length=100)
    fbw: dict[str, Manifest] = {}
    samples: list[Sample] = Field(min_length=1, max_length=100)


class Replay:
    """Supply only ordered local replies. No HTTP fallback or credentials."""

    def __init__(self, register, sample):
        check(
            (register.seller, register.warehouse) == (sample.seller, sample.warehouse)
        )
        self.account = register
        self.end = stamp(register.as_of)
        self.start = self.end - WINDOW
        self.orders = None
        self.replies = deque(sample.replies)

    def take(self, route, supply=None):
        check(self.replies)
        reply = self.replies.popleft()
        check((reply.route, reply.supply) == (route, supply))
        return reply.body

    def ozon(self, path, **body):
        return self.take(path)

    def wb(self, route, sid=None, **params):
        return self.take(route, sid)

    def read(self, ref):
        if self.account.market == "Ozon":
            if self.account.mode == "fbs":
                fact = facts.ozon_fbs(self, ref)
            else:
                fact = facts.ozon_fbo(self, ref)
        elif self.account.mode == "fbs":
            fact = facts.wb_fbs(self, ref)
        else:
            fact = facts.wb_fbo(self, ref, self.account.fbw[ref].job)
        check(not self.replies and fact is not None)
        if fact.accepted is not None and self.account.mode == "fbs":
            validate_units(fact)
        return fact


def compare(register):
    """Match by receipt (not by totals). Identical retries count once."""
    check(seller_id(register.market, register.seller) == register.seller)
    check(stamp(register.as_of) > 0)
    check(
        not register.fbw or (register.market, register.mode) == ("Wildberries", "fbo")
    )
    seen, lookups, boxes = {}, {}, set()
    issues = Counter()
    matched = cancelled_before = repeats = 0
    for sample in register.samples:
        try:
            fact = Replay(register, sample).read(sample.lookup)
            ref = fact.reference
            if lookups.setdefault(sample.lookup, ref) != ref:
                issues["changed"] += 1
                continue
            if ref in seen:
                if seen[ref] == (sample.lookup, fact):
                    repeats += 1
                else:
                    issues["changed"] += 1
                continue
            seen[ref] = (sample.lookup, fact)
            if boxes.intersection(fact.boxes):
                issues["shared_box"] += 1
            boxes.update(fact.boxes)
            act = register.acts.get(ref)
            if act is None:
                issues["unexpected"] += 1
                continue
            expected = stamp(act.accepted) if act.accepted is not None else None
            checks = {
                "time": expected == fact.accepted,
                "cancel": fact.cancelled == act.cancelled,
                "units": sorted(fact.quantities) == sorted(act.quantities.items()),
                "declared": sorted(fact.declared) == sorted(act.declared.items()),
                "boxes": sorted(fact.boxes) == sorted(act.boxes),
            }
            issues.update(key for key, ok in checks.items() if not ok)
            if all(checks.values()):
                if expected is None:
                    cancelled_before += 1
                else:
                    matched += 1
        except INVALID:
            issues["unproven"] += 1
    missing = (register.acts.keys() | register.fbw.keys()) - seen.keys()
    if missing:
        issues["missing"] = len(missing)
    return dict(
        matched=matched,
        cancelled_before=cancelled_before,
        repeats=repeats,
        issues=dict(issues),
    )


def main():
    try:
        check(
            len(sys.argv) == 1
            and not {"URUSOV_DB", "CREDENTIALS_DIRECTORY"}.intersection(os.environ)
        )
        raw = sys.stdin.buffer.read(4_194_305)
        check(len(raw) <= 4_194_304)
        report = compare(
            Register.model_validate(json.loads(raw, object_pairs_hook=unique_pairs))
        )
    except Exception:
        sys.exit("Проверка остановлена. Проверь изоляцию и формат выборки.")
    print(json.dumps(report, sort_keys=True))
    if report["issues"] or not report["matched"]:
        sys.exit("Недостаточно совпадений с актами склада.")


if __name__ == "__main__":
    main()
