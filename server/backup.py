"""Encrypted online snapshots. The secret key belongs on a separate recovery host."""

import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import migrations
from .core import connect, database, uid


def checked(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        migrations.validate(db, legacy=True, full=True)
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchall()
            or db.execute("SELECT COUNT(*) FROM users WHERE role='lead'").fetchone()[0]
            != 1
        ):
            raise ValueError("Проверка базы не пройдена")


def backup(folder, recipient, *, public_key=None):
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", recipient):
        raise ValueError("Нужен проверенный полный отпечаток ключа")
    if not folder.is_dir() or not folder.is_absolute():
        raise ValueError("Нужен каталог для копий")
    name = (
        datetime.now(timezone.utc).strftime("urusov-%Y%m%dT%H%M%SZ-") + uid() + ".gpg"
    )
    with tempfile.TemporaryDirectory(dir=database().parent) as tmp:
        gpg = ["gpg", "--no-options", "--batch", "--quiet"]
        if public_key is not None:
            home = Path(tmp) / "gnupg"
            home.mkdir(mode=0o700)
            gpg.extend(["--homedir", str(home), "--no-autostart"])
            info = subprocess.run(
                [*gpg, "--with-colons", "--show-keys", str(public_key)],
                capture_output=True,
                check=True,
            )
            rows = [line.split(b":") for line in info.stdout.splitlines()]
            primary = [line for line in rows if line[0] in (b"pub", b"sec")]
            fprs = [line[9] for line in rows if line[0] == b"fpr"]
            if (
                len(primary) != 1
                or primary[0][0] != b"pub"
                or not fprs
                or fprs[0] != recipient.upper().encode()
            ):
                raise ValueError("Нужен проверенный открытый ключ")
            subprocess.run(
                [*gpg, "--import", str(public_key)], capture_output=True, check=True
            )
        path = Path(tmp) / "snapshot"
        with (
            closing(connect(snapshot=True)) as source,
            closing(sqlite3.connect(path)) as dst,
        ):
            source.backup(dst, pages=256)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.execute("DELETE FROM sessions")
            dst.execute("DELETE FROM failures")
            dst.commit()
        checked(path)
        with tempfile.TemporaryDirectory(dir=folder) as encrypted:
            cipher = Path(encrypted) / name
            subprocess.run(
                [
                    *gpg,
                    "--trust-model",
                    "always",
                    "--encrypt",
                    "--recipient",
                    recipient,
                    "--output",
                    str(cipher),
                    str(path),
                ],
                capture_output=True,
                check=True,
            )
            cipher.rename(folder / name)
    return folder / name


def restore(cipher, dest):
    if dest.exists() or not dest.is_absolute():
        raise ValueError("Восстановление только в новый файл")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "restored"
        subprocess.run(
            [
                "gpg",
                "--no-options",
                "--batch",
                "--output",
                str(path),
                "--decrypt",
                str(cipher.resolve()),
            ],
            capture_output=True,
            check=True,
        )
        checked(path)
        os.chmod(path, 0o600)
        os.link(path, dest)


def main(args):
    os.umask(0o077)
    if len(args) == 3 and args[0] == "restore":
        restore(Path(args[1]), Path(args[2]))
    else:
        from .archive import run

        run(args)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        # Never pass provider responses, subprocess arguments or credentials to journald.
        sys.exit("Ошибка резервирования. Проверь этап, доступ, объём и целостность.")
