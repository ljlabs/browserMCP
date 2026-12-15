# browserMCP

🚧 **Work in Progress** — This project is actively under development. Expect breaking changes, missing features, and rough edges. Contributions welcome.

A custom, self-hosted browser automation MCP served over HTTP by Python, using bare Chromium in Docker and direct Chrome DevTools Protocol (CDP) control.

The Python MCP server drives Chromium directly over CDP. The container publishes only the MCP endpoint on host loopback. A stored session (`storage-state.json`) and a separate policy file (`rules.json`) are mounted read-only.

---

## ✨ What's special here

| Feature | What it does |
|---------|--------------|
| **Headless Chromium in Docker** | Full Google Chromium running headless, exposing CDP on a port |
| **storage-state injection** | A `storage-state.json` (cookies + localStorage, captured from a real browser login) is injected so the agent starts already authenticated |
| **rules.json injected with session** | A separate safety-rules file injected alongside the session defines which browser actions are considered safe |
| **Deterministic policy** | Navigation is checked against configured HTTPS origins and protected paths |
| **Plain Chromium** | The MCP tool drives Chromium through CDP with the browser's own sandbox enabled |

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
│   ├── entrypoint.sh         # starts Chromium and the Python MCP server
│   └── seccomp_profile.json  # Docker default profile with Chromium namespace calls enabled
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

This starts headless Chromium and the Python MCP server. The MCP endpoint is `http://127.0.0.1:8000/mcp`. CDP stays inside the container.

The browser worker is capped at one CPU, 768 MiB of memory, and 256 tasks. Chromium's background networking, component updates, sync, extensions, and default apps are disabled; renderer and raster parallelism are limited for this single-page workflow. Increase the Compose limits if a target site exceeds them.

### Arduino UNO Q deployment

The ARM64 image can be built with `docker buildx build --platform linux/arm64 --file docker/Dockerfile --tag browsermcp-browser-mcp:unoq-arm64 --load .`. Use `docker-compose.unoq.yml` on the board to attach the service to Swarm's private `swarm-agent_default` network. Swarm can then reach it at `http://browser-mcp:8000/mcp`; the UNO Q Compose file does not publish a host port. The board profile is capped at 512 MiB and 0.75 CPU. Confirm board memory headroom before starting it alongside Swarm.

For Arduino App Lab, use the [App Lab project and Brick](arduino/README.md). The Browser MCP Brick can run alongside Swarm within the Swarm Agent app.

### 2. Inject your session and rules

Mount your session and rules as read-only volumes via `docker-compose.yml`:

```yaml
services:
  browser-mcp:
    volumes:
      - ./sessions/storage-state.json:/etc/browserMCP/storage-state.json:ro
      - ./rules/rules.json:/etc/browserMCP/rules.json:ro
```

### 3. Connect an MCP client

Add `mcp-tool/config.json` to your MCP client configuration, or connect directly to `http://127.0.0.1:8000/mcp`.

The MCP server exposes `browser.navigate`, `browser.click`, `browser.type`, and `browser.snapshot` over Streamable HTTP. Navigation and browser network requests are restricted to configured HTTPS origins and protected paths. Click and type return `ask` and do not execute until an operator approval flow is implemented. Snapshots omit URL queries and fragments. Session import rejects cookies and local storage outside configured origins.

### 4. Add a session file

Place an authenticated storage-state JSON file at the ignored `sessions/storage-state.json` path. Use a dedicated account and include only cookies and local storage for the configured grocery origin. The container rejects session entries for other domains. Keep the file out of source control.

---

## 🛡️ Safety model

| Layer | What it does |
|-------|--------------|
| `rules.json` | Declarative allow/deny rules for actions, URL patterns, and selectors |
| MCP policy gate | Denies unsupported tools and asks for review on click and type |

See `SAFE-BROWSER-PLAN.md` for the hardening plan. Click and type remain suspended until operator approval is implemented.

---

## 📖 Publishing to GitHub

This repository is ready to publish as a public repo. You'll need to authenticate to GitHub first:

```powershell
gh auth login
gh repo create browserMCP --public --source=. --remote=origin
git push -u origin main
```

If `gh` prompts you, follow the web-device flow to complete authentication.

---

## 🤝 Contributing

This is a work-in-progress project. See `CONTRIBUTING.md` and `PLAN.md` for where help is needed.

## License

MIT License. See `LICENSE`.
