"""Regression checks for the deterministic browser policy."""

import json
import tempfile
import unittest
from pathlib import Path

from policy import PolicyError, canonical_url, decide, load_policy, request_is_allowed


POLICY = {
    "version": 1,
    "allowed_origins": ["https://shop.example"],
    "denied_paths": ["/checkout*", "/payment*", "/order/confirm*"],
}


class PolicyTests(unittest.TestCase):
    def test_navigation_requires_exact_https_origin(self):
        self.assertEqual(decide(POLICY, "browser.navigate", {"url": "https://shop.example/"}).verdict, "allow")
        for url in (
            "http://shop.example/",
            "https://shop.example.attacker.test/",
            "https://attacker.test/",
            "file:///etc/passwd",
            "https://user:pass@shop.example/",  # privacy-guard: allow
            "https://shop.example:444/",
        ):
            with self.subTest(url=url):
                self.assertEqual(decide(POLICY, "browser.navigate", {"url": url}).verdict, "deny")

    def test_protected_routes_are_denied_after_url_normalization(self):
        for path in (
            "/checkout",
            "/CHECKOUT",
            "/catalog/../checkout",
            "/%63heckout",
            "/catalog/%2e%2e/checkout",
            "/%252e%252e/checkout",
            "/payment/details",
            "/order/confirm/abc",
        ):
            with self.subTest(path=path):
                verdict = decide(POLICY, "browser.navigate", {"url": "https://shop.example" + path})
                self.assertEqual(verdict.verdict, "deny")
                self.assertEqual(verdict.reason, "protected_route")

    def test_each_browser_request_uses_origin_and_protected_path_policy(self):
        self.assertTrue(request_is_allowed(POLICY, "https://shop.example/catalog/item"))
        self.assertFalse(request_is_allowed(POLICY, "https://outside.example/catalog/item"))
        self.assertFalse(request_is_allowed(POLICY, "https://shop.example/%252e%252e/checkout"))
        self.assertFalse(request_is_allowed(POLICY, "http://shop.example/catalog/item"))

    def test_non_navigation_requires_current_allowed_page(self):
        self.assertEqual(decide(POLICY, "browser.snapshot", {}, "").verdict, "deny")
        self.assertEqual(decide(POLICY, "browser.snapshot", {}, "https://outside.example/").verdict, "deny")
        self.assertEqual(decide(POLICY, "browser.snapshot", {}, "https://shop.example/").verdict, "allow")

    def test_mutations_are_ask_and_unknown_tools_deny(self):
        current = "https://shop.example/"
        self.assertEqual(decide(POLICY, "browser.click", {"selector": "button"}, current).verdict, "ask")
        self.assertEqual(decide(POLICY, "browser.type", {"selector": "input", "text": "query"}, current).verdict, "ask")
        self.assertEqual(decide(POLICY, "browser.type", {"selector": "input"}, current).verdict, "deny")
        self.assertEqual(decide(POLICY, "browser.eval", {}, current).verdict, "deny")

    def test_ambiguous_urls_are_denied(self):
        for url in (
            "https://shop.example\\@attacker.example/",
            "https://shop.example/checkout\n",
            "https://shop.example:bad/",
            "https://shop.example:444:555/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(PolicyError):
                    canonical_url(url)

    def test_policy_schema_rejects_malformed_origins_and_deny_rules(self):
        invalid_policies = (
            {"version": 1, "allowed_origins": ["https://user@shop.example"]},
            {"version": 1, "allowed_origins": ["https://shop.example/path"]},
            {"version": 1, "allowed_origins": ["https://shop.example/#fragment"]},
            {"version": 1, "allowed_origins": ["https://shop.example/?query=1"]},
            {"version": 1, "allowed_origins": ["https://shop.example"], "denied_paths": "*"},
            {"version": 1, "allowed_origins": ["https://shop.example"], "denied_paths": [None]},
        )
        for value in invalid_policies:
            with self.subTest(policy=value), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "policy.json"
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.assertRaises(PolicyError):
                    load_policy(str(path))

    def test_policy_rejects_missing_deny_list(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text(json.dumps({"version": 1, "allowed_origins": ["https://shop.example"]}), encoding="utf-8")
            with self.assertRaises(PolicyError):
                load_policy(str(path))


if __name__ == "__main__":
    unittest.main()
