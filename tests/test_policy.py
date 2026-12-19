import tempfile
import unittest
from pathlib import Path

from subconverter.groups import build_groups, group_policy, resolve_nodes
from subconverter.models import ProxyNode
from subconverter.rules import expand, ordered_unique, split_rule
from subconverter.rules.acl import parse_acl4ssr_ini
from subconverter.settings import ConfigError
from subconverter.validator import validate


class PolicyTests(unittest.TestCase):
    def test_ini_health_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.ini"
            parts = ["Auto", "url-test", ".*", "https://example.org", "300,,150"]
            path.write_text("ruleset=Auto,[]FINAL\ncustom_proxy_group=" + chr(96).join(parts))
            _, groups = parse_acl4ssr_ini(path)
        (group,) = build_groups(groups, ["a"])
        self.assertEqual(group["interval"], 300)
        self.assertEqual(group["tolerance"], 150)
        self.assertEqual(group["type"], "url-test")

    def test_region_boundaries(self):
        groups, _ = group_policy()
        sg = next(g for g in groups if "Singapore" in g.name)
        (resolved,) = build_groups([sg], ["SG-01", "SG2", "OSG", "SGTest", "Singapore"])
        self.assertEqual(resolved["proxies"], ["SG-01", "SG2", "Singapore"])
        self.assertEqual(resolved["type"], "url-test")
        self.assertTrue(resolved["lazy"])

    def test_ai_excludes_empty_groups_and_never_defaults_to_direct(self):
        policy, _ = group_policy()
        for names, expected in (
            (["Other"], ["REJECT"]),
            (
                ["JP 1", "SG 1", "US 1"],
                [
                    "AI Stable",
                    "Singapore",
                    "Japan",
                    "United States",
                    "SG 1",
                    "JP 1",
                    "US 1",
                ],
            ),
        ):
            groups = {g["name"]: g for g in build_groups(policy, names)}
            self.assertEqual(groups["AI Services"]["proxies"], expected)

    def test_filters_and_collisions_do_not_mutate_input(self):
        items = [
            ProxyNode(n, "ss", "demo.invalid", 443)
            for n in ("SG", "SG", "SG-expire", "US", "DIRECT")
        ]
        _, names = resolve_nodes(items, ["SG|DIRECT"], ["expire"], False, [])
        self.assertEqual(names, ["SG", "SG_1", "DIRECT_1"])
        self.assertEqual(items[1].name, "SG")

    def test_rule_modifiers_and_conflicting_priorities(self):
        policies = expand("# comment\nIP-CIDR,192.0.2.0/24,no-resolve\nUSER-AGENT,demo", "Proxy")
        self.assertEqual(policies, ["IP-CIDR,192.0.2.0/24,Proxy,no-resolve"])
        self.assertEqual(
            split_rule("DOMAIN,a.invalid,DIRECT,force-remote-dns"),
            ("DOMAIN,a.invalid", "DIRECT", ",force-remote-dns"),
        )
        first = "DOMAIN,a.invalid,REJECT"
        second = "DOMAIN,a.invalid,DIRECT"
        self.assertEqual(ordered_unique([first, first, second]), [first, second])

    def test_structural_rejections(self):
        item = {
            "name": "Demo",
            "type": "ss",
            "server": "demo.invalid",
            "port": 443,
            "password": "demo",
            "cipher": "aes-128-gcm",
        }
        group = {"name": "Pick", "type": "select", "proxies": ["Demo"]}
        config = {"proxies": [item], "proxy-groups": [group], "rules": ["MATCH,Pick"]}
        self.assertEqual(validate(config), (1, 1, 1))
        for bad in (
            {"proxies": [item, item]},
            {"rules": ["MATCH,Missing"]},
            {"rules": ["MATCH,Pick", "DOMAIN,a.invalid,DIRECT"]},
            {"proxy-groups": [{**group, "proxies": ["Missing"]}]},
            {"proxy-groups": [{**group, "proxies": ["Pick"]}]},
        ):
            with self.subTest(fields=list(bad)), self.assertRaises(ConfigError):
                validate({**config, **bad})
