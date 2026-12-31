"""Ephemeral release trees, Uvicorn processes and a private loopback TLS proxy."""

import hashlib
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from http.client import HTTPSConnection
from pathlib import Path

from tests.release_migration import ORIGIN, extract


def git(*args):
    return subprocess.check_output(["git", *args])


def release(root, sha):
    path = root / sha
    extract(sha, path)
    # Check the schema and runtime lock from the exact selected git object.
    for name in ("server/schema.sql", "server/requirements.txt", "server/web.py"):
        assert (path / name).read_bytes() == git("show", f"{sha}:{name}")
    return path


def switch(root, release):
    pending = root / "pending"
    pending.symlink_to(release.name)
    pending.replace(root / "current")
    assert (root / "current").resolve() == release


def fingerprint(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def database(root):
    # Both files can coexist, including any WAL and SHM sidecars.
    return root / (
        "next.db" if os.environ.get("URUSOV_DB") == str(root / "next.db") else "db"
    )


def environment(root):
    # No inherited keyring, credentials, proxy, cloud or warehouse configuration.
    return dict(
        PATH=os.environ["PATH"],
        HOME=str(root),
        LANG="C.UTF-8",
        URUSOV_ORIGIN=ORIGIN,
        URUSOV_CONSENT="migration-fixture",
        URUSOV_DB=str(database(root)),
        PYTHONDONTWRITEBYTECODE="1",
    )


def execute(root, *args, expected=0):
    result = subprocess.run(
        [sys.executable, "-B", *args],
        cwd=root / "current",
        env=environment(root),
        capture_output=True,
        timeout=25,
    )
    assert result.returncode == expected, ("offline command", result.returncode)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def process(root, command):
    with subprocess.Popen(
        command,
        env=environment(root),
        cwd=root / "current",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()


class Client:
    def __init__(self, front, tls, gate):
        self.front = front
        self.tls = tls
        self.gate = gate
        self.cookie = ""

    def request(
        self, path, body=None, nonce=None, status=200, *, public=False, extra=None
    ):
        headers = {
            "Origin": ORIGIN,
            "X-Urusov": "1",
            "X-Urusov-Shipments": "1",
            "Cookie": self.cookie,
        }
        headers.update(extra or {})
        if not public:
            headers["X-Drill"] = self.gate
        if body is not None:
            headers.update(
                {
                    "Content-Type": "application/json",
                    "Idempotency-Key": nonce or secrets.token_hex(12),
                }
            )
        with closing(
            HTTPSConnection("127.0.0.1", self.front, context=self.tls, timeout=8)
        ) as c:
            c.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                headers,
            )
            reply = c.getresponse()
            data = reply.read()
            assert reply.status == status, (path.split("/")[:3], reply.status, status)
            if reply.getheader("Set-Cookie"):
                self.cookie = reply.getheader("Set-Cookie").split(";")[0]
            if (
                status == 200
                and path.startswith("/api/")
                and not path.startswith("/api/photo/")
            ):
                return json.loads(data)
            return data


@contextmanager
def serve(root, sha, *, bad_host=False):
    """No admin socket, public listeners, external certificates or network target."""
    assert (root / "current").resolve() == root / sha
    backend = port()
    front = port()
    while backend == front:
        front = port()
    gate = secrets.token_hex(20)
    cert = root / "cert"
    key = root / "key"
    config = root / "Caddyfile"
    config.write_text(f"""{{
    admin off
    auto_https off
    default_sni 127.0.0.1
}}
https://127.0.0.1:{front} {{
    bind 127.0.0.1
    tls "{cert}" "{key}"
    @closed not header X-Drill {gate}
    respond @closed 503
    respond /version.txt "{sha}"
    reverse_proxy 127.0.0.1:{backend} {{
        header_up Host {"wrong.invalid" if bad_host else "warehouse.invalid"}
        header_up -X-Drill
    }}
}}
""")
    config.chmod(0o600)
    tls = ssl.create_default_context(cafile=str(cert))
    with (
        process(
            root,
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "server.web:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(backend),
                "--no-access-log",
            ],
        ) as app,
        process(
            root, ["caddy", "run", "--config", str(config), "--adapter", "caddyfile"]
        ) as proxy,
    ):

        def client():
            return Client(front, tls, gate)

        probe = client()
        deadline = time.monotonic() + 15
        while True:
            assert proxy.poll() is None and app.poll() is None, (
                "isolated service exited"
            )
            try:
                assert probe.request("/version.txt") == sha.encode()
                probe.request("/api/state", status=503, public=True)
                locked = Path(str(database(root)) + ".maintenance").exists()
                probe.request(
                    "/api/state", status=403 if bad_host else (503 if locked else 401)
                )
                break
            except (ConnectionError, AssertionError) as err:
                if time.monotonic() >= deadline:
                    raise RuntimeError("private proxy readiness failed") from err
                time.sleep(0.08)
        assert b"data-operations" in probe.request("/maket/operations/")
        yield client, app
