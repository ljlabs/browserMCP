# browserMCP — headless Chromium with Chrome DevTools Protocol (CDP)
#
# Build:
#   docker build -t browserMCP-chromium ./docker
#
# Run (with session + rules injected):
#   docker run -p 9222:9222 \
#     -v ./sessions/storage-state.json:/etc/browserMCP/storage-state.json:ro \
#     -v ./rules/rules.json:/etc/browserMCP/rules.json:ro \
#     browserMCP-chromium

FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy

# Use the Chromium already bundled with the Playwright image so we don't
# need to apt-install a separate browser. Keep it headless and sandbox-free
# for Docker.
ENV CHROME_BIN=/ms-playwright/chromium-*/chrome-linux/chrome
ENV CHROME_USER_DATA_DIR=/data/browser-profile
ENV CDP_PORT=9222
ENV STORAGE_STATE=/etc/browserMCP/storage-state.json
ENV RULES_FILE=/etc/browserMCP/rules.json

# Create profile directory
RUN mkdir -p /data/browser-profile /etc/browserMCP

WORKDIR /app

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Expose CDP port
EXPOSE 9222

ENTRYPOINT ["/entrypoint.sh"]
