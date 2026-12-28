"""Private progress of a read-only source. A coverage boundary is never a sale date."""

from .core import Work, require, transaction

DAY = 86400
WINDOW = 28 * DAY
RECHECK = 25


def assigned(db, account):
    w = Work(db, account.user)
    w.shop(account.user, account.market)
    require(
        db.execute(
            "SELECT 1 FROM shop_bindings WHERE uid=? AND market=? AND seller=?",
            (account.user, account.market, account.seller),
        ).fetchone()
    )
    return w


def source_problem(w, receipt):
    job = w.of("job").get(receipt.get("job"), {})
    ref = (
        receipt["reference"]
        if receipt["mode"] == "fbs"
        else job.get("externalRef", job.get("ref"))
    )
    for source in w.of("market_coverage").values():
        scope = source["scope"]
        if (
            scope["shop"] == receipt.get("shop", job.get("shop"))
            and scope["warehouse"] == receipt.get("warehouse", scope["warehouse"])
            and all(scope[k] == receipt[k] for k in ("market", "seller", "mode"))
        ):
            return source["problems"].get(ref)
    return None


class Coverage:
    def __init__(self, account, mode, start, end):
        self.account = account
        self.scope = dict(
            shop=account.user,
            market=account.market,
            seller=account.seller,
            warehouse=account.warehouse,
            mode=mode,
        )
        with transaction(False) as db:
            self.old = self.find(assigned(db, account)) or {}
        self.end = end
        self.since = start if account.import_from else self.old.get("since", start)
        self.through = (
            self.old.get("through") if self.old.get("since") == self.since else None
        )
        self.problems = self.old.get("problems", {}).copy()
        self.cursor = self.old.get("cursor", "")
        self.until = end
        self.retry_list = self.old.get("retryList", False)
        self.reason = None

    def find(self, w):
        return next(
            (r for r in w.of("market_coverage").values() if r["scope"] == self.scope),
            None,
        )

    def windows(self):
        """One bounded catch-up window plus the rolling window, overlap at least a day."""
        recent = max(self.since, self.end - WINDOW)
        first = max(self.since, (self.through or self.since) - DAY)
        if first < recent and (self.through is None or self.through < recent + DAY):
            stop = min(first + WINDOW, self.end)
            yield first, stop
            if stop < recent:
                self.until = stop
            if stop == self.end:
                return
        yield recent, self.end

    def rotate(self, refs):
        ordered = sorted(refs)
        batch = (
            [r for r in ordered if r > self.cursor]
            + [r for r in ordered if r <= self.cursor]
        )[:RECHECK]
        if batch:
            self.cursor = batch[-1]
        return batch

    def save(self):
        """Compare revisions under the write lock. A stale pass cannot erase a gap."""
        with transaction() as db:
            w = assigned(db, self.account)
            row = self.find(w)
            if (row or {}).get("revision", 0) != self.old.get("revision", 0):
                return False
            if row is None:
                key = w.new("market_coverage", scope=self.scope)
                row = w.get("market_coverage", key)
            reason = self.reason or ("detail" if self.problems else None)
            if not reason:
                self.through = max(self.through or 0, self.until)
                if self.through < self.end:
                    reason = "backlog"
            gaps = []
            if reason:
                gaps.append(
                    dict(start=self.through or self.since, end=self.end, reason=reason)
                )
            row.update(
                revision=self.old.get("revision", 0) + 1,
                since=self.since,
                through=self.through,
                checked=self.end,
                gaps=gaps,
                problems=self.problems,
                # Interrupted detail batches must resume at the previous cursor.
                cursor=self.old.get("cursor", "") if self.reason else self.cursor,
                retryList=self.retry_list,
            )
            w.save("market_coverage", row["id"], None, None)
            return True
