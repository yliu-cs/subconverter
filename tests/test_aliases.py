import unittest

from subconverter.generator import english_aliases
from subconverter.groups import build_groups, group_policy


class EnglishAliasTests(unittest.TestCase):
    def test_labels_change_without_changing_connections_or_group_order(self):
        groups, _ = group_policy()
        localized_sg = "\u65b0\u52a0\u5761"
        localized_us = "\u7f8e\u56fd"
        names = [localized_sg, "Singapore SS 001", localized_us, "\U0001f1eb\U0001f1f7 2", "SG-2"]
        data = {
            "proxies": [
                {"name": name, "type": "ss", "port": 4500 + i} for i, name in enumerate(names)
            ],
            "proxy-groups": build_groups(groups, names),
            "rules": [f"DOMAIN,fixture.invalid,{localized_sg}", "MATCH,Proxy Select"],
        }
        english_aliases(data, groups)
        aliases = [p["name"] for p in data["proxies"]]
        self.assertEqual(
            aliases,
            ["Singapore SS 002", "Singapore SS 001", "United States SS 001", "FR SS 001", "SG-2"],
        )
        self.assertEqual([p["port"] for p in data["proxies"]], list(range(4500, 4505)))
        self.assertTrue(str(data).isascii())
        self.assertEqual(data["rules"][0], "DOMAIN,fixture.invalid,Singapore SS 002")
        self.assertEqual(data["proxy-groups"], build_groups(groups, aliases))
        stable = next(g for g in data["proxy-groups"] if g["name"] == "AI Stable")
        self.assertEqual(stable["proxies"], [aliases[i] for i in (0, 1, 4)])

    def test_flag_does_not_add_region_members_on_rebuild(self):
        groups, _ = group_policy()
        name = "\U0001f1f8\U0001f1ec 1"
        data = {
            "proxies": [{"name": name, "type": "ss"}],
            "proxy-groups": build_groups(groups, [name]),
            "rules": [],
        }
        english_aliases(data, groups)
        self.assertEqual(data["proxy-groups"], build_groups(groups, [data["proxies"][0]["name"]]))
