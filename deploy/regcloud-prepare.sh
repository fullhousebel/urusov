#!/usr/bin/env bash
# Initial preparation of the live service on Reg.Cloud. Does not publish or create an owner.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
release=$(pwd -P)
test -d "$release/server"
test "$(id -u)" = 0
test -x /opt/urusov/venv/bin/python
test -x /opt/urusov/check-venv/bin/python
# Tests exclusively use disposable databases; never run against the live database.
runuser -u urusov -- /opt/urusov/check-venv/bin/python -B -m unittest -v
install -d -m 0700 /etc/urusov
install -d -m 0700 -o urusov -g urusov /var/lib/urusov
if [ ! -e /etc/urusov/web.env ]; then
 printf '%s\n' 'URUSOV_DB=/var/lib/urusov/warehouse.sqlite3' 'URUSOV_ORIGIN=https://ffurusov.ru' > /etc/urusov/web.env
 chmod 0600 /etc/urusov/web.env
fi
# The owner and admitted users will only be created after HTTPS and consent are ready.
runuser -u urusov -- env URUSOV_DB=/var/lib/urusov/warehouse.sqlite3 /opt/urusov/venv/bin/python -B -m server init
if [ ! -e /opt/urusov/current ]; then
 ln -s "$release" /opt/urusov/current
fi
test "$(readlink -f /opt/urusov/current)" = "$release"
# 8090 leaves the temporary static demonstration service undisturbed.
sed 's/--port 8080/--port 8090/' server/urusov.service > /etc/systemd/system/urusov.service
chmod 0644 /etc/systemd/system/urusov.service
systemctl daemon-reload
systemctl enable --now urusov.service
systemctl is-active urusov.service
# Wait for local app before returning.
for n in $(seq 1 10); do
 if curl --fail --silent --max-time 2 http://127.0.0.1:8090/maket/operations/ >/dev/null; then break; fi
 sleep 1
done
curl --fail --silent --max-time 3 http://127.0.0.1:8090/maket/operations/ >/dev/null
test "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: ffurusov.ru' http://127.0.0.1:8090/api/state)" = 401
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/.git/config)" = 404
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/server/schema.sql)" = 404
echo 'Live service prepared; no owner created; proxy unchanged.'
