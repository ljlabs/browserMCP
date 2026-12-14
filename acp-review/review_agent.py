"""
acp-review/review_agent.py — ACP safety review agent for browserMCP.

Invoked by the MCP tool (mcp-tool/server.py) before each mutating browser
action. Receives a JSON payload on stdin:

  {
    "action": "browser.click",
    "params": {"selector": "button#checkout"},
    "page_state": {"url": "...", "title": "..."},
    "rules": { ... rules.json ... }
  }

Returns JSON on stdout:

  {"safe": true|false, "reason": "..."}

Modes:
  1. ACP mode (default when ACP_REVIEW_ENDPOINT or LEAN_AGENT_CMD is set):
     forwards the review request to another agent over ACP (lean agent).
  2. Local fallback mode (no endpoint configured): evaluates the action
     against rules.json locally so the tool is usable offline / for testing.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any, Dict

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
ACP_REVIEW_ENDPOINT = os.environ.get("ACP_REVIEW_ENDPOINT", "")
LEAN_AGENT_CMD = os.environ.get("LEAN_AGENT_CMD", "")
RULES_PATH = os.environ.get("RULES_PATH", "rules/rules.json")


def load_rules() -> Dict[str, Any]:
    try:
        with open(RULES_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _matches_pattern(value: str, pattern: str) -> bool:
    """Simple glob match where * matches anything."""
    import re
    regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
    return bool(re.match(regex, value))


def local_review(action: str, params: Dict[str, Any],
                 page_state: Dict[str, Any], rules: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate the action against rules locally. Used as offline fallback."""
    allow = rules.get("allow", {})
    deny = rules.get("deny", {})
    require_review = set(rules.get("require_review_for", []))
    auto_approve = set(rules.get("auto_approve", []))

    # Map tool names to action types.
    action_type = action.replace("browser.", "")

    # Auto-approve read-only actions.
    if action_type in auto_approve:
        return {"safe": True, "reason": f"{action_type} is auto-approved"}

    # Deny-list check on URL patterns.
    url = (page_state or {}).get("url", "")
    for pat in deny.get("url_patterns", []):
        if _matches_pattern(url, pat):
            return {
                "safe": False,
                "reason": f"URL matches deny pattern: {pat}",
            }

    # Deny-list check on selectors.
    selector = params.get("selector", "") or params.get("text", "")
    for pat in deny.get("selectors", []):
        if pat in selector:
            return {
                "safe": False,
                "reason": f"selector matches deny pattern: {pat}",
            }

    # Keyword scan on page title/content.
    haystack = " ".join([
        str((page_state or {}).get("url", "")),
        str((page_state or {}).get("title", "")),
        str(selector),
        str(params.get("text", "")),
    ]).lower()
    for kw in deny.get("keywords_in_page", []):
        if kw.lower() in haystack:
            return {
                "safe": False,
                "reason": f"page contains deny keyword: {kw}",
            }

    # If the action type requires review and isn't on an explicit allow list,
    # allow by default in local fallback (the real decision happens over ACP).
    allowed_types = set(allow.get("action_types", []))
    if action_type in allowed_types or action_type not in require_review:
        return {"safe": True, "reason": f"{action_type} permitted by local rules"}

    return {"safe": False, "reason": f"{action_type} not covered by local allow rules"}


async def acp_review(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Forward the review to another agent over ACP (lean agent)."""
    # Prefer a dedicated ACP endpoint if configured.
    if ACP_REVIEW_ENDPOINT:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.post(
                ACP_REVIEW_ENDPOINT,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                text = await resp.text()
                try:
                    return json.loads(text)
                except Exception:
                    return {"safe": False, "reason": f"non-JSON ACP response: {text[:200]}"}

    # Otherwise shell out to the lean-agent command.
    if LEAN_AGENT_CMD:
        proc = await asyncio.create_subprocess_exec(
            *LEAN_AGENT_CMD.split(),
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
                "reason": f"lean agent exited {proc.returncode}: {stderr.decode()[:200]}",
            }
        try:
            return json.loads(stdout.decode())
        except Exception:
            return {"safe": False, "reason": f"lean agent non-JSON: {stdout.decode()[:200]}"}

    # No ACP path configured -> local fallback.
    return None


async def main() -> None:
    raw = await asyncio.to_thread(sys.stdin.read)
    raw = raw.strip()
    if not raw:
        sys.exit(1)

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        print(json.dumps({"safe": False, "reason": "invalid JSON input"}))
        sys.exit(1)

    action = payload.get("action", "")
    params = payload.get("params", {}) or {}
    page_state = payload.get("page_state", {}) or {}
    rules = payload.get("rules") or load_rules()

    # Try ACP first.
    result = await acp_review(payload)
    if result is not None:
        print(json.dumps(result))
        return

    # Local fallback.
    result = local_review(action, params, page_state, rules)
    print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
