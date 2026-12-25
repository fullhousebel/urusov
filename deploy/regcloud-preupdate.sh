#!/usr/bin/env bash
# Reviewed local helper. Run as root only after stopping application writes.
set -euo pipefail
umask 077
cd /etc/urusov
test -s backup-restore-verified
# This receipt is created by the operator only after an off-host recovery drill.
# Do not accept the previous mount marker or one for a different destination/key.
test "$(stat -c %u:%a backup-restore-verified)" = 0:600
cmp -s backup-restore-verified <(sha256sum backup.env recipient.asc)
test "$(systemctl show -p ActiveState --value urusov.service)" = inactive
test "$(systemctl is-active urusov-backup.timer)" = active
request=/run/urusov-backup-request
challenge=$(cat /proc/sys/kernel/random/uuid)
trap 'rm -f "$request"' EXIT
printf '%s\n' "$challenge" > "$request"
chmod 0644 "$request"
# A concurrent timer may have started before the stop. In that case the
# previous receipt cannot satisfy this run, even if systemctl returns zero.
systemctl start urusov-backup.service
runuser -u urusov-s3 -- /usr/bin/python3 -I - "$challenge" <<'PY'
import json,re,sys
from pathlib import Path
try:
    r=json.loads(Path('/var/lib/urusov-s3/last.json').read_text())
    ok=(r['challenge']==sys.argv[1] and r['trial'] is False
        and re.fullmatch(r'urusov-\d{8}T\d{6}Z-[a-f0-9]{24}-\d{1,10}-[a-f0-9]{64}\.gpg',r['name'])
        and re.fullmatch('[a-f0-9]{64}',r['sha256'])
        and r['name'].endswith(f"-{r['size']}-{r['sha256']}.gpg")
        and r['bytes']>=r['size']>0 and r['objects']>=1)
except Exception:
    ok=False
if not ok:
    sys.exit('Missing verified S3 receipt for this update')
PY
