"""Register the static files of a reviewed commit in the release catalog."""
from pathlib import Path
import hashlib
import json
import subprocess as sp
import sys

from hostkey import FILES


def register(ref):
    path = Path(__file__).with_name("releases.json")
    catalog = json.loads(path.read_text()) if path.exists() else {"versions": {}}
    sha = sp.check_output(["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"]).decode().strip()
    sp.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], check=True)
    digest = hashlib.sha256()
    for name in FILES:
        data = sp.check_output(["git", "cat-file", "blob", f"{sha}:{name}"])
        digest.update(hashlib.sha256(data).digest())
    catalog["versions"][sha] = digest.hexdigest()
    catalog["current"] = sha
    path.write_text(json.dumps(catalog, indent=2) + "\n")


if __name__ == "__main__":
    register(sys.argv[1] if len(sys.argv) > 1 else "HEAD")
