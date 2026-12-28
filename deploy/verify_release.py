"""Read-only proof of a release check. Install from a separately reviewed tree."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPO = "fullhousebel/urusov"
WORKFLOW = ".github/workflows/release-checks.yml"
BRANCH = "release/published"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get(path):
    req = Request(
        f"https://api.github.com/repos/{REPO}/actions/{path}",
        headers={
            "User-Agent": "urusov-release-verifier",
            "Accept": "application/vnd.github+json",
        },
    )
    with build_opener(NoRedirect).open(req, timeout=12) as result:
        if result.status != 200:
            raise ValueError("unavailable GitHub evidence")
        return json.loads(result.read(2_000_000))


def passed(entry):
    return entry["status"] == "completed" and entry["conclusion"] == "success"


def verify(sha, request=get):
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("invalid SHA")
    query = urlencode(dict(event="push", branch=BRANCH, head_sha=sha, per_page=100))
    data = request("runs?" + query)
    runs = [r for r in data["workflow_runs"] if r["path"] == WORKFLOW]
    if data["total_count"] != len(data["workflow_runs"]) or not runs:
        raise ValueError("missing or incomplete run history")
    # Never fall back to an older passing attempt when a newer one failed.
    run = max(runs, key=lambda r: r["id"])
    age = datetime.now(timezone.utc) - datetime.fromisoformat(
        run["run_started_at"].replace("Z", "+00:00")
    )
    if not (
        run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO
        and run["head_sha"] == sha
        and run["head_branch"] == BRANCH
        and run["event"] == "push"
        and passed(run)
        and timedelta(0) <= age <= timedelta(days=1)
    ):
        raise ValueError("stale or unsuccessful run")
    ident, attempt = run["id"], run["run_attempt"]
    jobs = request(f"runs/{ident}/attempts/{attempt}/jobs")
    if jobs["total_count"] != 1:
        raise ValueError("unexpected job list")
    (job,) = jobs["jobs"]
    if not (
        job["run_id"] == ident
        and job["head_sha"] == sha
        and job["name"] == "URUSOV isolated release"
        and passed(job)
        and any(
            s["name"] == "Verify all five suites" and passed(s) for s in job["steps"]
        )
    ):
        raise ValueError("missing successful verification step")
    return ident, attempt


if __name__ == "__main__":
    try:
        run_id, number = verify(sys.argv[1])
    except Exception:
        sys.exit("No fresh successful release check for this SHA. Update blocked.")
    print(f"GitHub Actions verified {sys.argv[1]} run={run_id} attempt={number}")
