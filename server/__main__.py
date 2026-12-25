import getpass
import sys

from .accounts import bootstrap
from .core import Problem, init, transaction


def main():
    if sys.argv[1:] == ["init"]:
        init()
    elif sys.argv[1:] == ["owner"] and sys.stdin.isatty():
        login = input("Логин Таулана > ")
        password = getpass.getpass("Первичный пароль > ")
        if password != getpass.getpass("Повтори пароль > "):
            sys.exit("Пароли не совпадают")
        with transaction() as db:
            bootstrap(db, login, password)
    else:
        sys.exit("python -m server init | owner (только из консоли)")
    print("Готово")


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        sys.exit(e.msg)
