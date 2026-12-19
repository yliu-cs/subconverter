import json
import os
import plistlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from subconverter.engines import adapt, bundled_concord, profile_engine, resolve_engine
from subconverter.settings import ConfigError
from subconverter.validator import check_concord, check_engine


class EngineTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, "config.yaml")
        self.path.write_text("# engine: concord\nrules: []")
        self.config = {
            "geodata-mode": True,
            "global-client-fingerprint": "chrome",
            "geox-url": {"geoip": "ip", "mmdb": "db", "geosite": "site"},
            "proxy-groups": [
                {
                    "type": "url-test",
                    "name": "Auto",
                    "interval": 180,
                    "tolerance": 60,
                    "proxies": ["a", "b"],
                },
                {"type": "fallback", "name": "AI", "proxies": ["b", "a"]},
                {"type": "select", "name": "Choice", "proxies": ["AI", "Auto"]},
            ],
        }

    def test_adapt_is_pure_and_keeps_ai_order(self):
        cfg = adapt(self.config, "concord")
        self.assertEqual([g["type"] for g in cfg["proxy-groups"]], ["smart", "fallback", "select"])
        self.assertEqual(cfg["proxy-groups"][0]["tolerance"], 60)
        self.assertEqual(cfg["proxy-groups"][1]["proxies"], ["b", "a"])
        self.assertEqual(cfg["geox-url"], {"mmdb": "db", "geosite": "site"})
        self.assertNotIn("global-client-fingerprint", cfg)
        self.assertEqual(self.config["proxy-groups"][0]["type"], "url-test")
        self.assertIn("geoip", self.config["geox-url"])
        self.assertEqual(
            adapt(self.config, "concord", False)["proxy-groups"][0]["type"], "url-test"
        )
        self.assertEqual(adapt(cfg, "mihomo")["proxy-groups"][0]["type"], "url-test")

    def test_detect_real_bundle_not_standalone_install(self):
        bundle = self.path.parent / "FlClash.app"
        exe = bundle / "Contents/MacOS/FlClashCore"
        exe.parent.mkdir(parents=True)
        exe.touch()
        exe.chmod(0o700)
        with patch("subconverter.engines.FLCLASH", bundle):
            for v, name in [
                ("0.8.92", "mihomo"),
                ("0.9.5", "mihomo"),
                ("0.9.6", "concord"),
                ("0.10.0", "concord"),
            ]:
                (bundle / "Contents/Info.plist").write_bytes(
                    plistlib.dumps(
                        {"CFBundleShortVersionString": v, "CFBundleIdentifier": "com.follow.clash"}
                    )
                )
                self.assertEqual(resolve_engine("auto"), name)
            self.assertEqual(bundled_concord(), str(exe))
            self.assertEqual(resolve_engine("mihomo"), "mihomo")

    def test_header_and_external_smart_detection(self):
        self.assertEqual(profile_engine(self.path, self.config), "concord")
        self.path.write_text("# no engine here")
        self.assertEqual(profile_engine(self.path, self.config), "mihomo")
        self.assertEqual(profile_engine(self.path, adapt(self.config, "concord")), "concord")
        with self.assertRaises(ConfigError):
            check_engine(self.path, adapt(self.config, "concord"), engine="mihomo")

    def test_concord_warnings_do_not_leak_or_publish(self):
        with (
            patch("subconverter.validator.concord_binary", return_value="/bin/concord"),
            patch("subprocess.run") as run,
        ):
            for raw in (
                b"",
                b"{}",
                json.dumps({"error": "sensitive"}).encode(),
                json.dumps({"warnings": [{"level": "warning", "message": "sensitive"}]}).encode(),
                json.dumps(
                    {
                        "warnings": [
                            {"level": "info", "subject": {"kind": "node", "name": "sensitive"}}
                        ]
                    }
                ).encode(),
            ):
                run.return_value = subprocess.CompletedProcess([], 0, raw, b"")
                with self.assertRaises(ConfigError) as caught:
                    check_concord(self.path)
                self.assertNotIn("sensitive", str(caught.exception))
            run.return_value = subprocess.CompletedProcess([], 0, b'{"warnings":[]}', b"")
            self.assertTrue(check_concord(self.path))
            self.assertEqual(run.call_args.args[0][1:3], ["-t", "-c"])
            self.assertNotEqual(run.call_args.kwargs["env"]["HOME"], str(Path.home()))

    def test_no_validation_fallback_if_missing(self):
        with patch.dict(os.environ, {"CONCORD_BIN": str(self.path.parent / "missing")}):
            with self.assertRaises(ConfigError):
                check_concord(self.path)
