#!/bin/sh
set -eu

browser="$HOME/ArduinoApps/browser-mcp"
swarm="$HOME/ArduinoApps/swarm-agent"
backup="$browser/data/swarm-app.yaml.before-browser-mcp"
brick="$swarm/bricks/browser_mcp"

test -f "$swarm/app.yaml"
test -f "$browser/bricks/browser_mcp/brick_config.yaml"
test ! -e "$brick"
if grep -q '^bricks:' "$swarm/app.yaml"; then
    echo 'Swarm already declares Bricks. Merge the browser_mcp entry manually.' >&2
    exit 1
fi

if [ -e "$backup" ]; then
    cmp -s "$backup" "$swarm/app.yaml" || { echo 'Swarm manifest changed since backup.' >&2; exit 1; }
else
    cp -p "$swarm/app.yaml" "$backup"
fi
mkdir -p "$swarm/bricks"
cp -R "$browser/bricks/browser_mcp" "$brick"
printf '\nbricks:\n  - browser_mcp: {}\n' >> "$swarm/app.yaml"

if ! arduino-app-cli app stop "$swarm"; then
    cp -p "$backup" "$swarm/app.yaml"
    mv "$brick" "$browser/data/browser-mcp-brick.failed-$(date +%s)"
    echo 'Swarm could not be stopped. The previous manifest was restored.' >&2
    exit 1
fi
sleep 3
if ! arduino-app-cli app start "$swarm"; then
    echo 'Swarm restart failed. Restoring its previous app manifest.' >&2
    cp -p "$backup" "$swarm/app.yaml"
    mv "$brick" "$browser/data/browser-mcp-brick.failed-$(date +%s)"
    arduino-app-cli app start "$swarm"
    exit 1
fi
