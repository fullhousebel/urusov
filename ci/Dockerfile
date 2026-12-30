# The build context consists only of the four reviewed requirements files.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
RUN apt-get update && apt-get install -y --no-install-recommends \
    git gnupg openssl caddy chromium fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY server/ /requirements/server/
COPY tests/ /requirements/tests/
RUN --mount=type=secret,id=ca,required=true --mount=type=tmpfs,target=/tmp/wheels \
    set -eu; \
    python -m pip download --cert /run/secrets/ca --only-binary=:all: --require-hashes --no-cache-dir \
        -d /tmp/wheels -r /requirements/tests/requirements.txt; \
    for name in requirements requirements-backup requirements-probe; do \
        python -m venv "/opt/$name"; \
        "/opt/$name/bin/python" -m pip install --no-index --find-links=/tmp/wheels \
            --only-binary=:all: --require-hashes -r "/requirements/server/$name.txt"; \
        "/opt/$name/bin/python" -m pip check; \
    done; \
    python -m pip install --no-index --find-links=/tmp/wheels --only-binary=:all: \
        --require-hashes -r /requirements/tests/requirements.txt; \
    python -m pip check; \
    python -W error::DeprecationWarning -c 'import httpx2; from starlette.testclient import TestClient; assert issubclass(TestClient, httpx2.Client)'
WORKDIR /src
# The real pre-update guard invokes /usr/bin/python3 -I explicitly.
RUN ln -s /usr/local/bin/python3 /usr/bin/python3
RUN useradd --uid 10001 --no-create-home check && git config --system safe.directory /src
USER check
