"""
browserMCP — custom CDP-driven browser MCP server.

Drives a headless Chromium instance (running in Docker) via the Chrome
DevTools Protocol (CDP) over WebSocket. Does NOT use Playwright.

The HTTP MCP exposes a small fixed tool set. Deterministic policy gates each
call and each browser network request before Chromium sends it.
"""

from __future__ import annotations

import asyncio
import os
import json
import sys
from typing import Any, Dict, Optional
from urllib.request import urlopen
from urllib.parse import urlsplit, urlunsplit

import websockets
from mcp.server.fastmcp import FastMCP
from policy import decide, load_policy, request_is_allowed

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CDP_ENDPOINT = os.environ.get("CHROME_CDP_ENDPOINT", "ws://localhost:9222")
STORAGE_STATE_PATH = os.environ.get("STORAGE_STATE_PATH", "sessions/storage-state.json")
RULES_PATH = os.environ.get("RULES_PATH", "rules/rules.json")
# ---------------------------------------------------------------------------
# CDP session
# ---------------------------------------------------------------------------


class CDPSession:
    """A thin client over a Chromium CDP WebSocket."""

    def __init__(self, endpoint: str):
        self.endpoint = endpoint
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._id_counter = 0
        self._pending: Dict[int, asyncio.Future] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self.default_session_id: Optional[str] = None
        self.request_policy: Dict[str, Any] = {}

    async def connect(self) -> None:
        endpoint = await asyncio.to_thread(self._resolve_endpoint, self.endpoint)
        self._ws = await websockets.connect(endpoint, open_timeout=10)
        self._reader_task = asyncio.create_task(self._read_loop())

    @staticmethod
    def _resolve_endpoint(endpoint: str) -> str:
        """Resolve Chromium's browser websocket URL from its HTTP discovery API."""
        parsed = urlsplit(endpoint)
        if parsed.scheme not in {"ws", "wss"}:
            raise ValueError("invalid_cdp_endpoint")
        if parsed.path not in {"", "/"}:
            return endpoint

        discovery_scheme = "https" if parsed.scheme == "wss" else "http"
        discovery_url = urlunsplit((
            discovery_scheme,
            parsed.netloc,
            "/json/version",
            "",
            "",
        ))
        with urlopen(discovery_url, timeout=5) as response:
            discovery = json.load(response)
        websocket_url = discovery.get("webSocketDebuggerUrl")
        if not isinstance(websocket_url, str):
            raise RuntimeError("cdp_discovery_failed")
        websocket_endpoint = urlsplit(websocket_url)
        if websocket_endpoint.scheme not in {"ws", "wss"} or not websocket_endpoint.path.startswith("/devtools/browser/"):
            raise RuntimeError("invalid_cdp_discovery_response")
        return websocket_url

    async def _read_loop(self) -> None:
        assert self._ws is not None
        async for message in self._ws:
            data = json.loads(message)
            rid = data.get("id")
            if rid is not None and rid in self._pending:
                fut = self._pending.pop(rid)
                if "error" in data:
                    fut.set_exception(Exception(data["error"]))
                else:
                    fut.set_result(data.get("result"))
            elif data.get("method") == "Fetch.requestPaused":
                asyncio.create_task(self._handle_paused_request(data))

    async def _handle_paused_request(self, event: Dict[str, Any]) -> None:
        params = event.get("params", {})
        request_id = params.get("requestId")
        request_url = params.get("request", {}).get("url", "")
        if not request_id:
            return
        try:
            if request_is_allowed(self.request_policy, request_url):
                await self.send("Fetch.continueRequest", {"requestId": request_id})
            else:
                await self.send("Fetch.failRequest", {
                    "requestId": request_id,
                    "errorReason": "BlockedByClient",
                })
        except Exception:
            return

    async def send(self, method: str, params: Optional[Dict] = None) -> Any:
        assert self._ws is not None
        self._id_counter += 1
        rid = self._id_counter
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[rid] = fut
        payload = {"id": rid, "method": method}
        if self.default_session_id:
            payload["sessionId"] = self.default_session_id
        if params is not None:
            payload["params"] = params
        await self._ws.send(json.dumps(payload))
        return await fut

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        if self._ws:
            await self._ws.close()


