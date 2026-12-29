"""One scheduled pass for a single verified shop. No HTTP entry point."""

import http.client
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, SecretStr

from . import market_channels
from . import market_facts as facts
from .acceptance import (
    import_fbs,
    link_supplies,
    record_fact,
    retry_fbs,
    review,
)
from .accounts import Market
from .core import Id, Problem, Text, check, require, transaction
from .market_access import (
    OZON_FBO,
    OZON_FBS,
    OZON_READ,
    ROLES,
    ozon_methods,
    unique_pairs,
    wb_restrict,
)
from .market_coverage import WINDOW, Coverage, assigned
from .shop_names import _read, seller_id


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Product(Strict):
    model: Text
    sku: Text
    size: str = Field(max_length=60)


class FbsCorrection(Strict):
    """An approved revision in this shop's protected configuration."""

    revision: int = Field(gt=0)
    previous: Product
    corrected: Product
    effective_from: str
    decision: int = Field(gt=0)

    @property
    def start(self):
        return facts.stamp(self.effective_from)


class Manifest(Strict):
    job: Id | None = None
    destination: int = Field(gt=0)
    packages: list[int] = Field(min_length=1)


class Account(Strict):
    mode: Literal["fbs", "fbo"] | None = None
    _runs: dict = PrivateAttr(default_factory=dict)
    user: Id
    seller: str
    market: Market
    warehouse: int = Field(gt=0)
    token: SecretStr
    products: dict[str, Product] = Field(min_length=1)
    fbs_corrections: dict[str, FbsCorrection] = {}
    fbw: dict[str, Manifest] = {}
    box: Text | None = None
    import_from: str | None = None


class Unavailable(Exception):
    pass


class Reader:
    def __init__(self, account):
        self.account = account
        self.methods = {ROLES} if account.market == "Ozon" else set()
        self.orders = None
        self.end = int(time.time())
        self.start = self.end - WINDOW
        if account.import_from:
            self.start = max(self.start, facts.stamp(account.import_from))
            check(self.start <= self.end)
        self.next_call = 0

    def _request(self, host, path, body=None):
        require("SSLKEYLOGFILE" not in os.environ)
        token = self.account.token.get_secret_value()
        headers = {"Content-Type": "application/json"}
        if self.account.market == "Ozon":
            require(
                host == "api-seller.ozon.ru"
                and path in self.methods
                and path in OZON_READ
                and body is not None
            )
            headers.update({"Client-Id": self.account.seller, "Api-Key": token})
        else:
            route = path.partition("?")[0]
            if host == "marketplace-api.wildberries.ru":
                require(
                    "orders" in self.methods
                    and (
                        (body is None and route == "/api/v3/orders")
                        or (body is not None and path == "/api/v3/orders/status")
                    )
                )
            else:
                require(
                    "supplies" in self.methods
                    and host == "supplies-api.wildberries.ru"
                    and body is None
                    and re.fullmatch(
                        r"/api/v1/supplies/[1-9][0-9]{0,18}(/goods|/package)?", route
                    )
                )
            headers["Authorization"] = token
        time.sleep(max(0, self.next_call - time.monotonic()))
        self.next_call = time.monotonic() + (
            2.1 if host.startswith("supplies-") else 1.1
        )
        conn = http.client.HTTPSConnection(host, timeout=15)
        try:
            conn.request(
                "GET" if body is None else "POST",
                path,
                body=None if body is None else json.dumps(body).encode(),
                headers=headers,
            )
            response = conn.getresponse()
            if response.status in (400, 404, 422):
                check(False)
            if response.status != 200:
                raise Unavailable(
                    "rate_limit"
                    if response.status == 429
                    else "server_error"
                    if 500 <= response.status < 600
                    else "transport"
                )
            raw = response.read(4_194_305)
            check(len(raw) <= 4_194_304)
            return json.loads(raw, object_pairs_hook=unique_pairs)
        finally:
            conn.close()

    def ozon(self, path, **body):
        require(
            self.account.market == "Ozon" and path in self.methods and path in OZON_READ
        )
        return self._request("api-seller.ozon.ru", path, body)

    def wb(self, route, sid=None, **params):
        require(self.account.market == "Wildberries")
        if route == "status":
            return self._request(
                "marketplace-api.wildberries.ru", "/api/v3/orders/status", params
            )
        if route == "orders":
            return self._request(
                "marketplace-api.wildberries.ru", "/api/v3/orders?" + urlencode(params)
            )
        suffix = {"goods": "/goods", "package": "/package", "supply": ""}[route]
        path = "/api/v1/supplies/" + str(facts.positive(sid)) + suffix
        if params:
            path += "?" + urlencode(params)
        return self._request("supplies-api.wildberries.ru", path)


