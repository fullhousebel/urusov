"""Run only the gate with disposable files and a simulated service manager."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = p = Path(tmp.name)
        (p / "backup.env").write_text("destination")
        (p / "recipient.asc").write_text("public")
        marker = p / "backup-restore-verified"
        marker.write_bytes(
            subprocess.check_output(["sha256sum", "backup.env", "recipient.asc"], cwd=p)
        )
        marker.chmod(0o600)
        script = (DEPLOY / "regcloud-preupdate.sh").read_text()
        for before, after in [
            ("/etc/urusov", tmp.name),
            ("/run/urusov-backup-request", tmp.name + "/request"),
            ("/var/lib/urusov-s3/last.json", tmp.name + "/last.json"),
            ("runuser -u urusov-s3 -- ", ""),
            ("= 0:600", f"= {os.getuid()}:600"),
        ]:
            self.assertIn(before, script)
            script = script.replace(before, after)
        (p / "check").write_text(script)
        systemctl = p / "systemctl"
        systemctl.write_text("""#!/bin/bash
case $1 in
show) echo inactive;;
is-active) echo active;;
start)
    test "$2" = urusov-backup.service || exit 1
    test "$CASE" != failure || exit 1
    test "$CASE" != missing || exit 0
    challenge=$(cat request)
    if [[ $CASE = stale ]];then challenge=daily;fi
    if [[ $CASE = trial ]];then trial=true;else trial=false;fi
    echo '{"challenge":"'"$challenge"'","trial":'"$trial"',"size":22,"bytes":42,"objects":2,"name":"urusov-20261225T000000Z-0123456789abcdef01234567-22-0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef.gpg","sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}' > last.json;;
*) exit 1;;
esac
""")
        systemctl.chmod(0o700)

    def check(self, scenario):
        return subprocess.run(
            ["bash", "check"],
            env=dict(PATH=str(self.folder) + ":/usr/bin:/bin", CASE=scenario),
            cwd=self.folder,
            capture_output=True,
        ).returncode

    def test_only_new_receipt(self):
        self.assertEqual(self.check("fresh"), 0)
        for reason in ("missing", "stale", "trial", "failure"):
            self.assertNotEqual(self.check(reason), 0)
            self.assertFalse((self.folder / "request").exists())
        (self.folder / "backup.env").write_text("new destination")
        self.assertNotEqual(self.check("fresh"), 0)
        (self.folder / "backup-restore-verified").unlink()
        self.assertNotEqual(self.check("fresh"), 0)

    def test_auto_update_rollback(self):
        # Exercise the actual embedded release shell up to the link swap. Only
        # shell stubs are allowed to stop/start services or switch a release.
        embedded = (
            (DEPLOY / "regcloud-sync-install.sh")
            .read_text()
            .split("<<'SYNC'\n", 1)[1]
            .split("\nSYNC\n", 1)[0]
        )
        gate = embedded[
            embedded.index("systemctl stop urusov.service") : embedded.index(
                "systemctl start urusov.service\nfor n in"
            )
        ]
        gate = (
            gate.replace(
                "/etc/urusov/backup-restore-verified", "backup-restore-verified"
            )
            .replace("/usr/local/sbin/urusov-backup-before-update", "bash check")
            .replace("/opt/urusov/venv/bin/python", "count_users")
        )
        self.assertNotIn("mountpoint", gate)
        script = (
            """set -euo pipefail
old=old
new=new
systemctl() { echo "$1" >> calls; }
ln() { echo "$2" >> calls; }
mv() { :; }
count_users() { echo "$N"; }
"""
            + gate
        )
        for case, n, success in [
            ("failure", 1, False),
            ("stale", 1, False),
            ("fresh", 1, True),
            ("failure", 0, True),
        ]:
            calls = self.folder / "calls"
            calls.write_text("")
            r = subprocess.run(
                ["bash", "-c", script],
                env=dict(PATH=str(self.folder) + ":/usr/bin:/bin", CASE=case, N=str(n)),
                cwd=self.folder,
                capture_output=True,
            )
            self.assertEqual(r.returncode == 0, success)
            self.assertEqual(
                calls.read_text().splitlines(),
                ["stop", "new"] if success else ["stop", "old", "start"],
            )
