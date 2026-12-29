"""Two service identities. The snapshotter cannot read S3 credentials and
the uploader receives only ciphertext. An update requires its own challenge."""

import hashlib
import json
import os
import secrets
import smtplib
import stat
import tempfile
import time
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
        started = int(time.time())
        cipher = backup(Path(tmp), recipient, public_key=public_key)
        with cipher.open("rb") as stream:
            size, sha = s3store.digest(stream)
        cipher.chmod(0o640)
        cipher.replace(folder / "snapshot.gpg")
        atomic(
            folder / "snapshot.json",
            dict(
                size=size,
                sha256=sha,
                challenge=challenge,
                recipient=recipient,
                started=started,
            ),
            0o640,
        )


def notify(reason, probe=None):
    # Local mail alias. No remote URL, SMTP token, path or exception in the message.
    text = {
        "error": "Backup or release check failed. Check units and the last verified receipt.",
        "limit": "Backup storage threshold reached. Review capacity and verified copies.",
        "probe": "Automated delivery check. No action required.",
        "test": "Check delivery of the URUSOV backup alert.",
    }[reason]
    with smtplib.SMTP("127.0.0.1", 25, timeout=20) as mail:
        mail.sendmail(
            "urusov@localhost",
            ["urusov-alerts@localhost"],
            "To: urusov-alerts@localhost\r\nSubject: URUSOV backup "
            + reason
            + (" " + probe if probe else "")
            + "\r\n\r\n"
            + text
            + "\r\n",
        )


def scope_id(config, recipient):
    return hashlib.sha256(
        json.dumps([config, recipient], sort_keys=True).encode()
    ).hexdigest()


def watch_status(state):
    # Only export a daily receipt and the last failure, never a deployment
    # challenge, paths, credentials, recipient or any SQLite data.
    def fields(file, keys):
        path = state / file
        if not path.exists():
            return None
        row = json.loads(path.read_bytes())
        if file == "daily.json" and (
            row["trial"] is not False or row["challenge"] != "daily"
        ):
            raise ValueError("not a daily backup")
        return {key: row[key] for key in keys}

    return dict(
        daily=fields("daily.json", ("name", "scope", "started", "verified", "probe")),
        failure=fields("failure.json", ("at", "probe")),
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
    daily = not trial and info["challenge"] == "daily"
    probe = (
        secrets.token_hex(12)
        if daily and os.getenv("URUSOV_WATCH_MAIL") == "1"
        else None
    )
    receipt.update(
        trial=trial,
        recipient=info["recipient"],
        challenge=info["challenge"],
        started=info["started"],
        verified=int(time.time()),
        probe=probe,
        scope=scope_id(config, info["recipient"]),
    )
    atomic(state / (receipt["name"] + ".json"), receipt)
    atomic(state / ("trial.json" if trial else "last.json"), receipt)
    if daily:
        atomic(state / "daily.json", receipt)
    print(
        "S3 verified: objects=%d bytes=%d uploaded=%d"
        % (receipt["objects"], receipt["bytes"], receipt["size"]),
        flush=True,
    )
    if receipt["bytes"] >= limit:
        print("Storage threshold reached", flush=True)
        notify("limit")
    if probe:
        notify("probe", probe)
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


def drill(receipt, cipher, dest, proof):
    """Off-host only. No approval or proof from a listing or a trial upload."""
    from .backup import restore

    record = json.loads(receipt.read_bytes())
    expected = s3store.from_name(cipher.name)
    if not expected.items() <= record.items() or record["trial"] is not False:
        raise ValueError("need a verified operational backup")
    if (
        proof.exists()
        or type(record["verified"]) is not int
        or record["verified"] > time.time()
    ):
        raise ValueError("drill evidence")
    with cipher.open("rb") as stream:
        if s3store.digest(stream) != (expected["size"], expected["sha256"]):
            raise ValueError("checksum")
    restore(cipher, dest)
    with proof.open("x") as out:
        json.dump(
            dict(
                name=cipher.name,
                scope=record["scope"],
                restored=True,
                at=int(time.time()),
            ),
            out,
        )


def run(args):
    if len(args) == 5 and args[0] == "drill":
        drill(*(Path(arg) for arg in args[1:]))
        return
    if args == ["watch-status"]:
        print(json.dumps(watch_status(STATE)))
        return
    if len(args) == 2 and args[0] == "alert":
        if args[1] in ("urusov-snapshot.service", "urusov-backup.service"):
            probe = secrets.token_hex(12)
            try:
                atomic(STATE / "failure.json", dict(at=int(time.time()), probe=probe))
            finally:
                notify("error", probe)
        else:
            notify("error")
        return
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
