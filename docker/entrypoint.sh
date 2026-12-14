#!/bin/sh
set -eu

mkdir -p "$CHROME_USER_DATA_DIR"
"$CHROME_BIN" \
  --headless=new \
  --disable-gpu \
  --disable-dev-shm-usage \
  --disable-background-networking \
  --disable-component-update \
  --disable-sync \
  --disable-extensions \
  --disable-default-apps \
  --renderer-process-limit=4 \
  --num-raster-threads=1 \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port="$CDP_PORT" \
  --user-data-dir="$CHROME_USER_DATA_DIR" \
  --no-first-run \
  --no-default-browser-check \
  about:blank &

exec python /app/server.py
