"""Offline smoke test: python3 -B deploy/check.py in a full Git checkout."""
from pathlib import Path
import re
import subprocess as sp
import tempfile
from urllib.parse import urljoin

import hostkey as app


def check():
    repo = Path(__file__).resolve().parents[1]
    app.REMOTE = str(repo)
    app.BRANCH = "HEAD"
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
        for invalid in (["rollback"], ["update", "--help"], ["install"], ["status", "more"]):
            try:
                app.deploy(invalid)
            except SystemExit:
                pass
            else:
                raise AssertionError(invalid)
            assert current.resolve() == initial
        previous = sp.check_output(["git", "-C", repo, "rev-parse", "10e0ba4^{commit}"]).decode().strip()
        app.deploy(["update", previous])
        app.deploy(["update", previous])
        assert current.resolve().name == previous
        app.deploy(["rollback"])
        assert current.resolve() == initial
        print("OK")


if __name__ == "__main__":
    check()