# ---------------------------------------------------------------------------
# Browser automation
# ---------------------------------------------------------------------------


class Browser:
    def __init__(self, cdp: CDPSession):
        self.cdp = cdp
        self.page_id: Optional[str] = None

    async def start(self) -> None:
        # Get the list of pages/targets
        targets = await self.cdp.send("Target.getTargets")
        pages = [
            t
            for t in targets.get("targetInfos", [])
            if t.get("type") == "page"
        ]
        if pages:
            self.page_id = pages[0]["targetId"]
        else:
            # Create a new page
            created = await self.cdp.send("Target.createTarget", {"url": "about:blank"})
            self.page_id = created["targetId"]

        # Attach to the page
        attached = await self.cdp.send(
            "Target.attachToTarget",
            {"targetId": self.page_id, "flatten": True},
        )
        self.cdp.default_session_id = attached["sessionId"]
        await self.cdp.send("Page.enable")
        await self.cdp.send("Runtime.enable")
        await self.cdp.send("DOM.enable")
        await self.cdp.send("Network.enable")
        await self.cdp.send("DOMStorage.enable")
        self.cdp.request_policy = load_policy(RULES_PATH)
        await self.cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})

    async def navigate(self, url: str) -> Dict[str, Any]:
        result = await self.cdp.send("Page.navigate", {"url": url})
        if result.get("errorText"):
            return {"ok": False, "error": "navigation_failed"}
        await asyncio.sleep(1.0)
        return await self.get_page_state()

    async def click(self, selector: str) -> Dict[str, Any]:
        node = await self._query_selector(selector)
        if node is None:
            return {"ok": False, "error": f"selector not found: {selector}"}
        node_id = node["nodeId"]
        await self.cdp.send("DOM.scrollIntoViewIfNeeded", {"nodeId": node_id})
        await self.cdp.send("DOM.dispatchMouseEvent", {
            "type": "mousePressed",
            "x": 0,
            "y": 0,
            "button": "left",
            "clickCount": 1,
        })
        await self.cdp.send("DOM.dispatchMouseEvent", {
            "type": "mouseReleased",
            "x": 0,
            "y": 0,
            "button": "left",
            "clickCount": 1,
        })
        await asyncio.sleep(0.5)
        return await self.get_page_state()

    async def type_text(self, selector: str, text: str) -> Dict[str, Any]:
        node = await self._query_selector(selector)
        if node is None:
            return {"ok": False, "error": f"selector not found: {selector}"}
        node_id = node["nodeId"]
        await self.cdp.send("DOM.focus", {"nodeId": node_id})
        await self.cdp.send("DOM.dispatchKeyEvent", {
            "type": "keyDown",
            "windowsVirtualKeyCode": 0,
            "nativeVirtualKeyCode": 0,
            "text": text,
        })
        await asyncio.sleep(0.3)
        return await self.get_page_state()

    async def screenshot(self) -> Dict[str, Any]:
        result = await self.cdp.send("Page.captureScreenshot", {"format": "png"})
        return {
            "ok": True,
            "screenshot_base64": result.get("data"),
        }

    async def get_page_state(self) -> Dict[str, Any]:
        url = ""
        try:
            # Try to get the current URL via Runtime
            res = await self.cdp.send(
                "Runtime.evaluate",
                {
                    "expression": "window.location.href",
                    "returnByValue": True,
                },
            )
            url = res.get("result", {}).get("value", "")
        except Exception:
            url = ""

        try:
            title_result = await self.cdp.send(
                "Runtime.evaluate",
                {"expression": "document.title", "returnByValue": True},
            )
            title = str(title_result.get("result", {}).get("value", ""))[:160]
        except Exception:
            title = ""

        parsed_url = urlsplit(url)
        safe_url = urlunsplit((parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", ""))

        return {
            "ok": True,
            "url": safe_url,
            "title": title,
        }

    async def _query_selector(self, selector: str) -> Optional[Dict]:
        # Get document
        doc = await self.cdp.send("DOM.getDocument")
        root = doc["root"]
        # Use DOM.querySelector via Runtime is simpler; but DOM has querySelector
        res = await self.cdp.send("DOM.querySelector", {
            "nodeId": root["nodeId"],
            "selector": selector,
        })
        return res.get("nodeId") and await self._get_node(res["nodeId"])

    async def _get_node(self, node_id: int) -> Optional[Dict]:
        res = await self.cdp.send("DOM.describeNode", {"nodeId": node_id})
        return res.get("node")

    async def _find_by_tag(self, node: Dict, tag: str) -> Optional[Dict]:
        if node.get("nodeName", "").lower() == tag:
            return node
        for child in node.get("children", []):
            found = await self._find_by_tag(child, tag)
            if found:
                return found
        return None

    async def _node_text(self, node: Dict) -> str:
        node_id = node.get("nodeId")
        if node_id is None:
            return ""
        res = await self.cdp.send("DOM.getOuterHTML", {"nodeId": node_id})
        return res.get("outerHTML", "")


# ---------------------------------------------------------------------------
# Storage-state injection
# ---------------------------------------------------------------------------


async def inject_storage_state(browser: Browser, path: str) -> None:
    """Read storage state and apply it through the attached CDP page session."""
    if not os.path.exists(path):
        print(f"[browserMCP] storage-state not found at {path}; skipping injection",
              file=sys.stderr)
        return

    with open(path, "r", encoding="utf-8") as f:
        state = json.load(f)

    cdp = browser.cdp
    allowed_hosts = {urlsplit(origin).hostname for origin in load_policy(RULES_PATH)["allowed_origins"]}

    # Apply cookies
    for cookie in state.get("cookies", []):
        cookie_domain = str(cookie.get("domain", "")).lstrip(".").lower()
        if not cookie_domain or cookie_domain not in allowed_hosts:
            raise RuntimeError("session_import_outside_allowed_origin")
        cookie_params = {
            "name": cookie.get("name", ""),
            "value": cookie.get("value", ""),
            "domain": cookie.get("domain", ""),
            "path": cookie.get("path", "/"),
            "secure": cookie.get("secure", False),
            "httpOnly": cookie.get("httpOnly", False),
            "sameSite": cookie.get("sameSite", "Lax"),
        }
        if cookie.get("expires", -1) > 0:
            cookie_params["expires"] = cookie["expires"]
        result = await cdp.send("Network.setCookie", cookie_params)
        if not result.get("success", True):
            raise RuntimeError("session_import_failed")

    # Apply localStorage per origin
    for origin in state.get("origins", []):
        origin_url = origin.get("origin", "")
        if urlsplit(origin_url).hostname not in allowed_hosts:
            raise RuntimeError("session_import_outside_allowed_origin")
        for item in origin.get("localStorage", []):
            await cdp.send("DOMStorage.setDOMStorageItem", {
                "storageId": {
                    "securityOrigin": origin_url,
                    "isLocalStorage": True,
                },
                "key": item.get("name", ""),
                "value": item.get("value", ""),
            })


# ---------------------------------------------------------------------------
# MCP protocol (stdio, JSON-RPC)
# ---------------------------------------------------------------------------


class MCPServer:
    def __init__(self):
        self.browser: Optional[Browser] = None
        self.cdp: Optional[CDPSession] = None
        try:
            self.rules = load_policy(RULES_PATH)
        except Exception:
            self.rules = {}
        self._initialized = False

    # -- lifecycle ---------------------------------------------------------

    async def ensure_browser(self) -> None:
        if self.browser is None:
            self.cdp = CDPSession(CDP_ENDPOINT)
            self.cdp.request_policy = self.rules
            await self.cdp.connect()
            self.browser = Browser(self.cdp)
            await self.browser.start()
            await inject_storage_state(self.browser, STORAGE_STATE_PATH)

    # -- handlers ----------------------------------------------------------

    async def handle_initialize(self, params: Dict) -> Dict:
        self._initialized = True
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {
                    "listChanged": False,
                }
            },
            "serverInfo": {
                "name": "browserMCP",
                "version": "0.1.0",
            },
        }

    async def handle_tools_list(self) -> Dict:
        return {
            "tools": [
                {
                    "name": "browser.navigate",
                    "description": "Navigate to a URL (reviewed before executing).",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "url": {"type": "string"}
                        },
                        "required": ["url"],
                    },
                },
                {
                    "name": "browser.click",
                    "description": "Click an element by CSS selector when policy permits.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "selector": {"type": "string"}
                        },
                        "required": ["selector"],
                    },
                },
                {
                    "name": "browser.type",
                    "description": "Type text into an element by CSS selector (reviewed).",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "selector": {"type": "string"},
                            "text": {"type": "string"}
                        },
                        "required": ["selector", "text"],
                    },
                },
                {
                    "name": "browser.snapshot",
                    "description": "Get the current page URL and title.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                    },
                },
            ]
        }

    async def handle_tools_call(self, params: Dict) -> Dict:
        name = params.get("name", "")
        arguments = params.get("arguments", {})

        schemas = {
            "browser.navigate": {"url"},
            "browser.click": {"selector"},
            "browser.type": {"selector", "text"},
            "browser.snapshot": set(),
        }
        if name not in schemas or not isinstance(arguments, dict) or set(arguments) != schemas[name]:
            return {"ok": False, "blocked": True, "reason": "invalid_tool_or_arguments"}
        if not self.rules:
            return {"ok": False, "blocked": True, "reason": "policy_unavailable"}

        # Navigation policy can be checked before opening the authenticated browser.
        if name == "browser.navigate":
            verdict = decide(self.rules, name, arguments)
            if verdict.verdict != "allow":
                return {"ok": False, "blocked": True, "verdict": verdict.verdict, "reason": verdict.reason}

        await self.ensure_browser()
        assert self.browser is not None

        page_state = await self.browser.get_page_state()
        if name == "browser.navigate":
            verdict = decide(self.rules, name, arguments)
        elif name == "browser.snapshot" and page_state.get("url") == "about:blank":
            verdict = None
        else:
            verdict = decide(self.rules, name, arguments, page_state.get("url", ""))
        if verdict is not None and verdict.verdict != "allow":
            return {
                "ok": False,
                "blocked": True,
                "verdict": verdict.verdict,
                "reason": verdict.reason,
            }

        # Execute.
        if name == "browser.navigate":
            return await self.browser.navigate(arguments["url"])
        if name == "browser.click":
            return await self.browser.click(arguments["selector"])
        if name == "browser.type":
            return await self.browser.type_text(arguments["selector"], arguments["text"])
        if name == "browser.snapshot":
            return page_state

        return {"ok": False, "error": f"unknown tool: {name}"}

_browser_server = MCPServer()
_mcp = FastMCP(
    "browserMCP",
    host="0.0.0.0",
    port=8000,
    json_response=True,
    stateless_http=True,
)


@_mcp.tool()
async def browser_navigate(url: str) -> Dict[str, Any]:
    """Navigate to a configured HTTPS origin."""
    return await _browser_server.handle_tools_call({
        "name": "browser.navigate", "arguments": {"url": url}
    })


@_mcp.tool()
async def browser_click(selector: str) -> Dict[str, Any]:
    """Click an element when the browser policy permits it."""
    return await _browser_server.handle_tools_call({
        "name": "browser.click", "arguments": {"selector": selector}
    })


@_mcp.tool()
async def browser_type(selector: str, text: str) -> Dict[str, Any]:
    """Type into an element when the browser policy permits it."""
    return await _browser_server.handle_tools_call({
        "name": "browser.type", "arguments": {"selector": selector, "text": text}
    })


@_mcp.tool()
async def browser_snapshot() -> Dict[str, Any]:
    """Read the current page URL and title."""
    return await _browser_server.handle_tools_call({
        "name": "browser.snapshot", "arguments": {}
    })


if __name__ == "__main__":
    _mcp.run(transport="streamable-http")
