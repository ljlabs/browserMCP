# browserMCP

A custom, self-hosted browser automation MCP tool built on **Google Chromium in Docker** with **session-state injection** and an **ACP-based safety review agent** that decides whether each browser action is safe before it executes.

This project was built as an alternative to `@playwright/mcp`. Instead of Playwright, we drive Chromium directly via the **Chrome DevTools Protocol (CDP)** inside a headless Docker container. A stored session (`storage-state.json`) and a separate safety rules file (`rules.json`) are injected into the container at startup.

## What's special here

1. **Headless Chromium in Docker** — a full Google Chromium instance running headless, exposing CDP on a port.
2. **storage-state injection** — a `storage-state.json` file (cookies + localStorage, captured from a real browser login) is injected so the agent starts already authenticated to your target site.
3. **rules.json injected with --storage-state** — a separate JSON rules file that defines which browser actions are considered safe.
4. **ACP safety review** — before any browser action executes, another agent (run via ACP, using lean agent) reviews the proposed action, the current browser page state, and the rules to decide **safe or unsafe**. Unsafe actions are blocked.

## Repository layout

```
browserMCP/
├── README.md                 # this file
├── PLAN.md                   # build plan and implementation notes
├── LICENSE
├── .gitignore
├── docker-compose.yml        # orchestrates the Chromium container
├── docker/
│   ├── Dockerfile            # headless Chromium + CDP + entrypoint
│   └── entrypoint.sh         # injects storage-state + rules at startup
├── mcp-tool/                 # custom CDP-based browser MCP server
│   ├── server.py
│   ├── requirements.txt
│   └── config.json
├── sessions/
│   └── storage-state.json.example
├── rules/
│   └── rules.json.example
└── acp-review/
    └── review_agent.py       # lean-agent ACP safety review
```

## Quick start (local)

> GitHub auth is not configured in this environment, so the repo is built locally first. See "Publishing to GitHub" below.

### 1. Build and run the Chromium container

```bash
docker compose up --build
```

This starts headless Chromium with CDP exposed on `http://localhost:9222`.

### 2. Inject your session and rules

The `docker/entrypoint.sh` injects two files at startup:
- `sessions/storage-state.json` — your authenticated session (cookies + localStorage)
- `rules/rules.json` — safety rules

Mount them via `docker-compose.yml` volumes:

```yaml
services:
  chromium:
    volumes:
      - ./sessions/storage-state.json:/etc/browserMCP/storage-state.json:ro
      - ./rules/rules.json:/etc/browserMCP/rules.json:ro
```

### 3. Run the MCP tool

```bash
cd mcp-tool
pip install -r requirements.txt
python server.py
```

The MCP server exposes browser actions (navigate, click, type, screenshot, etc.) over stdio/HTTP. Each action is first sent to the ACP safety reviewer.

### 4. Capture a real session (one-time, on your machine)

The user story uses Playwright only to capture the session — the MCP tool itself does **not** use Playwright:

```bash
npx playwright codegen --save-storage=grocery-auth.json https://your-grocery-site.com
# log in manually, close the window
# grocery-auth.json now holds cookies + localStorage
```

Copy `grocery-auth.json` into `sessions/storage-state.json` (and `chmod 600` it on the server).

## Publishing to GitHub

This workspace is not currently authenticated to GitHub (`gh auth status` reports not logged in). To publish:

```bash
git init
git add .
git commit -m "Initial browserMCP scaffold"
gh repo create browserMCP --public --source=. --remote=origin
git push -u origin main
```

Run `gh auth login` first if you haven't authenticated.

## Safety model

| Layer | What it does |
|-------|--------------|
| `rules.json` | Declarative allow/deny rules for actions, URL patterns, and selectors |
| ACP reviewer agent | Reviews proposed action + current page + rules; returns safe/unsafe |
| Execution gate | Action only runs in Chromium when the reviewer returns `safe` |

See `PLAN.md` for the detailed implementation plan and `acp-review/review_agent.py` for the reviewer integration.
