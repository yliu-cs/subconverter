import unittest

from local_settings import LocalSettings
from main import ProxyGroup, RuleSet, build_clash_config

INTERNAL_DOMAIN = "packages.example.internal"


class DirectRoutingTests(unittest.TestCase):
    def setUp(self):
        self.settings = LocalSettings(
            direct_domains=[INTERNAL_DOMAIN],
            system_dns=["+.example.internal"],
            rules=["DOMAIN-SUFFIX,example.internal,Office"],
        )
        self.config = build_clash_config(
            [],
            [RuleSet("Office", raw_rule="[]FINAL")],
            [ProxyGroup("Office", "select", ["DIRECT"])],
            settings=self.settings,
        )

    def test_routes_only_the_exact_internal_domain_directly(self):
        self.assertEqual(
            self.config["rules"][0],
            f"DOMAIN,{INTERNAL_DOMAIN},DIRECT",
        )
        self.assertNotIn(
            "DOMAIN-SUFFIX,example.internal,DIRECT",
            self.config["rules"],
        )

    def test_uses_internal_dns_path_for_internal_domain(self):
        dns = self.config["dns"]
        self.assertEqual(dns["nameserver-policy"].get(INTERNAL_DOMAIN), ["system"])
        self.assertIn(INTERNAL_DOMAIN, dns["fake-ip-filter"])
        self.assertIn(INTERNAL_DOMAIN, self.config["sniffer"]["skip-domain"])
        self.assertEqual(dns["nameserver-policy"]["+.example.internal"], ["system"])

    def test_private_rules_precede_public_rules(self):
        self.assertEqual(self.config["rules"][1:], self.settings.rules + ["MATCH,Office"])

    def test_no_rules_omits_private_group_references(self):
        config = build_clash_config([], [], [], settings=self.settings)
        self.assertEqual(config["rules"], [f"DOMAIN,{INTERNAL_DOMAIN},DIRECT", "MATCH,Proxy"])

    def test_no_personal_rules_without_local_settings(self):
        self.assertEqual(build_clash_config([], [], [])["rules"], ["MATCH,Proxy"])


if __name__ == "__main__":
    unittest.main()
