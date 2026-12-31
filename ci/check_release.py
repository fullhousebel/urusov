"""One exact revision, one disposable offline container per required suite."""

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = (
    "server/requirements.txt",
    "server/requirements-backup.txt",
    "server/requirements-probe.txt",
    "tests/requirements.txt",
)
SUITES = (
    ("Server", "unittest -v", 77),
    ("Migration", "tests.release_migration -v", 2),
    ("Desktop", "tests.browser", "Chromium OK"),
    ("Mobile", "tests.browser", "Chromium OK"),
    ("Roles and viewports", "tests.browser_audit", "Roles OK"),
)


# Only set these after approval. Backup-watch alert thresholds are not loss budgets.
RTO_MS = None
RPO_SECONDS = None


def recovery_summary(lines, rto=RTO_MS, rpo=RPO_SECONDS):
    reports = [s.removeprefix("RECOVERY ") for s in lines if s.startswith("RECOVERY ")]
    if len(reports) != 1:
        sys.exit("Missing or repeated disaster recovery report")
    row = json.loads(reports[0])
    if not (
        isinstance(row, dict)
        and set(row)
        == {
            "restore_ms",
            "snapshot_age_s",
            "lost_actions",
            "fallback_age_s",
            "fallback_gap",
        }
        and all(type(v) is int and 0 <= v <= 10**9 for v in row.values())
        and row["restore_ms"] > 0
        and row["lost_actions"] == 0
        and row["fallback_gap"] == 1
    ):
        sys.exit("Invalid disaster recovery report")
    summary = (
        f"recovery {row['restore_ms']} ms, snapshot age {row['snapshot_age_s']} s, "
        f"lost writes {row['lost_actions']}, fallback age {row['fallback_age_s']} s, "
        f"fallback gap {row['fallback_gap']} (quarantined)"
    )
    for name, value, limit in [
        ("RTO ms", row["restore_ms"], rto),
        ("RPO s", max(row["snapshot_age_s"], row["fallback_age_s"]), rpo),
    ]:
        if limit is None:
            summary += f", {name} not set"
        elif type(limit) is not int or limit < 0 or value > limit:
            sys.exit(f"{summary}, {name} limit missed or invalid")
        else:
            summary += f", {name} within {limit}"
    return summary


def git(*args, cwd=ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def snapshot(sha, src):
    if not re.fullmatch("[0-9a-f]{40}", sha) or git("rev-parse", "HEAD") != sha:
        sys.exit("Wrong checkout SHA")
    if (
        git("status", "--porcelain")
        or git("rev-parse", "--is-shallow-repository") != "false"
    ):
        sys.exit("A clean, full checkout is required")
    # Use the same immutable historical objects as the actual migration test.
    tree = ast.parse(git("show", sha + ":tests/release_migration.py"))
    revisions = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in ("BASE", "VISUAL", "PREVIOUS", "OLD_FBS")
    }
    if len(revisions) != 4 or not all(
        re.fullmatch("[0-9a-f]{40}", v) for v in revisions.values()
    ):
        sys.exit("Missing pinned migration revisions")
    # No inherited .git/config, ignored files, host database or credentials.
    git("init", "-q", str(src))
    git("fetch", "-q", "--no-tags", str(ROOT), sha, *revisions.values(), cwd=src)
    git("checkout", "-q", "--detach", sha, cwd=src)
    for rev in revisions.values():
        git("cat-file", "-e", rev + "^{commit}", cwd=src)
    return revisions


def build(src, tmp):
    context = tmp / "build"
    for path in REQUIREMENTS:
        (context / path).parent.mkdir(parents=True, exist_ok=True)
        if not (src / path).resolve().is_relative_to(src):
            sys.exit("Invalid requirements path")
        shutil.copyfile(src / path, context / path)
    result = tmp / "image"
    subprocess.run(
        [
            "docker",
            "build",
            "--secret",
            "id=ca,src=/etc/ssl/certs/ca-certificates.crt",
            "--iidfile",
            str(result),
            "-f",
            "-",
            str(context),
        ],
        input=(src / "ci/Dockerfile").read_bytes(),
        check=True,
    )
    return result.read_text().strip()


