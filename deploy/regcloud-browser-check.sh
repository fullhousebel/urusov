#!/usr/bin/env bash
# Check the actual release in a disposable browser; never open a live account.
set -euo pipefail
cd "$(dirname "$0")/.."
export PLAYWRIGHT_BROWSERS_PATH=/opt/urusov/check-browser
/opt/urusov/check-venv/bin/python -m playwright install --with-deps chromium
browser=$(find "$PLAYWRIGHT_BROWSERS_PATH" -type f -path '*/chrome-linux64/chrome' -print -quit)
test -x "$browser"
runuser -u urusov -- env CHROMIUM="$browser" /opt/urusov/check-venv/bin/python -B -m tests.browser
echo 'Browser smoke passed'
