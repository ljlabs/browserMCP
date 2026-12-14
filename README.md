# browserMCP

🚧 **Work in Progress** — This project is actively under development. Expect breaking changes, missing features, and rough edges. Contributions welcome.

A custom, self-hosted browser automation MCP tool built on **Google Chromium in Docker** with **session-state injection** and an **ACP-based safety review agent** that decides whether each browser action is safe before it executes.

Built as an alternative to `@playwright/mcp`. Instead of Playwright, we drive Chromium directly via the **Chrome DevTools Protocol (CDP)** inside a headless Docker container. A stored session (`storage-state.json`) and a separate safety rules file (`rules.json`) are injected into the container at startup.

---

## ✨ What's special here

| Feature | What it does |
|---------|--------------|
| **Headless Chromium in Docker** | Full Google Chromium running headless, exposing CDP on a port |
| **storage-state injection** | A `storage-state.json` (cookies + localStorage, captured from a real browser login) is injected so the agent starts already authenticated |
| **rules.json injected with session** | A separate safety-rules file injected alongside the session defines which browser actions are considered safe |
| **ACP safety review** | Before any browser action executes, another agent (via ACP, lean agent) reviews the proposed action, the current page, and the rules to decide **safe or unsafe**. Unsafe actions are blocked |
| **No Playwright at runtime** | The MCP tool drives Chromium via raw CDP/WebSocket. Playwright is only used to *capture* the initial session on your own machine |

---

## 📦 Repository layout

```
browserMCP/
├── README.md                 # this file
├── PLAN.md                   # build plan and implementation notes
├── CONTRIBUTING.md           # how to contribute
├── LICENSE                   # MIT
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

---

## 🚀 Quick start (local)

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and Docker Compose
- Python 3.9+

### 1. Build and run the Chromium container

```bash
docker compose up --build
```

This starts headless Chromium with CDP exposed on `http://localhost:9222`.

### 2. Inject your session and rules

Mount your session and rules as read-only volumes via `docker-compose.yml`:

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

The MCP server exposes browser actions (`navigate`, `click`, `type`, `screenshot`, `get_page_state`) over stdio. Each mutating action is first sent to the ACP safety reviewer.

### 4. Capture a real session (one-time, on your machine)

The MCP tool itself does **not** use Playwright. Use Playwright only to capture your initial authenticated session:

```bash
npx playwright codegen --save-storage=grocery-auth.json https://your-grocery-site.com
# Log in manually, close the window
# grocery-auth.json now holds cookies + localStorage
```

Copy `grocery-auth.json` into `sessions/storage-state.json` and restrict permissions (`chmod 600` on the server).

---

## 🛡️ Safety model

| Layer | What it does |
|-------|--------------|
| `rules.json` | Declarative allow/deny rules for actions, URL patterns, and selectors |
| ACP reviewer agent | Reviews proposed action + current page + rules; returns `safe`/`unsafe` |
| Execution gate | Action only runs in Chromium when the reviewer returns `safe` |

See `PLAN.md` for the implementation plan and `acp-review/review_agent.py` for the reviewer integration.

---

## 📖 Publishing to GitHub

This repository is ready to publish as a public repo. You'll need to authenticate to GitHub first:

```powershell
gh auth login
cd D:\workspace\browserMCP
gh repo create browserMCP --public --source=. --remote=origin
git push -u origin main
```

If `gh` prompts you, follow the web-device flow to complete authentication.

---

## 🤝 Contributing

This is a work-in-progress project. See `CONTRIBUTING.md` and `PLAN.md` for where help is needed.

## License

MIT License. See `LICENSE`.
