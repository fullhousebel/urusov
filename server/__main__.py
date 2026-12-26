import getpass
import sys

from . import documents
from .accounts import bootstrap, reissue_owner
from .core import Problem, init, transaction


def main():
    if sys.argv[1:] == ["init"]:
        init()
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
            "python -m server init | owner | reissue-owner (только из консоли) | check-documents FILE | documents FILE"
        )
    print("Готово")


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        sys.exit(e.msg)
