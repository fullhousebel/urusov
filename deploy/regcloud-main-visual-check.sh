#!/usr/bin/env bash
# Read-only candidate validation. Never touches live or staging credentials or databases.
set -euo pipefail
umask 022
[[ $(id -u) == 0 && $(hostname -s) == cv8543105 ]]
readonly target=e1886db35a9aaf76068416d7ee2a36ac6047963d
readonly old=6425312299a405f8bd0408b914d07660866f0f61
readonly repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
readonly live="$(git -C /opt/urusov/current rev-parse HEAD)"
[[ "$live" == "$old" ]]
git -C "$repo" fetch origin visual/main-dec26
[[ $(git -C "$repo" rev-parse FETCH_HEAD) == "$target" ]]
git -C "$repo" merge-base --is-ancestor "$old" "$target"
[[ $(git -C "$repo" diff --name-only "$old" "$target" -- server deploy) == 'server/web.py' ]]
[[ $(git -C "$repo" diff --numstat "$old" "$target" -- server/web.py) == $'9\t0\tserver/web.py' ]]
if git -C "$repo" diff "$old" "$target" -- server/web.py | grep '^+' | grep -v '^+++' | grep -vE '^\+            "(media/[[:alnum:]._-]+|manifest.webmanifest)",$'; then exit 1; fi
new=$(mktemp -d /opt/urusov-stage/main-visual-check.XXXXXX)
home=$(mktemp -d)
chmod 0755 "$new"
chown urusov-stage:urusov-stage "$home"
trap 'rm -rf "$new" "$home"' EXIT
git -C "$repo" archive "$target" | tar -xf - -C "$new"
browser=$(find /opt/urusov/check-browser -type f -path '*/chrome-headless-shell-linux64/chrome-headless-shell' -print -quit)
test -x "$browser"
cd "$new"
runuser -u urusov-stage -- env -u URUSOV_DB -u URUSOV_ORIGIN HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_CACHE_HOME="$home/.cache" CHROMIUM="$browser" /opt/urusov/check-venv/bin/python -B -m tests.browser
[[ $(git -C /opt/urusov/current rev-parse HEAD) == "$live" ]]
echo 'MAIN VISUAL CANDIDATE TESTED; no server changes'
