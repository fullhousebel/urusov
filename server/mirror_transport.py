"""Offline administrator transport. Neither GPG home belongs to the web service."""

import re
import subprocess
from pathlib import Path

from .contracts import check, require

CONFIG = Path("/etc/urusov-mirror/transfer")
PREFIX = b"URUSOV-mirror-v1:"


def fingerprint(name):
    value = (CONFIG / name).read_text().strip().upper()
    check(re.fullmatch(r"[A-F0-9]{40}", value))
    return value


def gpg(raw, *args):
    return subprocess.run(
        [
            "gpg",
            "--no-options",
            "--homedir",
            str(CONFIG / "keys"),
            "--batch",
            "--quiet",
            "--no-auto-key-retrieve",
            "--disable-dirmngr",
            "--status-fd=2",
            *args,
        ],
        input=raw,
        capture_output=True,
        check=True,
        timeout=90,
        env={"PATH": "/usr/bin:/bin", "LANG": "C"},
    )


def seal(purpose, raw):
    signer = fingerprint("sender")
    receiver = fingerprint("receiver")
    require(signer != receiver)
    return gpg(
        PREFIX + purpose + b"\n" + raw,
        "--trust-model",
        "always",
        "--local-user",
        signer + "!",
        "--recipient",
        receiver + "!",
        "--compress-algo",
        "none",
        "--sign",
        "--encrypt",
    ).stdout


def unseal(purpose, cipher, limit):
    header = PREFIX + purpose + b"\n"
    result = gpg(cipher, "--max-output", str(limit + len(header)), "--decrypt")
    events = [
        line.split()[1:]
        for line in result.stderr.splitlines()
        if line.startswith(b"[GNUPG:] ")
    ]
    require(
        [e[1] for e in events if e[0] == b"VALIDSIG"]
        == [fingerprint("sender").encode()]
    )
    require(
        [e[1] for e in events if e[0] == b"DECRYPTION_KEY"]
        == [fingerprint("receiver").encode()]
    )
    require(
        sum(e[0] == b"DECRYPTION_OKAY" for e in events) == 1
        and sum(e[0] == b"PLAINTEXT" for e in events) == 1
        and result.stdout.startswith(header)
    )
    return result.stdout[len(header) :]
