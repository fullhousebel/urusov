# The build context consists only of the three reviewed requirements files.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
RUN apt-get update && apt-get install -y --no-install-recommends \
    git gnupg openssl chromium fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY server/ /requirements/server/
COPY tests/ /requirements/tests/
RUN --mount=type=secret,id=ca,required=true python -m pip install --cert /run/secrets/ca --only-binary=:all: --no-cache-dir -r /requirements/tests/requirements.txt \
    && python -m pip check
WORKDIR /src
# The real pre-update guard invokes /usr/bin/python3 -I explicitly.
RUN ln -s /usr/local/bin/python3 /usr/bin/python3
RUN useradd --uid 10001 --no-create-home check && git config --system safe.directory /src
USER check
