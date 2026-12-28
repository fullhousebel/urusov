#!/usr/bin/env bash
# Switch the domain from static demonstration to the closed, live login screen.
# Run only after the backend and browser smoke checks pass.
set -euo pipefail
umask 077
cd /opt/urusov/current
systemctl is-active --quiet urusov.service
test "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: ffurusov.ru' http://127.0.0.1:8090/api/state)" = 401
release=$(git rev-parse HEAD)
changes=$(git status --porcelain --ignored)
test -z "$changes"
cmp -s deploy/verify_release.py /usr/local/sbin/urusov-verify-release
runuser -u urusov-check -- /usr/bin/python3 -I /usr/local/sbin/urusov-verify-release "$release"
candidate=$(mktemp /etc/caddy/urusov-live.XXXXXX)
trap 'rm -f "$candidate"' EXIT
cat > "$candidate" <<EOF
ffurusov.ru {
    encode gzip
    header {
        X-Robots-Tag "noindex, nofollow"
        Strict-Transport-Security "max-age=31536000"
    }
    request_body {
        max_size 8MB
    }
    respond /version.txt "$release"
    reverse_proxy 127.0.0.1:8090
}
www.ffurusov.ru {
    redir https://ffurusov.ru{uri} permanent
}
EOF
caddy validate --config "$candidate" --adapter caddyfile
cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-live
install -m 0644 "$candidate" /etc/caddy/Caddyfile
if ! systemctl reload caddy; then
 cp -a /etc/caddy/Caddyfile.before-live /etc/caddy/Caddyfile
 systemctl reload caddy
 exit 1
fi
systemctl is-active caddy urusov.service
echo "Live login published, release $release. Owner not created."
# Actual TLS verification follows externally; don't issue user credentials before it passes.
