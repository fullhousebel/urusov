#!/usr/bin/env bash
# Manual, reviewed installation only. Does not publish or start the timer.
set -euo pipefail
umask 022
test "$(id -u)" = 0
id urusov >/dev/null
release=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$release"
test "$(git rev-parse HEAD)" = "${1:?expected full reviewed commit}"
git diff --quiet HEAD -- server deploy tests
test -z "$(git ls-files --others --exclude-standard -- server deploy tests)"
test "$(stat -c '%u' "$release")" = 0
if ! id urusov-s3 >/dev/null 2>&1; then
 useradd --system --user-group --no-create-home --shell /usr/sbin/nologin urusov-s3
fi
if ! id urusov-check >/dev/null 2>&1; then
 useradd --system --no-create-home --shell /usr/sbin/nologin urusov-check
fi
install -d -m 0700 /etc/urusov
install -d -o urusov -g urusov-s3 -m 2750 /var/lib/urusov-outbox
install -d -o urusov-s3 -g urusov-s3 -m 0700 /var/lib/urusov-s3
for file in backup.env recipient.asc s3.credentials; do
 test -s "/etc/urusov/$file"
 test "$(stat -c '%u:%a' "/etc/urusov/$file")" = 0:600
done
/opt/urusov/backup-venv/bin/python -B -c 'import boto3, pydantic'
runuser -u urusov-check -- /opt/urusov/check-venv/bin/python -B -m unittest -v
for unit in urusov-release-sync.timer urusov-release-sync.service urusov-backup.timer urusov-backup.service urusov-snapshot.service urusov-backup-trial.service; do
 if systemctl is-active --quiet "$unit"; then
  echo "Busy: $unit" >&2
  exit 1
 fi
done
ln -sfn "$release" /opt/urusov/backup-current.next
mv -Tf /opt/urusov/backup-current.next /opt/urusov/backup-current
install -m 0644 server/urusov-{snapshot.service,backup.service,backup.timer,backup-alert@.service,backup-trial.service} /etc/systemd/system/
bash deploy/regcloud-sync-install.sh --install-only
systemd-analyze verify /etc/systemd/system/urusov-{snapshot.service,backup.service,backup.timer,backup-alert@.service,backup-trial.service,release-sync.service,release-sync.timer}
echo "Installed only. Check mail and run the isolated restore drill before enabling timers."
