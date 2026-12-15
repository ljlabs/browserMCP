"""Exercise policy behavior and the MCP HTTP endpoint inside the container."""

import json
from pathlib import Path
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).parent / "mcp-tool"))
from policy import decide, load_policy


def call(method, request_id, params, session_id=None):
    payload = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}).encode()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if session_id:
        headers["MCP-Session-Id"] = session_id
        headers["MCP-Protocol-Version"] = "2025-03-26"
    request = Request(
        "http://127.0.0.1:8000/mcp",
        data=payload,
        headers=headers,
    )
    with urlopen(request, timeout=45) as response:
        return json.loads(response.read()), response.headers


def main():
    policy = load_policy("/etc/browserMCP/rules.json")
    allowed_origin = policy["allowed_origins"][0]
    denied_path = policy["denied_paths"][0].replace("*", "")
    assert decide(policy, "browser.navigate", {"url": allowed_origin + "/"}).verdict == "allow"
    assert decide(policy, "browser.navigate", {"url": "https://example.org/"}).verdict == "deny"
    assert decide(policy, "browser.navigate", {"url": allowed_origin + denied_path}).verdict == "deny"
    assert decide(policy, "browser.click", {"selector": "button"}, allowed_origin + "/").verdict == "ask"
    assert decide(policy, "browser.type", {"selector": "input", "text": "abc"}, allowed_origin + "/").verdict == "ask"
    assert decide(policy, "browser.unknown", {}, allowed_origin + "/").verdict == "deny"

    last_error = None
    for _ in range(30):
        try:
            initialized, _ = call("initialize", 1, {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "smoke-test", "version": "1"},
            })
            break
        except URLError as error:
            last_error = error
            time.sleep(1)
    else:
        raise RuntimeError(f"MCP HTTP endpoint did not start: {last_error}")

    assert initialized["result"]["serverInfo"]["name"] == "browserMCP"
    tools = call("tools/list", 2, {})[0]["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert names == {"browser_navigate", "browser_click", "browser_type", "browser_snapshot"}, names
    print("PASS: policy origin, protected path, ask, and tool deny checks")
    print("PASS: HTTP MCP initialize and tools/list")

    navigated, _ = call("tools/call", 3, {
        "name": "browser_navigate", "arguments": {"url": allowed_origin + "/"},
    })
    assert not navigated.get("isError"), navigated
    print("PASS: live browser navigation through MCP")

    blocked, _ = call("tools/call", 4, {
        "name": "browser_navigate", "arguments": {"url": allowed_origin + denied_path},
    })
    blocked_text = json.dumps(blocked).lower()
    assert "protected_route" in blocked_text, blocked
    print("PASS: live protected-route navigation denied")

    click_result, _ = call("tools/call", 5, {
        "name": "browser_click", "arguments": {"selector": "body"},
    })
    assert not click_result.get("isError"), click_result
    assert "ask" in json.dumps(click_result).lower(), click_result
    print("PASS: live click request asks and does not execute")

    type_result, _ = call("tools/call", 6, {
        "name": "browser_type", "arguments": {"selector": "input", "text": "safe-test"},
    })
    assert not type_result.get("isError"), type_result
    assert "ask" in json.dumps(type_result).lower(), type_result
    print("PASS: live type request asks and does not execute")

    query_navigation, _ = call("tools/call", 7, {
        "name": "browser_navigate",
        "arguments": {"url": allowed_origin + "/?token=smoke-test-secret"},
    })
    assert not query_navigation.get("isError"), query_navigation

    snapshot, _ = call("tools/call", 8, {"name": "browser_snapshot", "arguments": {}})
    assert not snapshot.get("isError"), snapshot
    assert allowed_origin in json.dumps(snapshot), snapshot
    assert "smoke-test-secret" not in json.dumps(snapshot), snapshot
    print("PASS: live snapshot returns origin without URL query secrets")


if __name__ == "__main__":
    main()
