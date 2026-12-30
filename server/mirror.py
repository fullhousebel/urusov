"""Private operator interface, never mounted on the warehouse HTTP service."""

import argparse
import getpass
import json
import os
import stat
import sys
import warnings
from pathlib import Path

from . import accounts, documents, mirror_data
from .contracts import check, require, when
from .mirror_store import Mirror
from .mirror_transport import seal, unseal


def offline(event, args):
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
        "socket.sendmsg",
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
    }:
        raise PermissionError("Зеркало работает без исходящих соединений")


def isolated():
    sys.addaudithook(offline)
    require(
        not any(
            k.startswith(
                ("URUSOV_", "AWS_", "SMTP_", "OZON_", "WB_", "CREDENTIALS_DIRECTORY")
            )
            and k != "URUSOV_MIRROR_ORIGIN"
            for k in os.environ
        )
    )
    return Mirror("/run/urusov-mirror", os.environ["URUSOV_MIRROR_ORIGIN"])


def application():
    store = isolated()
    from .web import make_app

    return make_app(store)


def send(purpose, raw):
    # A dedicated one-way pipe only. No shell argument, ordinary file or log.
    require(stat.S_ISFIFO(os.fstat(3).st_mode))
    with os.fdopen(3, "wb") as stream:
        stream.write(seal(purpose, raw))


def receive(purpose, size):
    require(stat.S_ISFIFO(os.fstat(0).st_mode))
    raw = sys.stdin.buffer.read(size + 16385)
    check(0 < len(raw) <= size + 16384)
    return unseal(purpose, raw, size)


def run():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("export", "authorize"):
        cmd = commands.add_parser(name)
        cmd.add_argument("source", type=Path)
        if name == "authorize":
            cmd.add_argument("generation")
    cmd = commands.add_parser("replace")
    cmd.add_argument("digest")
    cmd.add_argument(
        "--replace-experiments", required=True, metavar="OLD_GENERATION_OR_empty"
    )
    for name in ("status", "grant", "purge"):
        commands.add_parser(name)
    args = parser.parse_args()
    if args.action == "export":
        raw = mirror_data.export(args.source)
        send(b"snapshot", raw)
        print(accounts.digest(raw))
        return
    if args.action == "authorize":
        # The operator must be local. No browser endpoint, command-line password or stdout.
        warnings.simplefilter("error", getpass.GetPassWarning)
        with open("/dev/tty", "w", encoding="utf-8") as tty:
            login = getpass.getpass("Логин руководителя: ", stream=tty)
            password = getpass.getpass("Пароль руководителя: ", stream=tty)
            code, ticket = mirror_data.authorize(
                args.source, login, password, args.generation
            )
            send(b"admission", json.dumps(ticket).encode())
            print("Одноразовый код зеркала на 5 минут", code, file=tty, flush=True)
        return
    if args.action == "grant":
        payload = receive(b"admission", 1024)
    elif args.action == "replace":
        payload = receive(b"snapshot", mirror_data.MAX_BYTES)
    mirror = isolated()
    if args.action == "purge":
        mirror.purge()
    elif args.action == "grant":
        mirror.grant(json.loads(payload, object_pairs_hook=documents.unique_fields))
    elif args.action == "replace":
        approved = documents.load(Path("/etc/urusov-mirror/approved.json"))
        mirror.replace(payload, args.digest, args.replace_experiments, approved)
    else:
        generation, stamp = mirror.info()
        print(
            generation,
            when(stamp).isoformat(),
            "МСК. Новый снимок удалит все эксперименты.",
        )


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit(
            "Операция зеркала отклонена. Проверь допуск, источник и версию снимка."
        )
