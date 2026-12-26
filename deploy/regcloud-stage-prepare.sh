#!/usr/bin/env bash
# Manual staging-only setup. Never run on another host, never through release sync.
set -euo pipefail
umask 022
readonly app=/opt/urusov-stage appdb=/var/lib/urusov-stage
readonly account=urusov-stage unit=urusov-stage.service
readonly origin=https://test.ffurusov.ru
readonly verified=e48d5d10c769a6ac528e30b84dd79c8e43e7f111
readonly prod=/opt/urusov/current
readonly repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
[[ $(id -u) == 0 ]]
[[ $(hostname -s) == cv8543105 ]]
[[ $(git -C "$repo" rev-parse "$verified^{commit}") == "$verified" ]]
prodsha=$(git -C "$prod" rev-parse HEAD)
prodconf=$(sha256sum /etc/caddy/Caddyfile)
systemctl is-active --quiet urusov.service caddy.service
if [[ "${1:-}" == prepare ]]; then
  test ! -e "$app"
  test ! -e "$appdb"
  test ! -e "/etc/systemd/system/$unit"
  ! id "$account" >/dev/null 2>&1
  ! ss -H -ltn 'sport = :8091' | grep -q .
  available=$(awk '/MemAvailable/ {print $2}' /proc/meminfo)
  [[ "$available" -gt 700000 ]]
  useradd --system --no-create-home --shell /usr/sbin/nologin "$account"
  install -d -m 0755 "$app" "$app/release"
  install -d -m 0700 -o "$account" -g "$account" "$appdb"
  git -C "$repo" archive "$verified" | tar -xf - -C "$app/release"
  # Reuse the same pinned interpreter/packages by making an independent copy.
  # The application starts via python -m, not the copied console scripts.
  cmp "$app/release/server/requirements.txt" "$prod/server/requirements.txt"
  cp -a /opt/urusov/venv "$app/venv"
  "$app/venv/bin/python" -c 'import starlette,uvicorn,pydantic,PIL'
  (
    cd "$app/release"
    runuser -u "$account" -- env URUSOV_DB="$appdb/staging.sqlite3" "$app/venv/bin/python" -B -m server init
    runuser -u "$account" -- env URUSOV_DB="$appdb/staging.sqlite3" "$app/venv/bin/python" -B -c 'from server.core import transaction; from server.documents import publish; from tests.legal_fixture import bundle; from contextlib import ExitStack; s=ExitStack(); publish(s.enter_context(transaction()),bundle()); s.close()'
  )
  cat > "/etc/systemd/system/$unit" <<'UNIT'
[Unit]
Description=URUSOV isolated staging only
After=network.target

[Service]
Type=simple
User=urusov-stage
Group=urusov-stage
WorkingDirectory=/opt/urusov-stage/release
Environment=URUSOV_DB=/var/lib/urusov-stage/staging.sqlite3
Environment=URUSOV_ORIGIN=https://test.ffurusov.ru
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/urusov-stage/venv/bin/python -m uvicorn server.web:app --host 127.0.0.1 --port 8091 --no-access-log
Restart=on-failure
MemoryMax=350M
CPUQuota=50%
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/urusov-stage
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now "$unit"
  for _ in {1..20}; do
    if curl -fsS -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/maket/operations/ >/dev/null; then break; fi
    sleep 1
  done
  curl -fsS -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/maket/operations/ >/dev/null
  [[ $(curl -s -o /dev/null -w '%{http_code}' -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/api/state) == 401 ]]
  [[ $(curl -s -o /dev/null -w '%{http_code}' -H 'Host: test.ffurusov.ru' http://127.0.0.1:8091/server/schema.sql) == 404 ]]
  [[ $(sha256sum /etc/caddy/Caddyfile) == "$prodconf" ]]
  [[ $(git -C "$prod" rev-parse HEAD) == "$prodsha" ]]
  systemctl is-active "$unit" urusov.service caddy.service
  printf '%s\n' 'STAGING LOOPBACK READY; no proxy or production change.'
else
  printf '%s\n' 'Run prepare first. No public routing in this script.'
  exit 1
fi
