import getpass
import sqlite3
import sys
from contextlib import closing

from . import documents
from .accounts import bootstrap, reissue_owner
from .core import Problem, Work, database, dump, fbs_inventory, init, transaction
from .stock import verify_lots


def main():
    if sys.argv[1:] == ["init"]:
        init()
    elif sys.argv[1:] == ["check-stock"]:
        with closing(sqlite3.connect(database().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            lead = db.execute("SELECT id FROM users WHERE role='lead'").fetchone()
            if not lead:
                sys.exit("Нет руководителя для проверки")
            verify_lots(Work(db, lead["id"]))
    elif sys.argv[1:] == ["check-fbs"]:
        with closing(sqlite3.connect(database().as_uri() + "?mode=ro", uri=True)) as db:
            report = fbs_inventory(db)
        print(dump(report))
        if report["conflicts"]:
            sys.exit(1)
        return
    elif len(sys.argv) == 3 and sys.argv[1] in ("documents", "check-documents"):
        bundle = documents.load(sys.argv[2])
        if sys.argv[1] == "documents":
            with transaction() as db:
                documents.publish(db, bundle)
    elif sys.argv[1:] in (["owner"], ["reissue-owner"]) and sys.stdin.isatty():
        create = sys.argv[1] == "owner"
        if create:
            login = input("Логин Таулана > ")
        password = getpass.getpass("Первичный пароль > ")
        if password != getpass.getpass("Повтори пароль > "):
            sys.exit("Пароли не совпадают")
        with transaction() as db:
            if create:
                bootstrap(db, login, password)
            else:
                reissue_owner(db, password)
    else:
        sys.exit(
            "python -m server init | check-stock | check-fbs | owner | reissue-owner (только из консоли) | check-documents FILE | documents FILE"
        )
    print("Готово")


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        sys.exit(e.msg)
