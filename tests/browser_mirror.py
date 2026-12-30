"""Run the offline factory on a Unix socket, with HTTPS intercepted in Chromium."""

import socket
import subprocess
import sys
from contextlib import contextmanager
from http.client import HTTPConnection
from urllib.parse import urlsplit

from tests.test_mirror import ORIGIN, OneWay

BOOT = """
import sys, uvicorn
from unittest.mock import patch
from server import mirror
from server.mirror_store import Mirror
with patch.object(mirror,'Mirror',lambda root,origin: Mirror(sys.argv[1],origin)):
    app=mirror.application()
uvicorn.run(app,fd=int(sys.argv[2]),access_log=False,log_level="error",proxy_headers=False)
"""


@contextmanager
def factory(root):
    path = str(root / "test.sock")
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(path)
        listener.listen(32)
        fd = listener.fileno()
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", BOOT, str(root), str(fd)],
            pass_fds=(fd,),
            env={"URUSOV_MIRROR_ORIGIN": ORIGIN, "LANG": "C.UTF-8"},
        )
    try:
        yield path
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def check_mirror(browser, sizes):
    case = OneWay("test_projection_and_no_writeback")
    errors = []
    try:
        case.setUp()
        code, ticket = case.ticket()
        case.store.grant(ticket)
        with (
            factory(case.root) as path,
            browser.new_context(service_workers="block", locale="ru-RU") as ctx,
        ):

            def intercept(route):
                request = route.request
                if not request.url.startswith(ORIGIN + "/"):
                    errors.append("Unexpected external request")
                    return route.abort()
                url = urlsplit(request.url)
                headers = {
                    k: v
                    for k, v in request.all_headers().items()
                    if not k.startswith(":") and k not in ("host", "content-length")
                }
                conn = HTTPConnection(url.netloc)
                try:
                    conn.sock = socket.socket(socket.AF_UNIX)
                    conn.sock.settimeout(10)
                    conn.sock.connect(path)
                    conn.request(
                        request.method, url.path, request.post_data_buffer, headers
                    )
                    reply = conn.getresponse()
                    kept = {
                        k: v
                        for k, v in reply.getheaders()
                        if k.lower()
                        not in ("transfer-encoding", "content-length", "connection")
                    }
                    route.fulfill(status=reply.status, body=reply.read(), headers=kept)
                finally:
                    conn.close()

            ctx.route("**/*", intercept)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            page.set_default_timeout(10000)
            page.goto(ORIGIN + "/maket/operations/")

            def check_size():
                for width, height in sizes:
                    page.set_viewport_size(dict(width=width, height=height))
                    notice = page.locator(".mirror-note")
                    assert notice.is_visible() and "заменит" in notice.inner_text()
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth+1"
                    )

            page.locator("[name=code]").wait_for()
            assert not page.locator("[name=password],[name=login]").count()
            check_size()
            page.locator("[name=code]").fill(code)
            page.get_by_role("button", name="Войти", exact=True).click()
            for key in ("terms", "privacy", "personal"):
                page.locator(f"dialog[open] [name={key}]").check()
            page.get_by_role("button", name="Подтвердить и продолжить").click()
            page.get_by_role("heading", name="Выбор площадки", exact=True).wait_for()
            check_size()
            assert [c["name"] for c in ctx.cookies()] == ["__Host-urusov-mirror"]
            assert not errors, errors
            print(f"Mirror {len(sizes)} sizes OK", flush=True)
    finally:
        case.doCleanups()
