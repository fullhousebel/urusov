#!/usr/bin/env bash
# Manual staging-only reverse proxy install. Keep live routes byte-for-byte unchanged.
set -euo pipefail
umask 077
[[ $(id -u) == 0 && $(hostname -s) == cv8543105 ]]
readonly host=test.ffurusov.ru
readonly config=/etc/caddy/Caddyfile
readonly backup=/etc/caddy/Caddyfile.before-stage-dec26
readonly sha=e48d5d10c769a6ac528e30b84dd79c8e43e7f111
readonly prodsha="$(git -C /opt/urusov/current rev-parse HEAD)"
[[ ! -e "$backup" ]]
! grep -Fq "$host" "$config"
systemctl is-active --quiet urusov-stage.service
systemctl is-active --quiet urusov.service
systemctl is-active --quiet caddy.service
curl -fsS -H "Host: $host" http://127.0.0.1:8091/maket/operations/ >/dev/null
# Require the existing production endpoint to work locally with valid TLS before changes.
old="$(curl -fsS --noproxy '*' --resolve ffurusov.ru:443:127.0.0.1 https://ffurusov.ru/version.txt)"
[[ "$old" == "$prodsha" ]]
draft=$(mktemp /etc/caddy/urusov-stage.XXXXXX)
trap 'rm -f "$draft"' EXIT
cat "$config" > "$draft"
cat >> "$draft" <<EOF

$host {
    encode gzip
    header {
        X-Robots-Tag "noindex, nofollow"
        Strict-Transport-Security "max-age=31536000"
    }
    request_body {
        max_size 8MB
    }
    respond /version.txt "$sha"
    reverse_proxy 127.0.0.1:8091
}
EOF
caddy validate --config "$draft" --adapter caddyfile
cp -a "$config" "$backup"
# Roll back only our append if reload or existing HTTPS health check fails.
trap 'cp -a "$backup" "$config"; systemctl reload caddy; rm -f "$draft"; exit 1' ERR
install -m 0644 "$draft" "$config"
systemctl reload caddy
[[ $(curl -fsS --noproxy '*' --resolve ffurusov.ru:443:127.0.0.1 https://ffurusov.ru/version.txt) == "$old" ]]
[[ $(git -C /opt/urusov/current rev-parse HEAD) == "$prodsha" ]]
systemctl is-active --quiet urusov.service
systemctl is-active --quiet urusov-stage.service
trap - ERR
echo 'STAGING ROUTE INSTALLED; unchanged live SHA and verified live TLS endpoint.'
echo 'Verify the new TLS endpoint independently before handing out test credentials.'
