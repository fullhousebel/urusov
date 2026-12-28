#!/usr/bin/env bash
# Extra local checks only. The mandatory full-history suites run in GitHub Actions.
set -euo pipefail
test "$(id -u)" = 0
if ! id urusov-check >/dev/null 2>&1; then
 useradd --system --no-create-home --shell /usr/sbin/nologin urusov-check
fi
python=/opt/urusov/check-venv/bin/python
args=(unittest -v)
envs=()
if [[ $# == 1 ]]; then
 test -x "$1"
 args=(tests.browser)
 envs=("CHROMIUM=$1")
fi
exec systemd-run --quiet --wait --pipe --collect --uid=urusov-check \
  --working-directory="$(pwd -P)" -p PrivateNetwork=yes -p PrivateTmp=yes \
  -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes \
  -p 'InaccessiblePaths=-/var/lib/urusov -/var/lib/urusov-s3 -/var/lib/urusov-outbox -/etc/urusov -/run/docker.sock' \
  /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 AWS_EC2_METADATA_DISABLED=true \
  PYTHONDONTWRITEBYTECODE=1 "${envs[@]}" /bin/bash -ec '
   umask 077
   export HOME=$(mktemp -d)
   export GNUPGHOME="$HOME/gpg"
   mkdir "$GNUPGHOME"
   exec "$@"
  ' check "$python" -B -m "${args[@]}"
