import os
import secrets
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from server.accounts import bootstrap, session
from server.backup import backup, restore
from server.core import init, transaction


class Backup(unittest.TestCase):
    def test_roundtrip(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, GNUPGHOME=tmp, URUSOV_DB=tmp + "/db"),
        ):
            init()
            with transaction() as db:
                bootstrap(db, "owner", secrets.token_urlsafe(16))
                user = db.execute("select id from users").fetchone()[0]
                session(db, user, 100)
                db.execute("insert into records values('test','batch','{}')")
                db.execute("insert into photos values('file','test',?)", (b"image",))
            subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--passphrase",
                    "",
                    "--quick-generate-key",
                    "Restore Test",
                    "rsa2048",
                    "encr",
                    "1d",
                ],
                check=True,
                capture_output=True,
            )
            listing = subprocess.check_output(
                ["gpg", "--batch", "--list-keys", "--with-colons"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            fp = next(
                line.split(":")[9]
                for line in listing.splitlines()
                if line.startswith("fpr:")
            )
            path = backup(Path(tmp), fp)
            dest = Path(tmp) / "restored"
            restore(path, dest)
            with self.assertRaises(ValueError):
                restore(path, dest)
            with closing(sqlite3.connect(dest)) as db:
                self.assertEqual(
                    db.execute("select count(*) from sessions").fetchone()[0], 0
                )
                self.assertEqual(db.execute("select id from users").fetchone()[0], user)
                self.assertEqual(
                    db.execute("select data from photos").fetchone()[0], b"image"
                )