def verify_reader(api, *, allowed=OZON_READ):
    account = api.account
    api.methods = {ROLES} if account.market == "Ozon" else set()
    token = account.token.get_secret_value()
    check(token.isascii() and token.isprintable() and token.strip())
    require(seller_id(account.market, account.seller) == account.seller)
    if account.market == "Ozon":
        mode = getattr(account, "mode", None)
        required = OZON_FBO if mode == "fbo" else OZON_FBS
        if mode:
            allowed = allowed & (required | {ROLES})
        api.methods = ozon_methods(api.ozon(ROLES), required, allowed)
    else:
        supplies = account.mode != "fbs" and bool(account.fbw)
        orders = account.mode != "fbo"
        require(orders or supplies)
        wb_restrict(token, account.seller, orders=orders, supplies=supplies)
        profile = _read(account.market, account.seller, token)
        require(
            isinstance(profile, dict)
            and isinstance(profile.get("sid"), str)
            and profile["sid"].lower() == account.seller
        )
        api.methods = ({"orders"} if orders else set()) | (
            {"supplies"} if supplies else set()
        )


def verify_account(api):
    account = api.account
    with transaction(False) as db:
        assigned(db, account)
    verify_reader(api)
    check(
        len({(p.sku, p.model, p.size) for p in account.products.values()})
        == len(account.products)
    )
    for correction in account.fbs_corrections.values() if account.mode != "fbo" else ():
        check(correction.start > 0)
    for ref, manifest in account.fbw.items() if account.mode != "fbs" else ():
        facts.numeric_ref(ref)
        check(len(set(manifest.packages)) == len(manifest.packages))


INVALID = (
    Problem,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    AttributeError,
    RecursionError,
)


TRANSPORT = (Unavailable, OSError, http.client.HTTPException)


def transport_reason(error):
    return (
        str(error)
        if isinstance(error, Unavailable)
        and str(error) in ("rate_limit", "server_error")
        else "transport"
    )


def fbs_list(api, coverage):
    """Fully walk each window. Overlap is allowed only with matching evidence."""
    refs = {}
    api.orders = {}
    now = api.end
    try:
        for api.start, api.end in coverage.windows():
            if api.account.market == "Ozon":
                page = facts.ozon_postings(api)
            else:
                orders = facts.wb_orders(api)
                for ref, row in orders.items():
                    check(ref not in api.orders or api.orders[ref] == row)
                api.orders.update(orders)
                page = facts.wb_statuses(api, list(orders))
            for ref, status in page.items():
                check(ref not in refs or refs[ref] == status)
                refs[ref] = status
    finally:
        api.start, api.end = coverage.since, now
    return refs


def discover_fbs(api, existing, attempted, receipts, coverage):
    counts = Counter()
    ozon = api.account.market == "Ozon"
    refs = fbs_list(api, coverage)
    listed = set(refs)
    # Previously confirmed postings get a bounded rotating detail check, even
    # after they fall out of the list. New references and cancellations take priority.
    rotating = set(
        coverage.rotate(
            ref for ref, r in receipts.items() if ozon and r["accepted"] is not None
        )
    )
    for ref, job in existing.items():
        if (
            not job.get("discovered")
            and not job.get("cancelSeen")
            and (
                job["state"] != "sent"
                or (
                    job.get("source") == "api"
                    and job["sent"] >= max(coverage.since, api.end - WINDOW)
                )
            )
        ):
            refs.setdefault(ref, None)
    if ozon:
        for ref in sorted(rotating | coverage.problems.keys()):
            refs.setdefault(ref, None)
    elif missing := coverage.problems.keys() - refs.keys():
        counts["review"] += len(missing)

    for ref, status in refs.items():
        known = existing.get(ref)
        prior = receipts.get(ref)
        if known and known["state"] == "sent" and known.get("source") != "api":
            continue
        if (
            known
            and known.get("discovered")
            and (not prior or prior["posted"] != known["id"])
        ):
            coverage.problems[ref] = "identity"
            counts["review"] += 1
            continue
        if (
            ozon
            and prior
            and prior["accepted"] is not None
            and not prior.get("issues")
            and status != "cancelled"
            and known
            and known.get("discovered")
            and ref not in rotating
            and ref not in coverage.problems
        ):
            continue
        try:
            fact = facts.ozon_fbs(api, ref) if ozon else facts.wb_fbs(api, ref, status)
            if ozon and status is not None:
                check(fact is not None and fact.cancelled == (status == "cancelled"))
            if prior:
                check(fact is not None)
                if (
                    fact.accepted != prior["accepted"]
                    or sorted([s, n] for s, n in fact.quantities) != prior["quantities"]
                    or (prior.get("cancelSeen") and not fact.cancelled)
                ):
                    attempted.add(ref)
                    coverage.problems[ref] = "changed"
                    counts["review"] += 1
                    continue
            if fact is None:
                result = "pending"
            elif (
                not prior
                and fact.accepted is not None
                and fact.accepted < coverage.since
            ):
                if known and known["state"] not in ("sent", "cancelled"):
                    review(api.account, known["id"], "fbs")
                    counts["review"] += 1
                coverage.problems.pop(ref, None)
                continue
            else:
                attempted.add(ref)
                result = import_fbs(api.account, fact)
            coverage.problems.pop(ref, None)
            if (
                result == "duplicate"
                and known
                and (
                    known.get("cancelSeen")
                    or (ref not in listed and known.get("discovered"))
                )
            ):
                continue
        except TRANSPORT:
            coverage.problems.setdefault(ref, "transport")
            raise
        except INVALID:
            attempted.add(ref)
            coverage.problems[ref] = "invalid"
            if known:
                review(api.account, known["id"], "fbs")
            result = "review"
        counts[result] += 1
    return counts


