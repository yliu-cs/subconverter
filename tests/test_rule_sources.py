from unittest.mock import patch

from workspace import Workspace

from subconverter.cache import ResponseCache
from subconverter.rules.audit import match
from subconverter.rules.providers import expressions, public_rules
from subconverter.settings import ConfigError
from subconverter.storage import transaction
from subconverter.validator import validate


class ProviderTests(Workspace):
    def test_mrs_and_text_compatibility(self):
        with patch("subconverter.rules.providers.core_path", return_value="mihomo"):
            native = public_rules()
        with patch("subconverter.rules.providers.core_path", return_value=None):
            portable = public_rules()
        self.assertEqual([s.id for s in native], [s.id for s in portable])
        self.assertTrue(any(s.format == "mrs" for s in native))
        self.assertTrue(all(s.format == "text" and s.url.endswith(".list") for s in portable))
        self.assertTrue(all(s.behavior != "classical" for s in native if s.format == "mrs"))
        self.assertTrue(all(s.interval == 86400 for s in native))
        with self.assertRaises(ConfigError):
            expressions(b"<html>", "domain", "mrs")

    def test_binary_cache_roundtrip(self):
        body = b"\x00\xff\x7f"
        cache = ResponseCache(lambda url: (body, {"cookie": "not-public"}))
        self.assertEqual(cache.read("https://sample.invalid/a", "rules", 1), (body, {}))
        with transaction() as add:
            for path, value in cache.pending.items():
                add(path, value)
        offline = ResponseCache(None, offline=True)
        self.assertEqual(offline.read("https://sample.invalid/a", "rules", 1), (body, {}))

    def test_domain_and_ip_sources(self):
        rules = ["RULE-SET,test,A", "RULE-SET,net,B,no-resolve", "MATCH,C"]
        data = {
            "test": expressions("+.example.org\nexact.invalid", "domain", "text"),
            "net": expressions("192.0.2.0/24\n2001:db8::/32", "ipcidr", "text"),
        }
        for host, expected in (
            ("A.EXAMPLE.ORG.", "A"),
            ("notexample.org", "C"),
            ("exact.invalid", "A"),
            ("sub.exact.invalid", "C"),
            ("2001:db8::1", "B"),
            ("192.0.2.15", "B"),
        ):
            self.assertEqual(match(host, rules, data)[0], expected)

    def test_missing_rule_provider_rejected(self):
        doc = {
            "proxies": [
                {
                    "name": "test",
                    "type": "trojan",
                    "password": "demo",
                    "server": "n.invalid",
                    "port": 443,
                }
            ],
            "proxy-groups": [{"type": "select", "name": "P", "proxies": ["test"]}],
            "rules": ["RULE-SET,unknown,P", "MATCH,P"],
        }
        with self.assertRaisesRegex(ConfigError, "undefined rule set"):
            validate(doc)
