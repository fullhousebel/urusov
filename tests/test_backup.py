import os
import secrets
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from server import documents
from server.accounts import bootstrap, session
from server.backup import backup, restore
from server.core import Work, init, transaction
from tests.legal_fixture import bundle, choice


class Backup(unittest.TestCase):
    def test_roundtrip(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, GNUPGHOME=tmp, URUSOV_DB=tmp + "/db"),
        ):
            init()
            with transaction() as db:
                bootstrap(db, "owner1", secrets.token_urlsafe(16))
                user = db.execute("select id from users").fetchone()[0]
                session(db, user, 100)
                db.execute(
                    "INSERT INTO users (id,login,password,role,profile,shops,temporary) VALUES ('seller','recovery','unusable','seller','{}',?,4)",
                    ('{"Ozon":"Склад"}',),
                )
                db.execute("INSERT INTO shop_bindings VALUES ('seller','Ozon','12345')")
                documents.publish(db, bundle())
                docs = documents.current(db, user)
                documents.record(
                    Work(db, user, 100),
                    {k: choice(docs[k], s) for k, s in documents.REQUIRED.items()},
                )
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
                db.row_factory = sqlite3.Row
                self.assertTrue(documents.ready(documents.current(db, user)))
                self.assertEqual(
                    db.execute("select count(*) from sessions").fetchone()[0], 0
                )
                self.assertEqual(
                    db.execute("select id from users where role='lead'").fetchone()[0],
                    user,
                )
                self.assertEqual(
                    tuple(
                        db.execute(
                            "SELECT temporary,seller FROM users JOIN shop_bindings ON uid=users.id"
                        ).fetchone()
                    ),
                    (4, "12345"),
                )
                self.assertEqual(
                    db.execute("select data from photos").fetchone()[0], b"image"
                )
