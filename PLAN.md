# Build Plan — browserMCP

## Status

🚧 **Work in progress** — initial scaffold complete, ready for GitHub publication.

## Goal

Set up a new GitHub repo for a custom browser MCP tool that:
1. Runs Google Chromium headless in a Docker container.
2. Injects a `storage-state.json` session file (cookies + localStorage) so the browser starts authenticated.
3. Injects a separate `rules.json` safety-rules file alongside the session.
4. Drives the browser via CDP (no Playwright in the MCP tool).
5. Before each action, calls another agent over ACP (lean agent) to review the action, the page, and the rules, returning safe/unsafe.

## Phases

### Phase 1 — Scaffold + docs (done in this session)
- [x] Create repo directory structure
- [x] Write README.md (purpose, layout, quick start, GitHub publish steps, safety model)
- [x] Write PLAN.md (this document)
- [x] Create `.gitignore` and `LICENSE`

### Phase 2 — Docker Chromium with CDP
- [ ] `docker/Dockerfile`: headless Chromium, `--remote-debugging-port=9222`, `--no-sandbox`, `--disable-gpu`
- [ ] `docker/entrypoint.sh`: copy injected `storage-state.json` and `rules.json` into place, launch Chromium with `--user-data-dir` preloaded from storage state
- [ ] `docker-compose.yml`: expose port 9222, mount sessions + rules read-only

### Phase 3 — Session + rules files
- [ ] `sessions/storage-state.json.example` — example cookies + localStorage shape
- [ ] `rules/rules.json.example` — example allow/deny rules (URL patterns, selectors, action types)

### Phase 4 — Custom CDP-based MCP tool (`mcp-tool/`)
- [ ] `requirements.txt`: python deps (websockets, etc.)
- [ ] `server.py`: stdio MCP server implementing browser actions via CDP:
  - `browser.navigate`, `browser.click`, `browser.type`, `browser.screenshot`, `browser.get_page_state`
- [ ] `config.json`: MCP server config (command + args)
- [ ] Each action sends a safety-review request before executing

### Phase 5 — ACP safety review agent (`acp-review/`)
- [ ] `review_agent.py`: lean-agent integration that:
  - receives proposed action + current page snapshot + rules
  - invokes lean agent over ACP to review
  - returns `safe` / `unsafe` + reason
- [ ] Wire the review gate into `mcp-tool/server.py`

### Phase 6 — GitHub publication
- [ ] `gh auth login` (user must authenticate)
- [ ] `git init`, `git add`, `git commit`
- [ ] `gh repo create browserMCP --public --source=. --remote=origin`
- [ ] `git push -u origin main`

## Design notes

- The user explicitly said "not use playwright we will build our own" — the MCP tool drives Chromium via raw CDP/WebSocket, not Playwright.
- Playwright is mentioned only as the recommended way to *capture* the initial `storage-state.json` on the user's own machine (visible browser, manual login).
- `rules.json` is injected with the same mechanism as `--storage-state` (read-only volume mount into the container).
- The safety reviewer is a separate agent invoked over ACP; for now "use lean agent to run it."

## Open questions / handoff items

- GitHub credentials are not configured in this environment (`gh auth status` = not logged in). Repo creation/push must be completed by the user or a later agent with `gh auth login`.
- Docker availability in this shell was not confirmed (`docker` not on PATH in the checked locations). The Dockerfiles/compose are written so they can be built where Docker is available.
- The exact ACP/lean-agent invocation mechanism needs the target lean-agent endpoint; `acp-review/review_agent.py` is written as a configurable scaffold.
