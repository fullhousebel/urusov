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

from .core import connect, database, uid


def checked(path):
    with closing(sqlite3.connect(path)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchall()
            or db.execute("PRAGMA user_version").fetchone()[0] != 1
            or db.execute("SELECT COUNT(*) FROM users WHERE role='lead'").fetchone()[0]
            != 1
        ):
            raise ValueError("Проверка базы не пройдена")


def backup(folder, recipient):
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", recipient):
        raise ValueError("Нужен проверенный полный отпечаток ключа")
    if not folder.is_dir() or not folder.is_absolute():
        raise ValueError("Нужен каталог для копий")
    name = (
        datetime.now(timezone.utc).strftime("urusov-%Y%m%dT%H%M%SZ-") + uid() + ".gpg"
    )
    with tempfile.TemporaryDirectory(dir=database().parent) as tmp:
        path = Path(tmp) / "snapshot"
        with closing(connect()) as source, closing(sqlite3.connect(path)) as dst:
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
                    "gpg",
                    "--batch",
                    "--trust-model",
                    "always",
                    "--encrypt",
                    "--recipient",
                    recipient,
                    "--output",
                    str(cipher),
                    str(path),
                ],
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
                "--batch",
                "--output",
                str(path),
                "--decrypt",
                str(cipher.resolve()),
            ],
            check=True,
        )
        checked(path)
        os.chmod(path, 0o600)
        os.link(path, dest)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["save"]:
        print(
            backup(
                Path(os.environ["URUSOV_BACKUP_DIR"]), os.environ["URUSOV_RECIPIENT"]
            )
        )
    elif len(sys.argv) == 4 and sys.argv[1] == "restore":
        restore(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        sys.exit("python -m server.backup save | restore COPY NEW_DB")
