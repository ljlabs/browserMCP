"""
browserMCP — custom CDP-driven browser MCP server.

Drives a headless Chromium instance (running in Docker) via the Chrome
DevTools Protocol (CDP) over WebSocket. Does NOT use Playwright.

Each mutating browser action is first sent to an ACP safety reviewer agent
(lean agent) which reviews the proposed action, the current page, and the
rules.json rule set before the action is allowed to execute.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import uuid
from typing import Any, Dict, Optional

import websockets

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CDP_ENDPOINT = os.environ.get("CHROME_CDP_ENDPOINT", "ws://localhost:9222")
STORAGE_STATE_PATH = os.environ.get("STORAGE_STATE_PATH", "sessions/storage-state.json")
RULES_PATH = os.environ.get("RULES_PATH", "rules/rules.json")
REVIEW_AGENT_CMD = os.environ.get(
    "REVIEW_AGENT_CMD", "python acp-review/review_agent.py"
)

# Actions that are always sent to the reviewer before executing.
REVIEW_REQUIRED = {"navigate", "click", "type"}

# Actions that are auto-approved (read-only / safe by default).
AUTO_APPROVE = {"screenshot", "get_page_state"}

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

    async def connect(self) -> None:
        self._ws = await websockets.connect(self.endpoint)
        self._reader_task = asyncio.create_task(self._read_loop())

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

    async def send(self, method: str, params: Optional[Dict] = None) -> Any:
        assert self._ws is not None
        self._id_counter += 1
        rid = self._id_counter
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[rid] = fut
        payload = {"id": rid, "method": method}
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
        await self.cdp.send(
            "Target.attachToTarget",
            {"targetId": self.page_id, "flatten": True},
        )
        await self.cdp.send("Page.enable")
        await self.cdp.send("Runtime.enable")
        await self.cdp.send("DOM.enable")

    async def navigate(self, url: str) -> Dict[str, Any]:
        await self.cdp.send("Page.navigate", {"url": url})
        # Wait for load
        await self.cdp.send("Page.loadEventFired", {}) if False else None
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
        title = ""
        try:
            tree = await self.cdp.send("DOM.getDocument")
            root = tree["root"]
            title_node = await self._find_by_tag(root, "title")
            if title_node:
                title = await self._node_text(title_node)
        except Exception:
            title = ""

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

        return {
            "ok": True,
            "url": url,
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
    """Read a Playwright storage-state.json and apply cookies + localStorage via CDP."""
    if not os.path.exists(path):
        print(f"[browserMCP] storage-state not found at {path}; skipping injection",
              file=sys.stderr)
        return

    with open(path, "r", encoding="utf-8") as f:
        state = json.load(f)

    cdp = browser.cdp

    # Apply cookies
    for cookie in state.get("cookies", []):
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
        try:
            await cdp.send("Network.setCookie", cookie_params)
        except Exception as e:
            print(f"[browserMCP] failed to set cookie {cookie.get('name')}: {e}",
                  file=sys.stderr)

    # Apply localStorage per origin
    for origin in state.get("origins", []):
        origin_url = origin.get("origin", "")
        for item in origin.get("localStorage", []):
            try:
                await cdp.send("DOM.setItem", {
                    "key": item.get("name", ""),
                    "value": item.get("value", ""),
                })
            except Exception as e:
                print(f"[browserMCP] failed to set localStorage {item.get('name')}: {e}",
                      file=sys.stderr)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


def load_rules(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {"allow": {}, "deny": {}, "require_review_for": [], "auto_approve": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# ACP safety reviewer
# ---------------------------------------------------------------------------


async def review_action(
    action: str,
    params: Dict[str, Any],
    page_state: Dict[str, Any],
    rules: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Call the ACP safety reviewer agent (lean agent) to decide if an action is safe.

    Returns {"safe": bool, "reason": str}.
    """
    # Auto-approve read-only actions without invoking the reviewer.
    if action in AUTO_APPROVE:
        return {"safe": True, "reason": "auto-approved read-only action"}

    payload = {
        "action": action,
        "params": params,
        "page_state": page_state,
        "rules": rules,
    }

    # Invoke the reviewer agent over ACP. For now we shell out to the
    # configured review agent command, passing the payload as JSON on stdin.
    try:
        proc = await asyncio.create_subprocess_exec(
            *REVIEW_AGENT_CMD.split(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate(
            input=json.dumps(payload).encode()
        )
        if proc.returncode != 0:
            return {
                "safe": False,
                "reason": f"reviewer exited {proc.returncode}: {stderr.decode()[:200]}",
            }
        result = json.loads(stdout.decode())
        return {
            "safe": bool(result.get("safe", False)),
            "reason": result.get("reason", "no reason provided"),
        }
    except Exception as e:
        return {"safe": False, "reason": f"reviewer invocation failed: {e}"}


# ---------------------------------------------------------------------------
# MCP protocol (stdio, JSON-RPC)
# ---------------------------------------------------------------------------


class MCPServer:
    def __init__(self):
        self.browser: Optional[Browser] = None
        self.cdp: Optional[CDPSession] = None
        self.rules = load_rules(RULES_PATH)
        self._initialized = False

    # -- lifecycle ---------------------------------------------------------

    async def ensure_browser(self) -> None:
        if self.browser is None:
            self.cdp = CDPSession(CDP_ENDPOINT)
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
                    "description": "Click an element by CSS selector (reviewed).",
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
                    "name": "browser.screenshot",
                    "description": "Capture a screenshot of the current page.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                    },
                },
                {
                    "name": "browser.get_page_state",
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

        await self.ensure_browser()
        assert self.browser is not None

        # Read-only actions: no review needed.
        if name in ("browser.screenshot", "browser.get_page_state"):
            if name == "browser.screenshot":
                return await self.browser.screenshot()
            return await self.browser.get_page_state()

        # Mutating actions: review first.
        page_state = await self.browser.get_page_state()
        review = await review_action(name, arguments, page_state, self.rules)
        if not review.get("safe"):
            return {
                "ok": False,
                "blocked": True,
                "reason": review.get("reason", "unsafe action"),
                "page_state": page_state,
            }

        # Execute.
        if name == "browser.navigate":
            return await self.browser.navigate(arguments["url"])
        if name == "browser.click":
            return await self.browser.click(arguments["selector"])
        if name == "browser.type":
            return await self.browser.type_text(arguments["selector"], arguments["text"])

        return {"ok": False, "error": f"unknown tool: {name}"}

    # -- stdio loop --------------------------------------------------------

    async def run(self) -> None:
        loop = asyncio.get_event_loop()
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        await loop.connect_read_pipe(lambda: protocol, sys.stdin)
        writer = sys.stdout

        while True:
            line = await reader.readline()
            if not line:
                break
            line = line.decode().strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            method = msg.get("method", "")
            params = msg.get("params", {}) or {}
            rid = msg.get("id")

            try:
                if method == "initialize":
                    result = await self.handle_initialize(params)
                elif method == "tools/list":
                    result = await self.handle_tools_list()
                elif method == "tools/call":
                    result = await self.handle_tools_call(params)
                else:
                    raise Exception(f"unknown method: {method}")
                response = {"jsonrpc": "2.0", "result": result}
            except Exception as e:
                response = {
                    "jsonrpc": "2.0",
                    "error": {"code": -32603, "message": str(e)},
                }
            if rid is not None:
                response["id"] = rid
            writer.write(json.dumps(response) + "\n")
            writer.flush()


async def main() -> None:
    server = MCPServer()
    await server.run()


if __name__ == "__main__":
    asyncio.run(main())
