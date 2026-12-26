"""Two service identities. The snapshotter cannot read S3 credentials and
the uploader receives only ciphertext. An update requires its own challenge."""

import hashlib
import json
import os
import secrets
import smtplib
import stat
import tempfile
from pathlib import Path

from . import s3store
from .backup import backup
from .core import init, transaction

OUTBOX = Path("/var/lib/urusov-outbox")
STATE = Path("/var/lib/urusov-s3")
REQUEST = Path("/run/urusov-backup-request")
LIVE_DB = "/var/lib/urusov/warehouse.sqlite3"


def credential(name):
    return Path(os.environ["CREDENTIALS_DIRECTORY"]) / name


def atomic(path, data, mode=0o600):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        f = Path(tmp) / "state"
        f.write_text(json.dumps(data, sort_keys=True) + "\n")
        f.chmod(mode)
        f.replace(path)


def stage(folder, request, public_key):
    # Read the challenge BEFORE opening SQLite. A nightly snapshot started
    # before the stop can never confirm the next deployment.
    challenge = request.read_text().strip() if request.exists() else "daily"
    recipient = os.environ["URUSOV_RECIPIENT"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        cipher = backup(Path(tmp), recipient, public_key=public_key)
        with cipher.open("rb") as stream:
            size, sha = s3store.digest(stream)
        cipher.chmod(0o640)
        cipher.replace(folder / "snapshot.gpg")
        atomic(
            folder / "snapshot.json",
            dict(size=size, sha256=sha, challenge=challenge, recipient=recipient),
            0o640,
        )


def notify(reason):
    # Local mail alias. No remote URL, SMTP token, path or exception in the message.
    text = {
        "error": "Backup or release check failed. Check units and the last verified receipt.",
        "limit": "Backup storage threshold reached. Review capacity and verified copies.",
        "test": "Check delivery of the URUSOV backup alert.",
    }[reason]
    with smtplib.SMTP("127.0.0.1", 25, timeout=20) as mail:
        mail.sendmail(
            "urusov@localhost",
            ["urusov-alerts@localhost"],
            "To: urusov-alerts@localhost\r\nSubject: URUSOV backup "
            + reason
            + "\r\n\r\n"
            + text
            + "\r\n",
        )


def publish(folder, state, client, config, limit, trial=False):
    if limit <= 0:
        raise ValueError("capacity")
    path = folder / "snapshot.gpg"
    info = json.loads((folder / "snapshot.json").read_text())
    if (
        not stat.S_ISREG(path.lstat().st_mode)
        or info["recipient"] != os.environ["URUSOV_RECIPIENT"]
    ):
        raise ValueError("wrong snapshot")
    receipt = s3store.upload(client, config, path, (info["size"], info["sha256"]))
    if trial:
        print("Trial: private GET and conditional PUT checks", flush=True)
        s3store.check_trial(client, config, path, receipt)
    receipt.update(
        trial=trial, recipient=info["recipient"], challenge=info["challenge"]
    )
    atomic(state / (receipt["name"] + ".json"), receipt)
    atomic(state / ("trial.json" if trial else "last.json"), receipt)
    print(
        "S3 verified: objects=%d bytes=%d uploaded=%d"
        % (receipt["objects"], receipt["bytes"], receipt["size"]),
        flush=True,
    )
    if receipt["bytes"] >= limit:
        print("Storage threshold reached", flush=True)
        notify("limit")
    return receipt


def trial(state, client, config, limit, public_key):
    from .accounts import bootstrap

    # Only a synthetic owner with an unrecoverable random password.
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        folder = Path(tmp)
        previous = os.environ.get("URUSOV_DB")
        try:
            os.environ["URUSOV_DB"] = str(folder / "trial.sqlite3")
            init()
            with transaction() as db:
                bootstrap(db, "recovery-check", secrets.token_urlsafe(32))
                db.execute("INSERT INTO records VALUES('recovery-check','probe','{}')")
            stage(folder, folder / "no-request", public_key)
            return publish(folder, state, client, config, limit, trial=True)
        finally:
            if previous is None:
                os.environ.pop("URUSOV_DB", None)
            else:
                os.environ["URUSOV_DB"] = previous


def check_approval():
    """Only operator-approved config and recipient may receive a live backup."""
    expected = "".join(
        hashlib.sha256(credential(label).read_bytes()).hexdigest() + "  " + name + "\n"
        for label, name in (("settings", "backup.env"), ("recipient", "recipient.asc"))
    )
    if not secrets.compare_digest(
        expected.encode(), credential("approval").read_bytes()
    ):
        raise ValueError("destination needs a new recovery drill")


def run(args):
    if args == ["stage"]:
        if os.environ["URUSOV_DB"] != LIVE_DB:
            raise ValueError("database path")
        print("SQLite / GPG", flush=True)
        stage(OUTBOX, REQUEST, credential("recipient"))
        return
    if args in (["alert"], ["test-alert"]):
        notify("error" if args == ["alert"] else "test")
        return
    config = s3store.settings()
    if len(args) == 4 and args[0] in ("download", "download-name"):
        # Separate read-only credentials on the recovery workstation.
        client = s3store.connect_s3(config, Path(args[1]))
        receipt = (
            json.loads(Path(args[2]).read_text())
            if args[0] == "download"
            else s3store.from_name(args[2])
        )
        s3store.download(client, config, receipt, Path(args[3]))
        return
    if args not in (["upload"], ["trial"]):
        raise ValueError("command")
    if args == ["upload"]:
        check_approval()
    client = s3store.connect_s3(config, credential("s3"))
    limit = int(os.environ["URUSOV_WARN_BYTES"])
    if args == ["trial"]:
        trial(STATE, client, config, limit, credential("recipient"))
    else:
        print("S3 PUT / GET / LIST", flush=True)
        publish(OUTBOX, STATE, client, config, limit)
