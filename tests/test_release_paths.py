"""Public URL and packaging boundaries. Read the scripts, never run installers."""

import re
import shlex
import unittest
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from server.web import ASSETS, BUILD, ROOT
from tests.test_live import client

ENTRY = "/maket/operations/"


class Styles(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        link = dict(attrs)
        if tag == "link" and link.get("rel") == "stylesheet":
            self.paths.append(urlsplit(urljoin(ENTRY, link["href"])).path)


class ReleasePaths(unittest.TestCase):
    def test_server_entry_and_cascade(self):
        with client() as c:
            for path in ("/", ENTRY.rstrip("/")):
                reply = c.get(path, follow_redirects=False)
                self.assertEqual(reply.status_code, 307)
                self.assertEqual(reply.headers["location"], ENTRY)
            html = c.get(ENTRY)
            self.assertEqual(html.status_code, 200)
            self.assertIn(BUILD, html.text)
            self.assertEqual(html.content, c.get(ENTRY + "index.html").content)
            sheets = Styles()
            sheets.feed(html.text)
            self.assertEqual(
                sheets.paths,
                [
                    "/maket/base.css",
                    "/maket/palette.css",
                    "/maket/colors/themes.css",
                    "/maket/test/mobile.css",
                    ENTRY + "theme.css",
                    ENTRY + "operations.css",
                    ENTRY + "forms.css",
                ],
            )
            for path in sheets.paths:
                self.assertIn(path[1:], ASSETS)
                self.assertTrue(
                    c.get(path).headers["content-type"].startswith("text/css")
                )

    def test_archive_has_no_public_paths(self):
        archive = ROOT / "archive"
        for path in ASSETS:
            resolved = (ROOT / path).resolve(strict=True)
            self.assertTrue(resolved.is_relative_to(ROOT))
            self.assertFalse(resolved.is_relative_to(archive))
        with client() as c:
            for relative in (
                "demo/index.html",
                "demo/app.js",
                "demo/sw.js",
                "demo/manifest.webmanifest",
                "demo/maket/landing.js",
                "demo/maket/common.js",
                "demo/maket/photo-review/review.css",
                "hostkey/deploy/hostkey.py",
                "hostkey/deploy/catalog.py",
                "hostkey/deploy/check.py",
                "hostkey/deploy/releases.json",
            ):
                old = relative.split("/", 1)[1]
                self.assertFalse((ROOT / old).exists(), old)
                for url in ("/" + old, "/archive/" + relative):
                    self.assertEqual(c.get(url).status_code, 404, url)
            self.assertEqual(c.get("/%61rchive/demo/sw.js").status_code, 404)

    def test_regcloud_service_and_proxy_agree(self):
        template = (ROOT / "server/urusov.service").read_text()
        prepare = (ROOT / "deploy/regcloud-prepare.sh").read_text()
        publish = (ROOT / "deploy/regcloud-publish.sh").read_text()
        sync = (ROOT / "deploy/regcloud-sync-install.sh").read_text()
        # Apply the exact substitution in memory, without invoking the shell.
        rule = re.search(
            r"^sed 's/(--port [0-9]+)/(--port [0-9]+)/' server/urusov\.service >",
            prepare,
            re.M,
        )
        self.assertIsNotNone(rule)
        self.assertEqual(rule.groups(), ("--port 8080", "--port 8090"))
        start = next(
            line for line in template.splitlines() if line.startswith("ExecStart=")
        )
        self.assertEqual(start.count(rule[1]), 1)
        args = shlex.split(start.replace(*rule.groups()))
        host, port = (args[args.index(opt) + 1] for opt in ("--host", "--port"))
        self.assertEqual((host, port), ("127.0.0.1", "8090"))
        self.assertIn(f"reverse_proxy {host}:{port}", publish)
        for script in (prepare, sync):
            self.assertIn(f"http://{host}:{port}{ENTRY}", script)
        self.assertIn("ref=refs/heads/release/published", sync)
        for script in (ROOT / "deploy").glob("regcloud-*.sh"):
            self.assertNotRegex(
                script.read_text(), r"hostkey\.py|releases\.json|catalog\.py|archive/"
            )
