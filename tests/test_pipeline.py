import io
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from workspace import Workspace

from subconverter.cli import main
from subconverter.rules.audit import from_output, match
from subconverter.settings import ConfigError, load_profiles, read_mapping
from subconverter.storage import transaction


class PipelineTests(Workspace):
    def setUp(self):
        super().setUp()
        self.full = Path("output", load_profiles()["full"].output)
        self.url = "https://sample.invalid/sub/private-test-value"
        self.local = Path("config/local.yaml")
        self.local.write_text(
            yaml.safe_dump(
                {
                    "subscriptions": [self.url],
                    "direct_domains": ["packages.example.internal"],
                }
            )
        )
        # Text fixtures keep tests independent of the optional Mihomo executable.
        policy = Path("config/rules.yaml")
        data = read_mapping(policy)
        for source in data["sources"]:
            if source.get("format") == "mrs":
                source["url"] = source["url"].replace(".mrs", ".list")
                source["format"] = "text"
        policy.write_text(yaml.safe_dump(data))
        self.source_count = len(data["sources"])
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
        if "/geo/geosite/" in url:
            return {
                "microsoft@cn.list": "+.microsoft.cn",
                "apple-cn.list": "+.apple.cn",
                "github.list": "+.github.com\n+.githubassets.com\n+.githubusercontent.com",
                "telegram.list": "+.t.me",
                "youtube.list": "+.youtube.com",
            }[url.rsplit("/", 1)[-1]], {}
        if "/geo/geoip/" in url:
            return "192.0.2.0/24", {}
        if url.endswith("/Microsoft.list"):
            return "DOMAIN-SUFFIX,microsoftonline.com", {}
        if url.endswith("/GoogleCN.list"):
            return "DOMAIN-SUFFIX,googleapis.com\nDOMAIN-SUFFIX,gstatic.com", {}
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
        Path("config/profiles/us.yaml").write_text(
            yaml.safe_dump({"region": "United States", "output": "US.yaml", "show_traffic": False})
        )
        return Path("output/US.yaml")

    def test_update_and_offline_only_generate_full(self):
        self.assertEqual(list(load_profiles()), ["full"])
        self.invoke("update")
        self.assertEqual(self.fetch.call_count, self.source_count + 1)
        self.assertEqual(list(Path("output").glob("*.yaml")), [self.full])
        f = read_mapping(self.full)
        self.assertEqual(len(f["proxies"]), 7)
        self.assertEqual(f["rules"][0], "DOMAIN,packages.example.internal,DIRECT")
        self.assertIn("Ad Block", self.full.read_text())
        self.assertIn("DOMAIN-SUFFIX,arxiv.org,United States", f["rules"])
        self.assertFalse(any("Data used" in ref for g in f["proxy-groups"] for ref in g["proxies"]))
        for path in Path(".cache").glob("*.json"):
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
        self.assertFalse(Path("output").exists())

    def test_ai_policy_is_independent_and_precedes_remote_matches(self):
        self.invoke("update")
        config = read_mapping(self.full)
        groups = {g["name"]: g for g in config["proxy-groups"]}
        ai = groups["AI Services"]
        self.assertEqual(ai["type"], "select")
        self.assertEqual(
            ai["proxies"], ["AI Stable", "Singapore", "United States", "SG 01", "US 01"]
        )
        self.assertEqual(groups["Singapore"]["type"], "url-test")
        self.assertEqual(groups["AI Stable"]["type"], "fallback")
        self.assertEqual(groups["AI Stable"]["proxies"], ["SG 01"])

        entries = from_output(config)

        def first_policy(host):
            return match(host, config["rules"], entries)[0]

        for host in (
            "chatgpt.com",
            "ws.chatgpt.com",
            "auth.openai.com",
            "api.openai.com",
            "cdn.oaistatic.com",
            "files.oaiusercontent.com",
            "oaistatsig.com",
            "cdn.openaimerge.com",
            "gemini.google.com",
            "aistudio.google.com",
            "generativelanguage.googleapis.com",
        ):
            self.assertEqual(first_policy(host), ai["name"], host)
        for host in ("fonts.googleapis.com", "www.gstatic.com", "github.githubassets.com"):
            self.assertEqual(first_policy(host), "Proxy Select")
        for host in ("other.googleapis.com", "other.gstatic.com", "sub.www.gstatic.com"):
            self.assertEqual(first_policy(host), "Direct Access")
        self.assertEqual(first_policy("youtube.com"), "YouTube")
        self.assertEqual(first_policy("notopenai.com"), "Global Media")
        self.assertEqual(first_policy("packages.example.internal"), "DIRECT")

    def test_ads_can_be_disabled_without_removing_ai(self):
        profile = Path("config/full.yaml")
        profile.write_text(yaml.safe_dump({**read_mapping(profile), "ads": False}))
        self.invoke("update")
        self.assertNotIn("Ad Block", self.full.read_text())
        self.assertIn("AI Services", self.full.read_text())
        config = read_mapping(self.full)
        self.assertNotIn("ads", config["rule-providers"])
        self.assertEqual(
            match("shared.example.org", config["rules"], from_output(config))[0], "Direct Access"
        )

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
        self.assertFalse(any(Path(".cache").glob("*.json")))

    def test_reject_missing_source_preserving_cache_and_previous_output(self):
        self.invoke("update")
        before = {p: p.read_bytes() for p in [self.full, *Path(".cache").glob("*.json")]}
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
        self.assertFalse(Path("backups").exists())

    def test_successful_replacement_has_no_persistent_backup(self):
        self.invoke("update")
        first = self.full.read_bytes()
        self.invoke("rollback", fail=True)
        self.port += 1
        self.invoke("update")
        self.assertNotEqual(first, self.full.read_bytes())
        self.invoke("generate", "--offline")
        self.assertFalse(Path("backups").exists())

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
        Path("config/profiles/copy.yaml").write_text(yaml.safe_dump({"output": self.full.name}))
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
        filters = Path("config/nodes.yaml")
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

    def test_rule_commands_never_request_subscriptions(self):
        self.invoke("update")
        original = self.full.read_bytes()
        self.fetch.reset_mock()
        self.invoke("rules", "check")
        self.invoke("rules", "diff")
        self.assertIn("added 0 | removed 0", self.log.getvalue())
        self.assertEqual(self.full.read_bytes(), original)
        self.invoke("rules", "update")
        self.assertEqual(self.full.read_bytes(), original)
        self.assertFalse(any(call.args[0] == self.url for call in self.fetch.call_args_list))
        self.fetch.reset_mock()
        self.invoke("rules", "update", "--offline")
        self.invoke("route", "github.com")
        self.invoke("route", "chatgpt.com")
        self.assertIn("Proxy Select", self.log.getvalue())
        self.assertIn("AI Services", self.log.getvalue())
        self.fetch.assert_not_called()

    def test_rules_update_preserves_on_regression(self):
        self.invoke("update")
        original = self.full.read_bytes()
        path = Path("config/checks.yaml")
        path.write_text(yaml.safe_dump({"domains": {"youtube.com": "DIRECT"}}))
        self.invoke("rules", "update", "--offline", fail=True)
        self.assertIn("Domain check", self.log.getvalue())
        self.assertEqual(self.full.read_bytes(), original)

    def test_auto_exclusions_keep_manual_and_ordered_fallback(self):
        self.invoke("update")
        profile = read_mapping(self.full)
        profile["proxies"].append(
            {
                "name": "SG 02",
                "type": "ss",
                "cipher": "aes-128-gcm",
                "password": "demo",
                "server": "example.invalid",
                "port": 1234,
            }
        )
        self.full.write_text(yaml.safe_dump(profile))
        settings = read_mapping(self.local)
        settings["auto_exclude_types"] = ["SS"]
        self.local.write_text(yaml.safe_dump(settings))
        self.fetch.reset_mock()
        for engine in ("mihomo", "concord"):
            self.invoke("rules", "update", "--offline", "--engine", engine)
            data = read_mapping(self.full)
            members = {g["name"]: g["proxies"] for g in data["proxy-groups"]}
            self.assertEqual(members["Auto Select"], ["SG 01", "US 01"])
            self.assertEqual(members["Manual Select"], ["SG 01", "US 01", "SG 02"])
            self.assertEqual(members["AI Stable"], ["SG 01", "SG 02"])
            self.assertEqual(members["Singapore"], members["AI Stable"])
        previous = self.full.read_bytes()
        settings["auto_exclude_types"].append("trojan")
        self.local.write_text(yaml.safe_dump(settings))
        self.invoke("rules", "update", "--offline", fail=True)
        self.assertEqual(self.full.read_bytes(), previous)
        self.fetch.assert_not_called()

    def test_provider_health_and_selection_behavior(self):
        self.invoke("update")
        config = read_mapping(self.full)
        self.assertEqual(len(config["rule-providers"]), self.source_count - 3)
        self.assertIn("RULE-SET,telegram-ip,Telegram,no-resolve", config["rules"])
        self.assertIn("GEOSITE,cn,Direct Access", config["rules"])
        self.assertIn("GEOIP,CN,Direct Access,no-resolve", config["rules"])
        for ref in config["rule-providers"].values():
            self.assertEqual(ref["interval"], 86400)
        groups = {g["name"]: g for g in config["proxy-groups"]}
        for name, kind, period, tolerance, lazy in (
            ("Auto Select", "url-test", 300, 80, True),
            ("Singapore", "url-test", 180, 60, True),
            ("AI Stable", "fallback", 120, None, False),
        ):
            g = groups[name]
            self.assertEqual(
                (g["type"], g["interval"], g.get("tolerance"), g["lazy"]),
                (kind, period, tolerance, lazy),
            )
            self.assertEqual(g["expected-status"], 204)
            self.assertTrue(g["url"].startswith("https://"))

    def test_preview_never_changes_active_rule_cache(self):
        self.invoke("update")
        old = {p: p.read_bytes() for p in [self.full, *Path(".cache").glob("*.json")]}

        def change(url):
            if url.endswith("ProxyMedia.list"):
                return "DOMAIN-SUFFIX,preview-only.invalid", {}
            return self.response(url)

        self.fetch.side_effect = change
        self.invoke("rules", "update", "-o", "preview.yaml")
        self.assertIn("preview-only.invalid", Path("output/preview.yaml").read_text())
        self.assertTrue(all(p.read_bytes() == data for p, data in old.items()))

    def test_rules_diff_never_writes(self):
        self.invoke("update")
        old = {p: p.read_bytes() for p in [self.full, *Path(".cache").glob("*.json")]}

        def change(url):
            if url.endswith("ProxyGFWlist.list"):
                return "DOMAIN-SUFFIX,new.example.org", {}
            return self.response(url)

        self.fetch.side_effect = change
        self.invoke("rules", "diff")
        self.assertIn("added 1 | removed 1", self.log.getvalue())
        self.assertTrue(all(p.read_bytes() == data for p, data in old.items()))

    def test_dual_engine_preview_has_identical_nodes_and_rules(self):
        self.invoke("update", "--engine", "mihomo")
        source = read_mapping(self.full)
        self.invoke("rules", "update", "--offline", "--engine", "concord", "-o", "candidate.yaml")
        new = read_mapping(Path("output/candidate.yaml"))
        self.assertEqual(new["proxies"], source["proxies"])
        self.assertEqual(new["rules"], source["rules"])
        self.assertEqual(new["rule-providers"], source["rule-providers"])
        self.assertEqual(new["dns"], source["dns"])
        self.assertEqual(sum(g["type"] == "smart" for g in new["proxy-groups"]), 7)
        self.assertEqual(sum(g["type"] == "url-test" for g in source["proxy-groups"]), 7)
        self.assertEqual(read_mapping(self.full), source)
        for before, after in zip(source["proxy-groups"], new["proxy-groups"]):
            self.assertEqual(before["proxies"], after["proxies"])
            if before["type"] != "url-test":
                self.assertEqual(before, after)

    def test_open_window_update_only_contacts_subscriptions(self):
        self.invoke("update", "--nodes-only", fail=True)
        self.fetch.assert_not_called()
        self.invoke("update")
        rules = read_mapping(self.full)["rules"]
        self.fetch.reset_mock()
        self.port += 1
        self.invoke("update", "--nodes-only")
        self.fetch.assert_called_once_with(self.url)
        config = read_mapping(self.full)
        self.assertEqual(config["rules"], rules)
        self.assertEqual(config["proxies"][-1]["port"], self.port)
        self.fetch.reset_mock()
        self.invoke("rules", "update", "--offline")
        self.fetch.assert_not_called()
