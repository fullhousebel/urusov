#!/usr/bin/env bash
# Manual staging-only visual update. No production app/DB/service/keys are touched.
set -euo pipefail
umask 022
[[ $(id -u) == 0 && $(hostname -s) == cv8543105 ]]
readonly stage=/opt/urusov-stage
readonly old=8df36a11ba5c41163bfad680ed945a3cbca1a2d1
readonly target=623694e72aece672595323a9aaf9a979cbdef8e4
readonly ref=visual/dec26-entry
readonly new="$stage/release-entry-623694e"
readonly previous="$stage/release-before-entry-623694e"
readonly cfg=/etc/caddy/Caddyfile
readonly cfgbackup=/etc/caddy/Caddyfile.before-stage-entry-dec26
readonly prodsha="$(git -C /opt/urusov/current rev-parse HEAD)"
readonly repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
systemctl is-active --quiet urusov.service
systemctl is-active --quiet urusov-stage.service
systemctl is-active --quiet caddy.service
test ! -e "$new"
test ! -e "$previous"
test ! -e "$cfgbackup"
test -d "$stage/release"
live="$(curl -fsS --noproxy '*' --resolve ffurusov.ru:443:127.0.0.1 https://ffurusov.ru/version.txt)"
[[ "$live" == "$prodsha" ]]
stagev="$(curl -fsS --noproxy '*' --resolve test.ffurusov.ru:443:127.0.0.1 https://test.ffurusov.ru/version.txt)"
[[ "$stagev" == "$old" ]]
git -C "$repo" fetch origin "$ref"
[[ $(git -C "$repo" rev-parse FETCH_HEAD) == "$target" ]]
[[ $(git -C "$repo" rev-parse "$target^") == "$old" ]]
# Only the static asset allowlist may change in server code; ensure no logic changes.
[[ "$(git -C "$repo" diff --name-only "$old" "$target" -- server deploy)" == "server/web.py" ]]
[[ "$(git -C "$repo" diff --numstat "$old" "$target" -- server/web.py)" == $'1\t0\tserver/web.py' ]]
git -C "$repo" diff "$old" "$target" -- server/web.py | grep -Fx '+            "media/forest-reference.jpg",' >/dev/null
[[ "$(git -C "$repo" diff --name-only "$old" "$target" -- tests)" == "tests/browser.py" ]]
install -d -m 0755 "$new"
git -C "$repo" archive "$target" | tar -xf - -C "$new"
cmp "$new/server/schema.sql" "$stage/release/server/schema.sql"
cmp "$new/server/requirements.txt" "$stage/release/server/requirements.txt"
browser=$(find /opt/urusov/check-browser -type f -path '*/chrome-headless-shell-linux64/chrome-headless-shell' -print -quit)
test -x "$browser"
home=$(mktemp -d)
chown urusov-stage:urusov-stage "$home"
trap 'rm -rf "$home"' EXIT
cd "$new"
# Browser smoke uses an independently created temporary SQLite DB for every run.
for layout in 0 1; do
  runuser -u urusov-stage -- env -u URUSOV_DB -u URUSOV_ORIGIN HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_CACHE_HOME="$home/.cache" CHROMIUM="$browser" URUSOV_MOBILE_LEAD="$layout" /opt/urusov/check-venv/bin/python -B -m tests.browser
done
# Prepare the new Caddyfile, replacing only the staging SHA literal.
draft=$(mktemp /etc/caddy/urusov-stage-entry.XXXXXX)
trap 'rm -rf "$home"; rm -f "$draft"' EXIT
python3 - "$cfg" "$draft" "$old" "$target" <<'PY'
from pathlib import Path
import sys
a,b,old,target=sys.argv[1:]
src=Path(a).read_text()
assert src.count('test.ffurusov.ru {')==1
pre,stage=src.split('test.ffurusov.ru {')
old_line=f'respond /version.txt "{old}"'
assert stage.count(old_line)==1 and old_line not in pre
Path(b).write_text(pre+'test.ffurusov.ru {'+stage.replace(old_line,f'respond /version.txt "{target}"',1))
PY
caddy validate --config "$draft" --adapter caddyfile
cp -a "$cfg" "$cfgbackup"
# Only staging is stopped, old directory saved, stage DB untouched.
rollback() {
  set +e
  systemctl stop urusov-stage.service
  if [[ -d "$previous" ]]; then
    if [[ -d "$stage/release" ]]; then mv "$stage/release" "$new.failed"; fi
    mv "$previous" "$stage/release"
  fi
  cp -a "$cfgbackup" "$cfg"
  systemctl reload caddy
  systemctl start urusov-stage.service
  echo 'STAGING ROLLED BACK' >&2
  exit 1
}
trap rollback ERR
systemctl stop urusov-stage.service
mv "$stage/release" "$previous"
mv "$new" "$stage/release"
systemctl start urusov-stage.service
for _ in {1..20}; do
  if curl -fsS -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/maket/operations/ >/dev/null; then break; fi
  sleep 1
done
curl -fsS -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/maket/operations/ >/dev/null
install -m 0644 "$draft" "$cfg"
systemctl reload caddy
[[ $(curl -fsS --noproxy '*' --resolve test.ffurusov.ru:443:127.0.0.1 https://test.ffurusov.ru/version.txt) == "$target" ]]
[[ $(curl -fsS --noproxy '*' --resolve ffurusov.ru:443:127.0.0.1 https://ffurusov.ru/version.txt) == "$live" ]]
[[ $(git -C /opt/urusov/current rev-parse HEAD) == "$prodsha" ]]
systemctl is-active --quiet urusov.service
systemctl is-active --quiet urusov-stage.service
trap - ERR
rm -rf "$home"
echo 'STAGING ENTRY READY; browser checks passed; live SHA preserved.'
