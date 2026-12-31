"""Private operator console for the existing lead. Never imported by the web app."""

import getpass
import os
import re
import secrets
import stat
import sys
import time
import warnings
from pathlib import Path

from . import accounts, core, documents
from .maintenance import sync_directory

WINDOW = 15 * 60
ENROLLED = "lead_recovery_enrolled"
ISSUED = "lead_recovery_issued"


def check_editions(db, packet):
    documents.validate(packet)
    expected = packet["documents"]
    actual = documents.current(db, text=True)
    core.require(
        actual.keys() == expected.keys()
        and all(
            {field: actual[kind][field] for field in ("version", "title", "body")}
            == item
            for kind, item in expected.items()
        ),
        "Редакции не совпадают с утверждённым пакетом",
    )


def registration(db, ident):
    row = db.execute(
        "SELECT fingerprint FROM journal WHERE uid=? AND action IN (?,?) "
        "ORDER BY seq DESC LIMIT 1",
        (ident, ENROLLED, ISSUED),
    ).fetchone()
    return row[0] if row else None


def verifier_path(ref):
    core.check(re.fullmatch("[a-f0-9]{64}", ref))
    path = core.database()
    return path.with_name("." + path.name + ".lead-" + ref)


def read_verifier(ref):
    path = verifier_path(ref)
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        core.require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_mode & 0o077 == 0
            and info.st_nlink == 1
        )
        value = f.read(256)
    core.require(secrets.compare_digest(accounts.digest(value), ref))
    return value.decode("ascii")


def store_verifier(code):
    # Publish the new verifier durably before committing its reference. On a
    # crash only the last committed reference in this database can be used.
    value = accounts.password_hash(code).encode("ascii")
    ref = accounts.digest(value)
    path = verifier_path(ref)
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as f:
        f.write(value)
        f.flush()
        os.fsync(f.fileno())
    sync_directory(path.parent)
    return ref


def strong(value, minimum):
    core.check(
        minimum <= len(value) <= 128
        and value.isprintable()
        and not any(c.isspace() for c in value)
        and len(set(value)) >= 12,
        "Используй независимые случайные значения из менеджера паролей",
    )


def change(packet, login, proof, replacement, temporary=None):
    """No prompts or external requests while holding the SQLite writer lock."""
    recover = temporary is not None
    login = accounts.login_name(login, legacy=True)
    strong(replacement, 32)
    core.check(proof != replacement and 6 <= len(proof) <= 128)
    if recover:
        strong(temporary, 20)
        core.check(temporary not in (proof, replacement))
    with core.transaction() as db:
        now = int(time.time())
        row = db.execute("SELECT * FROM users WHERE role='lead'").fetchone()
        core.require(row and row["enabled"] and row["login"] == login)
        ident = row["id"]
        prior = registration(db, ident)
        check_editions(db, packet)
        if recover:
            core.require(
                prior
                and row["temporary"]
                in (accounts.ACTIVE, accounts.RECOVERY, accounts.RESETTING)
            )
            subject = "lead-recovery:" + ident
            core.require(
                db.execute(
                    "SELECT COUNT(*) FROM failures WHERE subject=? AND stamp>?",
                    (subject, now - WINDOW),
                ).fetchone()[0]
                < 8,
                "Повтори позже",
                429,
            )
            if not accounts.matches(proof, read_verifier(prior)):
                db.execute("INSERT INTO failures VALUES(?,?)", (subject, now))
                return False
            db.execute("DELETE FROM failures WHERE subject=?", (subject,))
            core.check(not accounts.matches(temporary, row["password"]))
            core.check(not accounts.matches(replacement, row["password"]))
            expiry = now + WINDOW
            accounts.replace_temporary(
                db,
                ident,
                login,
                accounts.password_hash(temporary),
                accounts.RECOVERY,
                expiry,
            )
        else:
            core.require(row["temporary"] == accounts.ACTIVE)
            if not accounts.verify(db, row, login, proof, "local-console", now):
                return False  # Commit the normal password failure counter.
            core.require(documents.ready(documents.current(db, ident)))
            if prior and verifier_path(prior).exists():
                core.check(not accounts.matches(replacement, read_verifier(prior)))
        ref = store_verifier(replacement)
        core.audit(
            db,
            ident,
            now,
            ISSUED if recover else ENROLLED,
            ident,
            {"source": "local_console", **({"expires": expiry} if recover else {})},
            fingerprint=ref,
        )
    # The old file is already unusable after commit, even if cleanup fails.
    if prior:
        try:
            verifier_path(prior).unlink(missing_ok=True)
            sync_directory(core.database().parent)
        except OSError:
            print("Предыдущий код отозван. Проверь очистку каталога.", file=sys.stderr)
    return True


def twice(label):
    first = getpass.getpass(label + " > ")
    core.check(first == getpass.getpass("Повтори > "), "Ввод не совпал")
    return first


def main(args):
    if (
        len(args) != 2
        or args[0] not in ("enroll", "recover")
        or not all(f.isatty() for f in (sys.stdin, sys.stdout, sys.stderr))
    ):
        sys.exit(
            "Требуется закрытая консоль. Укажи enroll или recover и путь к утверждённому пакету."
        )
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    path = core.database()
    core.require(
        path.is_file() and not path.is_symlink() and path.stat().st_uid == os.geteuid(),
        "Нужна проверенная база и её системный пользователь",
    )
    core.require_open()
    packet = documents.load(Path(args[1]))
    recover = args[0] == "recover"
    print("Только для Таулана. Проверь личность и назначение базы до продолжения.")
    if recover:
        print("Старый пароль и все сеансы руководителя будут отозваны.")
    login = getpass.getpass("Действующий логин руководителя > ")
    proof = getpass.getpass(
        "Резервный код > " if recover else "Текущий личный пароль > "
    )
    replacement = twice("Новый сохранённый резервный код от 32 знаков")
    temporary = twice("Одноразовый пароль от 20 знаков") if recover else None
    if input("Для подтверждения введи " + args[0] + " > ") != args[0]:
        sys.exit("Отменено")
    core.require(change(packet, login, proof, replacement, temporary))
    print(
        "Одноразовый вход на 15 минут. Задай личный пароль."
        if recover
        else "Новый резервный код зарегистрирован."
    )


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Exception, KeyboardInterrupt):
        sys.exit("Операция не подтверждена. Проверь состояние кабинета и журнал.")