def discover_fbo(api, reserved, coverage):
    """List completeness precedes grouping. A broken detail can only be isolated
    by a destination verified independently of the defective acceptance act."""
    account = api.account
    ozon = account.market == "Ozon"
    rows = facts.ozon_supplies(api) if ozon else account.fbw
    candidates, blocked = {}, set()
    counts = Counter()
    # Discovery always scans the whole source. A source may not silently lose a
    # previously unreadable detail merely because it vanished from the list.
    for ref in coverage.problems.keys() - rows.keys() - reserved:
        blocked.add(None)
        counts["review"] += 1
    identities = Counter()
    for ref, row in rows.items():
        if ref in reserved:
            continue
        destination = None
        try:
            if ozon:
                if (
                    facts.positive(row["order_tags"]["seller_warehouse_id"])
                    != account.warehouse
                ):
                    coverage.problems.pop(ref, None)
                    continue
                supply = facts.single(row["supplies"])
                sid = str(facts.positive(supply["supply_id"]))
                identities[sid] += 1
                name = supply["storage_warehouse"]["name"]
                check(isinstance(name, str) and name.strip())
                destination = name.strip().casefold()
                fact = facts.ozon_fbo(api, ref, row)
                check(fact and fact.accepted)
            else:
                sid = facts.numeric_ref(ref)
                info = api.wb("supply", sid)
                if info.get("actualWarehouseID") == row.destination:
                    name = info.get("actualWarehouseName")
                    if isinstance(name, str) and name.strip():
                        destination = name.strip().casefold()
                fact = facts.wb_fbo(api, ref, row.job, info)
                if not fact:
                    coverage.problems.pop(ref, None)
                    continue
                identities[ref] += 1
            check(destination and fact.declared and fact.accepted <= api.end)
            if account.import_from and fact.accepted < coverage.since:
                coverage.problems.pop(ref, None)
                continue
            declared = dict(fact.declared)
            check(
                len(declared) == len(fact.declared) == len(fact.quantities)
                and len(dict(fact.quantities)) == len(fact.quantities)
                and all(
                    s in account.products and 0 <= n <= declared[s] and declared[s] > 0
                    for s, n in fact.quantities
                )
            )
            candidates[ref] = fact
            coverage.problems.pop(ref, None)
        except INVALID:
            blocked.add(destination)
            coverage.problems[ref] = "invalid_supply"
            counts["review"] += 1
    boxes = Counter(box for fact in candidates.values() for box in fact.boxes)
    for ref, fact in candidates.items():
        if identities[fact.reference] > 1 or any(boxes[b] > 1 for b in fact.boxes):
            blocked.add(fact.destination.strip().casefold())
            coverage.problems[ref] = "shared_identity"
    counts.update(link_supplies(account, candidates, blocked, coverage.problems))
    return counts


def check_fbo(api, jobs, settled, coverage):
    """Legacy order lookup plus bounded rechecks of already recorded supply acts."""
    counts = Counter()
    refs = set(coverage.rotate(set(settled) - jobs.keys()))
    refs.update(coverage.problems.keys() & settled.keys())
    for ref in sorted(jobs.keys() | refs):
        key, local = jobs.get(ref) or settled[ref]
        try:
            fact = (
                facts.ozon_fbo(api, ref)
                if api.account.market == "Ozon"
                else facts.wb_fbo(
                    api, ref, api.account.fbw[ref].job if ref not in jobs else key
                )
            )
            if ref in settled:
                check(fact and fact.accepted)
            result = (
                "pending"
                if fact is None
                else record_fact(api.account, key, "fbo", local, fact)
            )
            coverage.problems.pop(ref, None)
            if ref not in jobs and result == "duplicate":
                continue
        except TRANSPORT:
            coverage.problems.setdefault(ref, "transport")
            raise
        except INVALID:
            coverage.problems[ref] = "changed" if ref in settled else "invalid_supply"
            if ref not in settled:
                review(api.account, key, "fbo")
            result = "review"
        counts[result] += 1
    return counts