def run(image, src, name, command, expected):
    args = [
        "docker",
        "run",
        "--rm",
        "--init",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=10001:10001",
        "--shm-size=512m",
        "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=1g,mode=1777",
        "--mount",
        f"type=bind,src={src},dst=/src,readonly",
        image,
        "env",
        "-i",
        "PATH=/usr/local/bin:/usr/bin:/bin",
        "HOME=/tmp/home",
        "TMPDIR=/tmp",
        "GNUPGHOME=/tmp/gpg",
        "XDG_RUNTIME_DIR=/tmp/runtime",
        "LANG=C.UTF-8",
        "PYTHONDONTWRITEBYTECODE=1",
        "AWS_EC2_METADATA_DISABLED=true",
        "CHROMIUM=/usr/bin/chromium",
    ]
    if name == "Mobile":
        args.append("URUSOV_MOBILE_LEAD=1")
    args.extend(
        [
            "bash",
            "-ec",
            """
        umask 077
        mkdir -m 700 "$HOME" "$GNUPGHOME" "$XDG_RUNTIME_DIR"
        test "$(id -u)" = 10001
        for path in /var/lib/urusov /var/lib/urusov-s3 /etc/urusov /opt/urusov /var/run/docker.sock; do
          test ! -e "$path"
        done
        test -x "$CHROMIUM"
        python -c 'import sys; assert sys.version_info[:2] == (3, 12) and __debug__'
        if [ "$1" = unittest ]; then
          /opt/requirements/bin/python -B -c 'import server.web'
          /opt/requirements-backup/bin/python -B -c 'import server.archive, server.backup_watch, boto3'
          /opt/requirements-probe/bin/python -B -m unittest -q tests.test_ozon_probe >/dev/null 2>&1
        fi
        exec python -B -u -m "$@"
        """,
            "check",
            *command.split(),
        ]
    )
    print(f"Running {name}", flush=True)
    proc = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    lines = proc.stdout.splitlines()
    # Hide workflow commands and accidental sensitive fixture output.
    if proc.returncode:
        for line in lines:
            if re.fullmatch(r"(FAIL|ERROR): test_[a-zA-Z_0-9]+ [().a-zA-Z_0-9]+", line):
                print(line)
        sys.exit(f"{name} failed (exit {proc.returncode})")
    if isinstance(expected, int):
        match = re.search(r"^Ran (\d+) tests? in ", proc.stdout, re.M)
        if not match or int(match[1]) < expected or lines[-1] != "OK":
            sys.exit(f"{name} incomplete or tests skipped")
        result = f"{match[1]} tests"
        if command == "tests.release_migration -v":
            result += " · " + recovery_summary(lines)
        return result
    if expected not in lines:
        sys.exit(f"{name} did not finish")
    if command == "tests.browser_audit" and lines.count("Seller FBS 8 sizes OK") != 1:
        sys.exit("Incomplete viewport sweep")
    return expected


def main(sha):
    # Only the disposable checkout under the private temporary parent is shared with UID 10001.
    os.umask(0o022)
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        src = tmp / "code"
        revisions = snapshot(sha, src)
        image = build(src, tmp)
        summary = [
            "## URUSOV · " + sha,
            "",
            "Image " + image,
            "",
            "Migration sources " + ", ".join(revisions.values()),
            "",
        ]
        for path in (*REQUIREMENTS, "server/schema.sql", "ci/Dockerfile"):
            summary.append(
                f"- {path} — {hashlib.sha256((src / path).read_bytes()).hexdigest()}"
            )
        base = subprocess.check_output(
            ["git", "show", revisions["BASE"] + ":server/schema.sql"], cwd=src
        )
        summary.append("- Source schema — " + hashlib.sha256(base).hexdigest())
        for suite in SUITES:
            result = run(image, src, *suite)
            print(f"{suite[0]} passed · {result}", flush=True)
            summary.append(f"- {suite[0]} · {result}")
        summary.append(
            "\nValid for 24 hours from the start of this GitHub run attempt."
        )
        print("\n".join(summary))
        if "GITHUB_STEP_SUMMARY" in os.environ:
            Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(
                "\n".join(summary) + "\n"
            )


if __name__ == "__main__":
    main(sys.argv[1])
