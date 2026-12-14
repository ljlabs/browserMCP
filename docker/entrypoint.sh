#!/usr/bin/env bash
# entrypoint.sh — launch headless Chromium with CDP, injecting storage-state + rules.
#
# Injected at runtime via read-only volume mounts:
#   /etc/browserMCP/storage-state.json   (cookies + localStorage, Playwright format)
#   /etc/browserMCP/rules.json           (safety rules for the MCP tool)
#
# We make the storage-state available inside the Chromium profile so the
# MCP tool (mcp-tool/) can read it and apply cookies/localStorage via CDP
# after the browser starts. Then we start Chromium with remote debugging
# enabled on $CDP_PORT.

set -euo pipefail

STORAGE_STATE="${STORAGE_STATE:-/etc/browserMCP/storage-state.json}"
RULES_FILE="${RULES_FILE:-/etc/browserMCP/rules.json}"
USER_DATA_DIR="${CHROME_USER_DATA_DIR:-/data/browser-profile}"
CDP_PORT="${CDP_PORT:-9222}"

# Make sure the profile dir exists
mkdir -p "$USER_DATA_DIR"

# Copy the injected rules file into the profile so the MCP tool / reviewer can
# locate it inside the container (read-only source, writable copy for reference).
if [ -f "$RULES_FILE" ]; then
  cp "$RULES_FILE" "$USER_DATA_DIR/rules.json"
  echo "[entrypoint] rules.json injected -> $USER_DATA_DIR/rules.json"
else
  echo "[entrypoint] WARNING: $RULES_FILE not found; proceeding without rules"
fi

# If a storage-state.json is provided, make it available inside the profile.
# Playwright storage-state is JSON with 'cookies' and 'origins' keys.
# Chromium does not consume this format directly; the MCP tool reads it and
# applies cookies/localStorage via CDP after the browser starts.
if [ -f "$STORAGE_STATE" ]; then
  echo "[entrypoint] storage-state.json found at $STORAGE_STATE"
  cp "$STORAGE_STATE" "$USER_DATA_DIR/storage-state.json"
  echo "[entrypoint] storage-state.json copied -> $USER_DATA_DIR/storage-state.json"
else
  echo "[entrypoint] WARNING: $STORAGE_STATE not found; browser starts unauthenticated"
fi

# Launch Chromium headless with remote debugging.
# --no-sandbox is required for running as root inside Docker.
exec chromium-browser \
  --headless=new \
  --no-sandbox \
  --disable-gpu \
  --disable-dev-shm-usage \
  --remote-debugging-address=0.0.0.0 \
  --remote-debugging-port="$CDP_PORT" \
  --user-data-dir="$USER_DATA_DIR" \
  --no-first-run \
  --no-default-browser-check \
  about:blank