def sync(account):
    modes = (account.mode,) if account.mode else market_channels.MODES
    require(
        all((account.market, m) in market_channels.VERIFIED_CHANNELS for m in modes)
    )
    account = account.model_copy(deep=True)
    account._runs.clear()
    api = Reader(account)
    start = facts.stamp(account.import_from) if account.import_from else api.start
    passes = {m: Coverage(account, m, start, api.end) for m in modes}
    fbs, fbo = passes.get("fbs"), passes.get("fbo")
    for progress in passes.values():
        progress.begin()
    try:
        verify_account(api)
    except TRANSPORT + INVALID as error:
        for progress in passes.values():
            progress.reason = (
                transport_reason(error) if isinstance(error, TRANSPORT) else "access"
            )
            progress.save()
        raise
    with transaction(False) as db:
        w = assigned(db, account)
        existing, reserved, jobs, settled, receipts = {}, set(), {}, {}, {}
        pending = fbo and fbo.old.get("retryList", False)
        for j in w.of("job").values():
            if (
                j["mode"] not in modes
                or j["market"] != account.market
                or j["shop"] != w.me
                or j.get("parentJob")
            ):
                continue
            if j["mode"] == "fbs":
                if j["state"] != "cancelled" or j["ref"] not in existing:
                    existing[j["ref"]] = j
                continue
            if j.get("internal") and not j.get("externalRef"):
                if j["state"] not in ("sent", "cancelled"):
                    pending = True
                continue
            ref = j.get("externalRef", j["ref"])
            reserved.add(ref)
            if not j.get("internal") and j["state"] not in ("sent", "cancelled"):
                jobs[ref] = (j["id"], j["ref"])
        for r in w.of("receipt").values():
            if (
                r["mode"] not in modes
                or r["market"] != account.market
                or r["seller"] != account.seller
                or r.get("warehouse", account.warehouse) != account.warehouse
            ):
                continue
            job = w.of("job").get(r.get("job"), {})
            if r.get("shop", job.get("shop")) != w.me:
                continue
            if r["mode"] == "fbs":
                receipts[r["reference"]] = r
            elif r["accepted"] and job:
                settled[job.get("externalRef", job["ref"])] = (job["id"], job["ref"])
    if fbo:
        fbo.retry_list = pending
    counts = Counter()
    attempted = set()
    if fbs:
        try:
            counts.update(discover_fbs(api, existing, attempted, receipts, fbs))
        except INVALID:
            fbs.reason = "incomplete_list"
            counts["review"] += 1
        except TRANSPORT as error:
            fbs.reason = transport_reason(error)
            fbs.save()
            if fbo:
                fbo.reason = "interrupted"
                fbo.save()
            raise
        if not fbs.save():
            counts["review"] += 1
        if fbs.until < api.end and account.import_from:
            counts["backlog"] += 1
    if fbo:
        # Without a marketplace read there is no evidence for a new boundary.
        if not (pending or jobs or settled):
            fbo.reason = "idle"
        try:
            if pending:
                counts.update(discover_fbo(api, reserved, fbo))
                fbo.retry_list = bool(fbo.problems.keys() - reserved)
            counts.update(check_fbo(api, jobs, settled, fbo))
        except INVALID:
            fbo.reason = "incomplete_list"
            counts["review"] += 1
        except TRANSPORT as error:
            fbo.reason = transport_reason(error)
            fbo.save()
            raise
        if not fbo.save():
            counts["review"] += 1
    for ref, r in receipts.items():
        if r.get("issues") and ref not in attempted and ref not in fbs.problems:
            counts[retry_fbs(account, r["id"])] += 1
    return counts


def main():
    try:
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "account"
        account = Account.model_validate(
            json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)
        )
        check(account.import_from)
        if (account.market, account.mode) not in market_channels.VERIFIED_CHANNELS:
            sys.exit(
                "Автоматическая сверка закрыта до проверки источника по актам склада."
            )
        counts = sync(account)
    except Exception:
        sys.exit("Сверка приостановлена. Проверь подключение и лимиты площадки.")
    print(json.dumps(counts, sort_keys=True))
    if counts["review"] or counts["partial"] or counts["backlog"]:
        sys.exit("Есть неполные или противоречивые данные. Нужна сверка.")


if __name__ == "__main__":
    main()
