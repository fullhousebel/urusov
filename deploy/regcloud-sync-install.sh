#!/usr/bin/env bash
# Install local, conservative auto-deployment. Only release/published is authoritative.
# No GitHub code runs as root. Updates requiring schema/dependency/service changes stop.
set -euo pipefail
umask 022
install -d -m 0755 /opt/urusov/releases
install -o root -g root -m 0755 "$(dirname "$0")/regcloud-preupdate.sh" /usr/local/sbin/urusov-backup-before-update
install -o root -g root -m 0755 "$(dirname "$0")/regcloud-test.sh" /usr/local/sbin/urusov-local-tests
install -o root -g root -m 0644 "$(dirname "$0")/verify_release.py" /usr/local/sbin/urusov-verify-release
if ! id urusov-check >/dev/null 2>&1; then
 useradd --system --no-create-home --shell /usr/sbin/nologin urusov-check
fi
cat > /usr/local/sbin/urusov-release-sync <<'SYNC'
#!/usr/bin/env bash
set -euo pipefail
umask 022
exec 9>/run/lock/urusov-release-sync.lock
flock -n 9 || exit 0
repo=https://github.com/fullhousebel/urusov.git
ref=refs/heads/release/published
old=$(readlink -f /opt/urusov/current)
current=$(git -C "$old" rev-parse HEAD)
target=$(git ls-remote --heads "$repo" "$ref" | cut -f1)
[[ "$target" =~ ^[0-9a-f]{40}$ ]]
if [[ "$target" == "$current" ]]; then
 echo "Current release $current"
 exit 0
fi
new=/opt/urusov/releases/$target
if [[ ! -d "$new" ]]; then
 tmp=$(mktemp -d /opt/urusov/releases/.candidate.XXXXXX)
 trap 'rm -rf "$tmp"' EXIT
 git clone --depth 1 --branch release/published "$repo" "$tmp/release"
 [[ $(git -C "$tmp/release" rev-parse HEAD) == "$target" ]]
 mv "$tmp/release" "$new"
fi
[[ $(git -C "$new" rev-parse HEAD) == "$target" ]]
test ! -L "$new"
changes=$(git -C "$new" status --porcelain --ignored)
test -z "$changes"
# A release must have a compatible schema, environment, and dependency set.
for p in server/schema.sql server/requirements.txt server/requirements-probe.txt server/urusov.service; do
 cmp -s "$old/$p" "$new/$p" || { echo "Manual migration required: $p" >&2; exit 1; }
done
# Changes to backup code/units require a reviewed, separately installed copy.
# Pin the trusted CI entry points and the transitive snapshot/trial imports too.
for p in .github/workflows/release-checks.yml ci/{Dockerfile,check_release.py} \
         deploy/{verify_release.py,regcloud-test.sh,regcloud-preupdate.sh,regcloud-sync-install.sh} \
         server/{__init__.py,core.py,accounts.py,shop_names.py,market_access.py,schema.sql} \
         server/{contracts.py,market_contracts.py,market_reader.py,requirements-probe.txt} tests/requirements.txt \
         server/{backup.py,archive.py,s3store.py,requirements-backup.txt} \
         server/urusov-{backup.service,backup-trial.service,backup-alert@.service,snapshot.service,backup.timer}; do
 cmp -s "/opt/urusov/backup-current/$p" "$new/$p" || { echo "Manual backup/CI review required: $p" >&2; exit 1; }
done
# Only a reviewed, installed verifier may authorise this SHA. No candidate code as root.
runuser -u urusov-check -- /usr/bin/python3 -I /usr/local/sbin/urusov-verify-release "$target"
(cd "$new" && /usr/local/sbin/urusov-local-tests)
[[ $(git ls-remote --heads "$repo" "$ref" | cut -f1) == "$target" ]]
# Stop writes only after the candidate passes. Backup before changing a real database.
systemctl stop urusov.service
restore_old() {
 ln -sfn "$old" /opt/urusov/current.next
 mv -Tf /opt/urusov/current.next /opt/urusov/current
 systemctl start urusov.service
}
trap 'restore_old' ERR
trap 'trap - ERR; restore_old; exit 1' TERM INT HUP
count=$(/opt/urusov/venv/bin/python -c 'import sqlite3; c=sqlite3.connect("file:/var/lib/urusov/warehouse.sqlite3?mode=ro",uri=True); print(c.execute("select count(*) from users").fetchone()[0])')
if [[ "$count" != 0 ]]; then
 # Required independent storage and recorded recovery test; never invent this marker.
 test -s /etc/urusov/backup-restore-verified
 /usr/local/sbin/urusov-backup-before-update
fi
ln -sfn "$new" /opt/urusov/current.next
mv -Tf /opt/urusov/current.next /opt/urusov/current
systemctl start urusov.service
for n in $(seq 1 10); do
 if curl --fail --silent --max-time 1 http://127.0.0.1:8090/maket/operations/ >/dev/null; then break; fi
 sleep 1
done
curl --fail --silent --max-time 3 http://127.0.0.1:8090/maket/operations/ >/dev/null
test "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: ffurusov.ru' http://127.0.0.1:8090/api/state)" = 401
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/.git/config)" = 404
# Replace only the version response and reload. Roll back service if validation fails.
tmpconfig=$(mktemp /etc/caddy/urusov-sync.XXXXXX)
sed "s@respond /version.txt \"[0-9a-f]*\"@respond /version.txt \"$target\"@" /etc/caddy/Caddyfile > "$tmpconfig"
grep -Fq "respond /version.txt \"$target\"" "$tmpconfig"
caddy validate --config "$tmpconfig" --adapter caddyfile
cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-sync
install -m 0644 "$tmpconfig" /etc/caddy/Caddyfile
if ! systemctl reload caddy; then
 cp -a /etc/caddy/Caddyfile.before-sync /etc/caddy/Caddyfile
 systemctl reload caddy
 false
fi
rm -f "$tmpconfig"
trap - ERR TERM INT HUP
echo "Published $target"
SYNC
chmod 0755 /usr/local/sbin/urusov-release-sync
cat > /etc/systemd/system/urusov-release-sync.service <<'EOF'
[Unit]
Description=URUSOV approved GitHub release synchronisation
OnFailure=urusov-backup-alert@%n.service
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/urusov-release-sync
TimeoutStartSec=60min
TimeoutStopSec=3min
EOF
cat > /etc/systemd/system/urusov-release-sync.timer <<'EOF'
[Unit]
Description=Check for approved URUSOV release

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min
Unit=urusov-release-sync.service

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
if [[ "${1:-}" == "--install-only" ]]; then exit 0; fi
systemctl start urusov-release-sync.service
systemctl enable --now urusov-release-sync.timer
systemctl is-active urusov-release-sync.timer
