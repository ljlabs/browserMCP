FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    CHROME_BIN=/usr/bin/chromium \
    CHROME_USER_DATA_DIR=/data/browser-profile \
    CDP_PORT=9222 \
    STORAGE_STATE=/etc/browserMCP/storage-state.json \
    RULES_FILE=/etc/browserMCP/rules.json \
    RULES_PATH=/etc/browserMCP/rules.json \
    STORAGE_STATE_PATH=/etc/browserMCP/storage-state.json \
    CHROME_CDP_ENDPOINT=ws://127.0.0.1:9222

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium chromium-sandbox ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 browser \
    && mkdir -p /data/browser-profile /etc/browserMCP /app \
    && chown -R browser:browser /data/browser-profile /app

WORKDIR /app
COPY mcp-tool/server.py mcp-tool/policy.py mcp-tool/requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh

USER browser
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
