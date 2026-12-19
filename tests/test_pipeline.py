import io
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from workspace import Workspace

from subconverter.cli import main
from subconverter.rules import split_rule
from subconverter.settings import ConfigError, load_profiles, read_mapping
from subconverter.storage import backup_path, transaction


class PipelineTests(Workspace):
    def setUp(self):
        super().setUp()
        self.full = Path("config", load_profiles()["full"].output)
        self.url = "https://sample.invalid/sub/private-test-value"
        self.local = Path("configs/local.yaml")
        self.local.write_text(
            yaml.safe_dump(
                {
                    "subscriptions": [self.url],
                    "direct_domains": ["packages.example.internal"],
                }
            )
        )
        self.port = 1234
        self.fetch = Mock(side_effect=self.response)
        self.log = io.StringIO()

    def response(self, url):
        if url.startswith("https://sample.invalid"):
            return yaml.safe_dump(
                {
                    "proxies": [
                        {
                            "name": "SG 01",
                            "server": "sg.invalid",
                            "port": self.port,
                            "type": "trojan",
                            "password": "demo",
                        },
                        {
                            "name": "US 01",
                            "server": "us.invalid",
                            "port": self.port,
                            "type": "trojan",
                            "password": "demo",
                        },
                    ]
                }
            ), {"subscription-userinfo": "total=250; upload=11", "cookie": "discard-me"}
        if url.endswith(("BanAD.list", "ChinaDomain.list")):
            return "DOMAIN,shared.example.org", {}
        if url.endswith("ProxyMedia.list"):
            return "DOMAIN-KEYWORD,openai\nDOMAIN-SUFFIX,chatgpt.com\nDOMAIN-SUFFIX,youtube.com", {}
        return "DOMAIN-SUFFIX," + url.split("/")[-1] + ".example.org", {}

    def invoke(self, *args, fail=False):
        with redirect_stdout(self.log), redirect_stderr(self.log):
            if fail:
                with self.assertRaises(SystemExit) as exc:
                    main(args, fetch=self.fetch)
                self.assertNotEqual(exc.exception.code, 0)
            else:
                main(args, fetch=self.fetch)
        self.assertNotIn("private-test-value", self.log.getvalue())

    def add_region(self):
        Path("configs/profiles/us.yaml").write_text(
            yaml.safe_dump({"region": "United States", "output": "US.yaml", "show_traffic": False})
        )
        return Path("config/US.yaml")

    def test_update_and_offline_only_generate_full(self):
        self.assertEqual(list(load_profiles()), ["full"])
        self.invoke("update")
        self.assertEqual(self.fetch.call_count, 23)
        self.assertEqual(list(Path("config").glob("*.yaml")), [self.full])
        f = read_mapping(self.full)
        self.assertEqual(len(f["proxies"]), 7)
        self.assertEqual(f["rules"][0], "DOMAIN,packages.example.internal,DIRECT")
        self.assertIn("Ad Block", self.full.read_text())
        self.assertIn("DOMAIN-SUFFIX,arxiv.org,United States", f["rules"])
        self.assertFalse(any("Data used" in ref for g in f["proxy-groups"] for ref in g["proxies"]))
        for path in Path("cache").glob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertNotIn("discard-me", path.read_text())
            self.assertNotIn("private-test-value", path.read_text())
        self.fetch.reset_mock()
        self.invoke("generate", "--offline")
        self.invoke("status")
        self.fetch.assert_not_called()
        self.assertEqual(f, read_mapping(self.full))

    def test_removed_sg_commands_do_not_fetch_or_write(self):
        self.invoke("generate", "singapore", fail=True)
        for flag in ("--sg-only", "--singapore-only"):
            with redirect_stderr(self.log), self.assertRaises(SystemExit):
                main([flag], legacy=True, fetch=self.fetch)
        self.fetch.assert_not_called()
        self.assertFalse(Path("config").exists())

    def test_ai_policy_is_independent_and_precedes_remote_matches(self):
        self.invoke("update")
        config = read_mapping(self.full)
        groups = {g["name"]: g for g in config["proxy-groups"]}
        ai = groups["AI Services"]
        self.assertEqual(ai["type"], "select")
        self.assertEqual(ai["proxies"], ["Singapore", "United States", "SG 01", "US 01"])
        self.assertEqual(groups["Singapore"]["type"], "fallback")

        def first_policy(host):
            for rule in config["rules"]:
                expr, policy, _ = split_rule(rule)
                kind, _, value = expr.partition(",")
                if (
                    (kind == "DOMAIN" and host == value)
                    or (kind == "DOMAIN-SUFFIX" and (host == value or host.endswith("." + value)))
                    or (kind == "DOMAIN-KEYWORD" and value in host)
                    or kind == "MATCH"
                ):
                    return policy

        for host in (
            "chatgpt.com",
            "ws.chatgpt.com",
            "auth.openai.com",
            "api.openai.com",
            "cdn.oaistatic.com",
            "files.oaiusercontent.com",
            "oaistatsig.com",
            "cdn.openaimerge.com",
        ):
            self.assertEqual(first_policy(host), ai["name"], host)
        self.assertEqual(first_policy("youtube.com"), "Global Media")
        self.assertEqual(first_policy("notopenai.com"), "Global Media")
        self.assertEqual(first_policy("packages.example.internal"), "DIRECT")

    def test_ads_can_be_disabled_without_removing_ai(self):
        profile = Path("configs/profiles/full.yaml")
        profile.write_text(yaml.safe_dump({**read_mapping(profile), "ads": False}))
        self.invoke("update")
        self.assertNotIn("Ad Block", self.full.read_text())
        self.assertIn("AI Services", self.full.read_text())
        self.assertIn("DOMAIN,shared.example.org,Direct Access", read_mapping(self.full)["rules"])

    def test_private_policy_precedes_public_ai_rules(self):
        data = read_mapping(self.local)
        data["rules"] = ["DOMAIN,api.openai.com,DIRECT"]
        self.local.write_text(yaml.safe_dump(data))
        self.invoke("update")
        rules = read_mapping(self.full)["rules"]
        self.assertLess(
            rules.index(data["rules"][0]), rules.index("DOMAIN-SUFFIX,openai.com,AI Services")
        )

    def test_fresh_offline_and_partial_failure_do_not_write(self):
        self.invoke("generate", "--offline", fail=True)
        self.fetch.assert_not_called()
        self.fetch.side_effect = [self.response(self.url), OSError(self.url)]
        self.invoke("update", fail=True)
        self.assertFalse(self.full.exists())
        self.assertFalse(any(Path("cache").glob("*.json")))

    def test_reject_missing_source_preserving_cache_and_previous_output(self):
        self.invoke("update")
        before = {p: p.read_bytes() for p in [self.full, *Path("cache").glob("*.json")]}
        self.port += 1
        self.fetch.side_effect = [self.response(self.url), ("<html>unavailable</html>", {})]
        self.invoke("update", fail=True)
        self.fetch.side_effect = [self.response(self.url), OSError(self.url)]
        self.invoke("update", "-u", self.url, "-u", self.url + "/other", fail=True)
        self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))

    def test_secondary_validation_failure_aborts_batch(self):
        other = self.add_region()
        self.invoke("update")
        before = [p.read_bytes() for p in (self.full, other)]
        self.port += 1
        self.engine.side_effect = [True, ConfigError("test failure")]
        self.invoke("update", fail=True)
        self.assertEqual(before, [p.read_bytes() for p in (self.full, other)])
        self.assertFalse(backup_path(self.full).exists())

    def test_rollback_and_missing_backup(self):
        self.invoke("update")
        first = self.full.read_bytes()
        self.invoke("rollback", fail=True)
        self.port += 1
        self.invoke("update")
        self.assertNotEqual(first, self.full.read_bytes())
        self.invoke("generate", "--offline")
        self.invoke("rollback")
        self.assertEqual(first, self.full.read_bytes())

    def test_add_region_by_configuration_only(self):
        other = self.add_region()
        self.invoke("update")
        result = read_mapping(other)
        self.assertEqual([item["name"] for item in result["proxies"]], ["US 01"])
        self.assertIn("DOMAIN-SUFFIX,arxiv.org,United States", result["rules"])
        self.assertTrue(any("Ad Block" in rule for rule in result["rules"]))
        self.fetch.reset_mock()
        self.invoke("generate", "us")
        self.fetch.assert_not_called()
        self.assertEqual(result, read_mapping(other))

    def test_duplicate_output_rejected_before_network_access(self):
        Path("configs/profiles/copy.yaml").write_text(yaml.safe_dump({"output": self.full.name}))
        self.invoke("update", fail=True)
        self.fetch.assert_not_called()

    def test_region_cannot_overwrite_full(self):
        self.add_region()
        self.invoke("update")
        before = self.full.read_bytes()
        self.invoke("generate", "us", "-o", str(self.full), fail=True)
        self.assertEqual(before, self.full.read_bytes())

    def test_no_region_nodes_fails_without_writes(self):
        other = self.add_region()
        self.invoke("update", "--exclude", "US", fail=True)
        self.assertFalse(self.full.exists())
        self.assertFalse(other.exists())

    def test_missing_sg_does_not_route_ai_to_direct(self):
        self.invoke("update", "--exclude", "SG")
        groups = {g["name"]: g for g in read_mapping(self.full)["proxy-groups"]}
        self.assertEqual(groups["AI Services"]["proxies"], ["United States", "US 01"])

    def test_priority_label_and_duplicate_handling(self):
        self.local.write_text(
            yaml.safe_dump(
                {
                    "subscriptions": [
                        self.url,
                        {"url": self.url + "/other", "priority": 2, "label": "First"},
                    ]
                }
            )
        )
        filters = Path("configs/nodes.yaml")
        filters.write_text("deduplicate: true\ninclude: []\nexclude: []\n")
        self.invoke("update")
        names = [p["name"] for p in read_mapping(self.full)["proxies"]]
        self.assertIn("[First] SG 01", names)
        self.assertNotIn("SG 01", names)

    def test_mid_install_exception_restores_previous_files(self):
        old_replace = os.replace
        one, two = Path("one"), Path("two")
        one.write_bytes(b"old")

        def fail_second(src, dst):
            if dst == two:
                raise OSError("simulated disk failure")
            old_replace(src, dst)

        with self.assertRaises(OSError), patch("os.replace", fail_second):
            with transaction() as add:
                add(one, b"new")
                add(two, b"new")
        self.assertEqual(one.read_bytes(), b"old")
        self.assertFalse(two.exists())
        self.assertFalse(list(self.root.glob("tmp*.yaml")))
