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
        # Run the actual transition in a private filesystem. All OS operations
        # on services, proxy, Git and the production Python are stand-ins.
        script = (DEPLOY / "regcloud-sync-install.sh").read_text()
        gate = script[script.index("# The first v1") : script.index("\nSYNC\n")]
        self.assertNotIn("mountpoint", gate)
        for case, n, success, committed in [
            ("failure", 1, False, False),
            ("stale", 1, False, False),
            ("trial", 1, False, False),
            ("missing", 1, False, False),
            ("fresh", 1, True, True),
            ("failure", 0, True, True),
            ("timeout", 1, False, False),
            ("reload", 1, False, False),
            ("probe", 1, False, False),
            ("lost_ack", 1, False, True),
        ]:
            with (
                self.subTest(case=case, users=n),
                tempfile.TemporaryDirectory(dir=self.folder) as temp,
            ):
                root = Path(temp)
                for name in ("old", "new", "state"):
                    (root / name).mkdir()
                (root / "current").symlink_to("old")
                (root / "Caddyfile").write_text(
                    'respond /version.txt "' + "a" * 40 + '"\n'
                )
                local = (
                    gate.replace("/etc/caddy/", temp + "/")
                    .replace("/var/lib/urusov-release/", temp + "/state/")
                    .replace("/opt/urusov/venv/bin/python -I", "count_users")
                    .replace("/opt/urusov/", temp + "/")
                    .replace(
                        "/etc/urusov/backup-restore-verified",
                        str(self.folder / "backup-restore-verified"),
                    )
                    .replace(
                        "/usr/local/sbin/urusov-backup-before-update",
                        "(cd .. && bash check)",
                    )
                    .replace(
                        '[[ "${old##*/}" == "$current" && ! -L "$old" ]]',
                        'test -d "$old"',
                    )
                )
                prefix = """
set -eu -o pipefail
old=$PWD/old new=$PWD/new log=$PWD/calls marker=$PWD/held
current=$(printf 'a%.0s' {1..40}) target=$(printf 'b%.0s' {1..40})
git() { :; }
count_users() { test -f "$marker"; echo "$N"; }
caddy() { :; }
curl() { case "${*: -1}" in */api/state) echo 503;; */config) echo 404;; esac; return 0; }
systemctl() {
 echo "$*" >> "$log"
 case "$1" in
  list-units) echo "urusov-acceptance@only.timer loaded active";;
  reload) if [[ $CASE = reload && $(readlink current) = "$new" ]]; then return 1; fi;;
 esac
 return 0
}
runuser() {
 while [[ $1 != server.maintenance ]]; do shift; done
 shift
 echo "$*" >> "$log"
 case "$1" in
  freeze) test "$CASE" != timeout || return 1; touch "$marker"; printf '%064d' 0;;
  held) test -f "$marker";;
  open)
   test -f "$marker"
   if [[ $CASE = probe && $2 = "$target" ]]; then return 1; fi
   mv "$marker" "$marker.open"
   if [[ $CASE = lost_ack && $2 = "$target" ]]; then
    echo committed >> "$log"
    return 1
   fi;;
 esac
}
"""
                result = subprocess.run(
                    ["bash", "-c", prefix + local],
                    env=dict(
                        PATH=str(self.folder) + ":/usr/bin:/bin", CASE=case, N=str(n)
                    ),
                    cwd=root,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode == 0, success, result.stderr)
                calls = (root / "calls").read_text().splitlines()
                self.assertEqual(
                    (root / "current").resolve(), root / ("new" if committed else "old")
                )
                self.assertIn(
                    ("b" if committed else "a") * 40, (root / "Caddyfile").read_text()
                )
                if case == "timeout":
                    self.assertNotIn("stop urusov.service", calls)
                    continue
                self.assertIn("stop urusov-acceptance@only.timer", calls)
                self.assertIn("start urusov-acceptance@only.timer", calls)
                self.assertFalse((root / "held").exists())
                if case == "lost_ack":
                    self.assertEqual(calls[-2:], ["committed", "held " + "0" * 64])
                    self.assertTrue((root / "state/transition").exists())
                else:
                    self.assertFalse((root / "state/transition").exists())
