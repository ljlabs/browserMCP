"""Fail-closed deterministic policy for browser MCP calls."""

from __future__ import annotations

import fnmatch
import ipaddress
import json
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit


@dataclass(frozen=True)
class Decision:
    verdict: str
    reason: str


class PolicyError(ValueError):
    pass


def load_policy(path: str) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as policy_file:
        policy = json.load(policy_file)
    if not isinstance(policy, dict) or policy.get("version") != 1:
        raise PolicyError("invalid_policy")
    origins = policy.get("allowed_origins")
    denied_paths = policy.get("denied_paths")
    if not isinstance(origins, list) or not origins:
        raise PolicyError("invalid_policy")
    if not isinstance(denied_paths, list) or any(not isinstance(rule, str) or not rule.startswith("/") for rule in denied_paths):
        raise PolicyError("invalid_policy")
    for origin in origins:
        if not isinstance(origin, str):
            raise PolicyError("invalid_policy")
        try:
            raw_origin = urlsplit(origin)
            if raw_origin.username or raw_origin.password or raw_origin.query or raw_origin.fragment:
                raise PolicyError("invalid_policy")
            normalized = canonical_url(origin)
            parsed = urlsplit(normalized)
        except PolicyError:
            raise PolicyError("invalid_policy") from None
        if parsed.path != "/" or parsed.query or parsed.fragment:
            raise PolicyError("invalid_policy")
    return policy


def canonical_url(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
        or "\\" in value
    ):
        raise PolicyError("ambiguous_url")
    parsed = urlsplit(value)
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise PolicyError("ambiguous_url")
    try:
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        port = parsed.port
    except (UnicodeError, ValueError):
        raise PolicyError("ambiguous_url") from None
    if not host or host.endswith("."):
        raise PolicyError("ambiguous_url")
    try:
        if ipaddress.ip_address(host).is_global is False:
            raise PolicyError("ambiguous_url")
    except ValueError:
        pass
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port in (None, 443) else f"{host}:{port}"
    path = parsed.path or "/"
    return urlunsplit(("https", netloc, path, parsed.query, ""))


def _policy_path(url: str) -> str:
    path = urlsplit(url).path
    # Decode repeatedly so encoded separators and dot segments cannot conceal a
    # protected route from the evaluator while Chromium normalizes the URL.
    for _ in range(4):
        decoded = unquote(path)
        if decoded == path:
            break
        path = decoded
    return posixpath.normpath("/" + path.lstrip("/")).lower()


def decide(policy: dict[str, Any], tool: str, args: dict[str, Any], current_url: str = "") -> Decision:
    if not isinstance(policy, dict) or not isinstance(args, dict):
        return Decision("deny", "invalid_policy_or_arguments")
    try:
        normalized = canonical_url(args["url"]) if tool == "browser.navigate" else canonical_url(current_url)
    except (KeyError, PolicyError, TypeError, ValueError):
        return Decision("deny", "invalid_or_missing_url")

    path = _policy_path(normalized)
    denied_paths = policy.get("denied_paths", [])
    if not isinstance(denied_paths, list) or any(not isinstance(pattern, str) for pattern in denied_paths):
        return Decision("deny", "invalid_policy")
    for pattern in denied_paths:
        if fnmatch.fnmatchcase(path, _policy_path("https://policy.invalid" + pattern)):
            return Decision("deny", "protected_route")

    parsed = urlsplit(normalized)
    origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    configured_origins = policy.get("allowed_origins")
    if not isinstance(configured_origins, list):
        return Decision("deny", "invalid_policy")
    try:
        allowed = {
            f"{urlsplit(canonical_url(value)).scheme}://{urlsplit(canonical_url(value)).netloc}".lower()
            for value in configured_origins
        }
    except (PolicyError, TypeError, ValueError):
        return Decision("deny", "invalid_policy")
    if origin not in allowed:
        return Decision("deny", "origin_not_allowed")

    if tool not in {"browser.navigate", "browser.click", "browser.type", "browser.snapshot"}:
        return Decision("deny", "tool_not_allowed")
    if tool in {"browser.click", "browser.type"}:
        selector = args.get("selector")
        if not isinstance(selector, str) or not selector.strip():
            return Decision("deny", "invalid_target")
        if tool == "browser.type" and not isinstance(args.get("text"), str):
            return Decision("deny", "invalid_value")
        return Decision("ask", "element_facts_and_approval_required")
    return Decision("allow", "explicit_policy_allow")




def request_is_allowed(policy: dict[str, Any], url: str) -> bool:
    """Apply origin and protected-path rules to each browser network request."""
    try:
        normalized = canonical_url(url)
    except (PolicyError, TypeError, ValueError):
        return False
    return decide(policy, "browser.navigate", {"url": normalized}).verdict == "allow"
