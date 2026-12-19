import io
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from workspace import Workspace

from subconverter.cli import main
from subconverter.settings import ConfigError, load_profiles, read_mapping
from subconverter.storage import backup_path, transaction


class PipelineTests(Workspace):
    def setUp(self):
        super().setUp()
        self.full, self.sg = [Path("config", p.output) for p in load_profiles().values()]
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

    def test_update_offline_and_region_only(self):
        self.invoke("update")
        self.assertEqual(self.fetch.call_count, 23)
        f, s = read_mapping(self.full), read_mapping(self.sg)
        self.assertEqual(len(f["proxies"]), 7)
        self.assertEqual(len(s["proxies"]), 1)
        self.assertEqual(f["rules"][0], "DOMAIN,packages.example.internal,DIRECT")
        self.assertIn("Ad Block", self.full.read_text())
        self.assertNotIn("Ad Block", self.sg.read_text())
        self.assertIn("DOMAIN-SUFFIX,arxiv.org,Singapore", s["rules"])
        self.assertNotIn("United States", self.sg.read_text())
        self.assertIn("DOMAIN,shared.example.org,Direct Access", s["rules"])
        self.assertFalse(any("Data used" in ref for g in f["proxy-groups"] for ref in g["proxies"]))
        for path in Path("cache").glob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertNotIn("discard-me", path.read_text())
            self.assertNotIn("private-test-value", path.read_text())
        self.fetch.reset_mock()
        self.invoke("generate", "--offline")
        self.invoke("generate", "singapore")
        self.invoke("status")
        self.fetch.assert_not_called()
        self.assertEqual(f, read_mapping(self.full))
        self.assertEqual(s, read_mapping(self.sg))

    def test_fresh_offline_and_partial_failure_do_not_write(self):
        self.invoke("generate", "--offline", fail=True)
        self.fetch.assert_not_called()
        self.fetch.side_effect = [self.response(self.url), OSError(self.url)]
        self.invoke("update", fail=True)
        self.assertFalse(self.full.exists())
        self.assertFalse(any(Path("cache").glob("*.json")))

    def test_reject_missing_source_preserving_cache_and_previous_output(self):
        self.invoke("update")
        before = {p: p.read_bytes() for p in [self.full, self.sg, *Path("cache").glob("*.json")]}
        self.port += 1
        self.fetch.side_effect = [self.response(self.url), ("<html>unavailable</html>", {})]
        self.invoke("update", fail=True)
        self.fetch.side_effect = [self.response(self.url), OSError(self.url)]
        self.invoke("update", "-u", self.url, "-u", self.url + "/other", fail=True)
        self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))

    def test_secondary_validation_failure_aborts_batch(self):
        self.invoke("update")
        before = [p.read_bytes() for p in (self.full, self.sg)]
        self.port += 1
        self.engine.side_effect = [True, ConfigError("test failure")]
        self.invoke("update", fail=True)
        self.assertEqual(before, [p.read_bytes() for p in (self.full, self.sg)])
        self.assertFalse(backup_path(self.full).exists())

    def test_rollback_and_missing_backup(self):
        self.invoke("update")
        first = self.full.read_bytes(), self.sg.read_bytes()
        self.invoke("rollback", fail=True)
        self.port += 1
        self.invoke("update")
        self.assertNotEqual(first[0], self.full.read_bytes())
        self.invoke("generate", "--offline")
        self.invoke("rollback")
        self.assertEqual(first, (self.full.read_bytes(), self.sg.read_bytes()))

    def test_add_region_by_configuration_only(self):
        Path("configs/profiles/us.yaml").write_text(
            yaml.safe_dump({"region": "United States", "output": "US.yaml", "show_traffic": False})
        )
        self.invoke("update")
        result = read_mapping(Path("config/US.yaml"))
        self.assertEqual([item["name"] for item in result["proxies"]], ["US 01"])
        self.assertIn("DOMAIN-SUFFIX,arxiv.org,United States", result["rules"])
        self.assertTrue(any("Ad Block" in rule for rule in result["rules"]))

    def test_duplicate_output_rejected_before_network_access(self):
        Path("configs/profiles/copy.yaml").write_text(yaml.safe_dump({"output": self.full.name}))
        self.invoke("update", fail=True)
        self.fetch.assert_not_called()

    def test_region_cannot_overwrite_full(self):
        self.invoke("update")
        before = self.full.read_bytes()
        self.invoke("generate", "singapore", "-o", str(self.full), fail=True)
        self.assertEqual(before, self.full.read_bytes())

    def test_no_region_nodes_fails_without_writes(self):
        self.invoke("update", "--exclude", "SG", fail=True)
        self.assertFalse(self.full.exists())
        self.assertFalse(self.sg.exists())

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
