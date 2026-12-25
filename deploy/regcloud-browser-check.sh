#!/usr/bin/env bash
# Browser checks use temporary profiles and databases, not live accounts.
set -euo pipefail
cd "$(dirname "$0")/.."
export PLAYWRIGHT_BROWSERS_PATH=/opt/urusov/check-browser
browser=$(find "$PLAYWRIGHT_BROWSERS_PATH" -type f -path '*/chrome-headless-shell-linux64/chrome-headless-shell' -print -quit)
if [ -z "$browser" ]; then
 /opt/urusov/check-venv/bin/python -m playwright install --with-deps chromium
 browser=$(find "$PLAYWRIGHT_BROWSERS_PATH" -type f -path '*/chrome-headless-shell-linux64/chrome-headless-shell' -print -quit)
fi
test -x "$browser"
home=$(mktemp -d)
chown urusov:urusov "$home"
trap 'rm -rf "$home"' EXIT
runuser -u urusov -- env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_CACHE_HOME="$home/.cache" CHROMIUM="$browser" /opt/urusov/check-venv/bin/python -B -m tests.browser
echo 'Browser smoke passed'
