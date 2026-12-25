"""Offline smoke test: python3 -B deploy/check.py in a full Git checkout."""
from pathlib import Path
import re
import json
import subprocess as sp
import tempfile
from unittest.mock import patch
from urllib.parse import urljoin

import hostkey as app


def check_certbot():
    with tempfile.TemporaryDirectory() as tmp, patch.object(app, "run") as run:
        base = Path(tmp)
        config = base / "Caddyfile"
        (base / ".hostkey-install").touch()
        (base / "current").mkdir()
        (base / "current/index.html").touch()
        config.write_text(app.CADDY)
        manual = app.certbot_config("a" * 64)
        assert manual.count("\ttls ") == 2
        with patch.object(app, "BASE", base), patch.object(app, "ROOT", base), \
                patch.object(app, "import_certificate", return_value=manual):
            run.side_effect = [None, None, sp.CalledProcessError(1, "systemctl"), None]
            try:
                app.configure_https(config, existing=True, certbot=True)
            except sp.CalledProcessError:
                assert config.read_text() == app.CADDY
            else:
                raise AssertionError("Expected rollback")
            run.side_effect = None
            app.configure_https(config, existing=True, certbot=True)
            app.configure_https(config, existing=True)
            assert config.read_text() == manual
            config.write_text(manual + "# custom settings")
            try:
                app.configure_https(config, existing=True, certbot=True)
            except SystemExit:
                assert config.read_text().endswith("# custom settings")
            else:
                raise AssertionError("Custom configuration replaced")


def check():
    check_certbot()
    repo = Path(__file__).resolve().parents[1]
    catalog = json.loads((repo / "deploy/releases.json").read_text())
    sha = catalog["current"]
    previous = "1" * 40
    corrupted = "2" * 40

    def offline(ref, name):
        if ref == app.BRANCH:
            assert name == "deploy/releases.json"
            return json.dumps(catalog).encode()
        if ref == corrupted and name == "maket/base.css":
            return b"bad"
        if ref in (previous, corrupted):
            ref = sha
        return sp.check_output(["git", "-C", repo, "cat-file", "blob", f"{ref}:{name}"])

    app.download = offline
    with tempfile.TemporaryDirectory() as tmp:
        app.ROOT = Path(tmp)
        current = app.ROOT / "current"
        app.deploy(["update"])
        initial = current.resolve()
        assert (initial / "version.txt").read_text().strip() == initial.name
        html = (current / "index.html").read_text()
        assert '<base href="/maket/operations/">' in html
        for url in re.findall(r'(?:href|src)="([^"]+)"', html):
            if url.endswith("/"):
                continue
            path = urljoin("/" + app.APP, url).split("?")[0].lstrip("/")
            assert (current / path).is_file(), path
        for path in [".git", "docs", "deploy", "AGENTS.md", "app.js", "maket/operations/README.md"]:
            assert not (current / path).exists()
        for invalid in (["rollback"], ["update", "--help"], ["install"], ["certbot"], ["status", "more"]):
            try:
                app.deploy(invalid)
            except SystemExit:
                pass
            else:
                raise AssertionError(invalid)
            assert current.resolve() == initial
        for version in (previous, corrupted):
            catalog["versions"][version] = catalog["versions"][sha]
        try:
            app.deploy(["update", corrupted])
        except SystemExit as error:
            assert "Ошибка проверки" in str(error)
        else:
            raise AssertionError("Corrupt release accepted")
        assert current.resolve() == initial
        assert not (app.ROOT / "releases" / corrupted).exists()
        app.deploy(["update", previous])
        app.deploy(["update", previous])
        assert current.resolve().name == previous
        app.deploy(["rollback"])
        assert current.resolve() == initial
        print("OK")


if __name__ == "__main__":
    check()
