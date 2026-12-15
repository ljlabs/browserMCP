# Arduino UNO Q App Lab integration

The `browser_mcp` Brick starts the prebuilt ARM64 browser container. Include this Brick in the Swarm Agent app to share its Docker network and connect Swarm to `http://browser-mcp:8000/mcp`.

App Lab supports one active app at a time. The standalone Browser MCP entry is available in the app catalog. To run alongside Swarm, add the Brick to the Swarm Agent app and keep Swarm running.

On the UNO Q, open **Swarm Agent** to run both containers. The separate **Browser MCP** catalog entry can remain stopped. Starting it by itself may stop Swarm.

Place the image tag `browsermcp-browser-mcp:unoq-arm64` in the board's Docker engine. The Brick expects `rules.json`, `storage-state.json`, and `seccomp_profile.json` under `/home/arduino/ArduinoApps/browser-mcp/data`. Use an empty storage state until a dedicated account is configured. Restrict access to any real session file.

On a Swarm app without existing Bricks, `sh install-swarm-brick.sh` backs up its manifest, adds the browser Brick, and restarts Swarm. The script stops if an existing Brick configuration needs merging. After startup, register the URL with Swarm and attach it to the intended agent.

Copy `docker/seccomp_profile.json` from the repository to the app's `data` directory before starting. Copy the `.example` files in `data` to their names without `.example` for a fresh test configuration. Keep any real session file private and readable by the container's App Lab user.
