"""GitHub and service-manager responses are simulated. No live deployment."""

import json
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from ci.check_release import recovery_summary
from deploy.verify_release import BRANCH, REPO, WORKFLOW, verify

SHA = "a" * 40


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        success = dict(status="completed", conclusion="success")
        self.run_info = dict(
            id=21,
            path=WORKFLOW,
            head_sha=SHA,
            event="push",
            head_branch=BRANCH,
            run_attempt=2,
            run_started_at=datetime.now(timezone.utc).isoformat(),
            repository=dict(full_name=REPO),
            head_repository=dict(full_name=REPO),
            **success,
        )
        self.job = dict(
            run_id=21,
            name="URUSOV isolated release",
            head_sha=SHA,
            steps=[dict(name="Verify all five suites", **success)],
            **success,
        )

    def check_run(self, *runs):
        request = Mock(
            side_effect=[
                dict(total_count=len(runs), workflow_runs=list(runs)),
                dict(total_count=1, jobs=[self.job]),
            ]
        )
        result = verify(SHA, request)
        request.assert_called_with("runs/21/attempts/2/jobs")
        return result

    def test_exact_attempt_only(self):
        self.assertEqual(self.check_run(self.run_info), (21, 2))
        with self.assertRaises(ValueError):
            self.check_run()
        stale = datetime.now(timezone.utc) - timedelta(hours=25)
        for changes in [
            dict(head_sha="b" * 40),
            dict(head_branch="feature/other"),
            dict(event="pull_request"),
            dict(head_repository=dict(full_name="another/repo")),
            dict(run_started_at=stale.isoformat()),
            dict(conclusion="failure"),
            dict(conclusion="cancelled"),
            dict(status="in_progress"),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.check_run(self.run_info, dict(self.run_info, id=22, **changes))

    def test_skipped_step_rejected(self):
        self.job["steps"][0]["conclusion"] = "skipped"
        with self.assertRaises(ValueError):
            self.check_run(self.run_info)

    def test_failure_stops_before_service_or_backup(self):
        script = (
            Path(__file__).parents[1] / "deploy/regcloud-sync-install.sh"
        ).read_text()
        start = script.index("runuser -u urusov-check -- /usr/bin/python3 -I")
        for path in (
            "market_access.py",
            "contracts.py",
            "market_contracts.py",
            "market_reader.py",
            "requirements-probe.txt",
            "tests/requirements.txt",
        ):
            self.assertIn(path, script[:start])
        stop = script.index("systemctl stop urusov.service")
        self.assertLess(start, stop)
        self.assertIn('urusov-verify-release "$target"', script[start:stop])
        # Only the pre-stop gate runs. Stub every external command.
        code = (
            """
set -euo pipefail
target=abc repo=fake ref=test
runuser() { return 1; }
git() { echo abc; }
"""
            + script[start:stop]
            + "echo reached-stop"
        )
        result = subprocess.run(["bash", "-c", code], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"reached-stop", result.stdout)


class RecoveryReport(unittest.TestCase):
    def test_isolated_results_and_limits(self):
        row = dict(
            restore_ms=1200,
            snapshot_age_s=3,
            lost_actions=0,
            fallback_age_s=6,
            fallback_gap=1,
        )

        def report(**changes):
            return "RECOVERY " + json.dumps(dict(row, **changes))

        self.assertIn("not set", recovery_summary([report()]))
        self.assertIn("within", recovery_summary([report()], 1200, 6))
        for lines in (
            [],
            [report(), report()],
            [report(fallback_gap=0)],
            [report(lost_actions=1)],
            [report(restore_ms=True)],
            [report(extra="private")],
        ):
            with self.assertRaises(SystemExit):
                recovery_summary(lines)
        for limits in [(1199, None), (None, 5), (None, -1)]:
            with self.assertRaises(SystemExit):
                recovery_summary([report()], *limits)
