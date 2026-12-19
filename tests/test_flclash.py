import hashlib
import io
import os
import plistlib
import subprocess
import threading
import time
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import yaml
from workspace import Workspace

from subconverter import flclash
from subconverter.macos_runtime import sync_published
from subconverter.server import make_server
from subconverter.settings import ConfigError


class FlClashTests(Workspace):
    def setUp(self):
        super().setUp()
        self.output = Path("test.yaml")
        self.output.write_text(
            yaml.safe_dump(
                {
                    "proxies": [
                        {
                            "name": "Demo",
                            "type": "ss",
                            "server": "example.invalid",
                            "port": 1234,
                            "cipher": "aes-128-gcm",
                            "password": "demo",
                        }
                    ],
                    "proxy-groups": [{"name": "Pick", "type": "select", "proxies": ["Demo"]}],
                    "rules": ["MATCH,Pick"],
                }
            )
        )
        self.plist = self.root / "Library/LaunchAgents" / (flclash.LABEL + ".plist")
        self.url = "http://127.0.0.1:17890/sub/" + "a" * 43

    def test_http_probe_does_not_count_as_client(self):
        with (
            make_server(self.output, 0) as server,
            patch.object(flclash, "PORT", server.server_port),
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = flclash.endpoint()
                self.assertTrue(flclash.ready(self.output))
                self.assertFalse(flclash.pulled(url))
                self.output.write_text(self.output.read_text() + "# changed\n")
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    url, timeout=3
                ) as res:
                    self.assertEqual(res.read(), self.output.read_bytes())
                    self.assertIn(
                        'filename="SubConverter.yaml"', res.getheader("Content-Disposition")
                    )
                for _ in range(100):
                    if flclash.pulled(url):
                        break
                    time.sleep(0.01)
                self.assertTrue(flclash.pulled(url))
                self.assertTrue(flclash.ready(self.output))
            finally:
                server.shutdown()
                worker.join(3)

    def test_private_url_not_passed_via_process_arguments(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
            flclash.open_flclash(self.url)
        self.assertNotIn("a" * 43, str(run.call_args.args))
        script = run.call_args.kwargs["input"]
        uri = script.split('URLWithString("')[1].split('"')[0]
        self.assertEqual(urlsplit(uri).netloc, "install-config")
        self.assertEqual(parse_qs(urlsplit(uri).query), {"url": [self.url]})
        self.assertIn("com.follow.clash", script)

    def test_invalid_or_public_url_is_not_sent(self):
        path = flclash.URL_FILE
        path.parent.mkdir()
        path.write_text(self.url.replace("127.0.0.1", "example.org"))
        os.chmod(path, 0o600)
        self.assertIsNone(flclash.endpoint())
        path.write_text(self.url)
        os.chmod(path, 0o644)
        self.assertIsNone(flclash.endpoint())

    def manage(self, action):
        with (
            patch("sys.platform", "darwin"),
            patch("pathlib.Path.home", return_value=self.root),
            patch("subconverter.flclash.check_engine"),
            patch("subconverter.flclash.endpoint", return_value=self.url),
            patch("socket.socket"),
            patch("subconverter.macos_runtime.shutil.which", return_value=None),
            redirect_stdout(io.StringIO()),
        ):
            flclash.manage(action, self.output)

    def test_launchd_install_repeat_and_removal(self):
        with (
            patch.object(flclash, "open_flclash") as open_link,
            patch.object(flclash, "ready", return_value=True),
            patch.object(flclash, "launch", side_effect=[False, True, True, True, True]) as ctl,
        ):
            self.manage("connect")
            job = plistlib.loads(self.plist.read_bytes())
            runtime = Path(job["WorkingDirectory"])
            self.assertTrue(
                runtime.is_relative_to(self.root / "Library/Application Support/SubConverter")
            )
            self.assertEqual((runtime / self.output).read_bytes(), self.output.read_bytes())
            self.assertEqual((runtime / ".installed").stat().st_mode & 0o077, 0)
            self.assertEqual(job["ProgramArguments"][-2:], ["--refresh-hours", "12"])
            self.assertNotIn(self.url, self.plist.read_text())
            open_link.assert_called_with(self.url)
            (runtime / flclash.PULL_FILE.parent).mkdir(exist_ok=True)
            (runtime / flclash.PULL_FILE).write_text(
                hashlib.sha256(urlsplit(self.url).path.encode()).hexdigest()
            )
            open_link.reset_mock()
            self.manage("connect")
            self.assertEqual(ctl.call_count, 3)
            open_link.assert_called_once_with()
            self.manage("disconnect")
            self.assertFalse(self.plist.exists())
            self.assertTrue(self.output.is_file())

    def test_bootstrap_failure_rolls_back(self):
        with (
            patch.object(flclash, "open_flclash"),
            patch.object(flclash, "launch", return_value=False),
            self.assertRaises(ConfigError),
        ):
            self.manage("connect")
        self.assertFalse(self.plist.exists())

    def test_only_formal_output_and_inputs_are_synchronized(self):
        with (
            patch.object(flclash, "open_flclash"),
            patch.object(flclash, "ready", return_value=True),
            patch.object(flclash, "launch", side_effect=[False, True]),
        ):
            self.manage("connect")
        runtime = Path(plistlib.loads(self.plist.read_bytes())["WorkingDirectory"])
        (runtime / ".cache").mkdir(exist_ok=True)
        previous = self.output.read_bytes()
        local = Path("config/local.yaml")
        local.write_text(
            "subscriptions: [https://sample.invalid/short-lived]\ndirect_domains: [packages.example.internal]\n"
        )
        with (
            patch("sys.platform", "darwin"),
            patch("pathlib.Path.home", return_value=self.root),
            redirect_stdout(io.StringIO()),
        ):
            sync_published({Path("preview.yaml"): b"preview"}, self.output)
            self.assertEqual((runtime / self.output).read_bytes(), previous)
            sync_published({self.output: previous + b"# next\n"}, self.output)
            self.assertEqual((runtime / self.output).read_bytes(), previous + b"# next\n")
            data = yaml.safe_load((runtime / local).read_bytes())
            self.assertEqual(data["subscriptions"], [])
            self.assertEqual(data["direct_domains"], ["packages.example.internal"])
            self.assertNotIn("short-lived", (runtime / local).read_text())
            self.assertEqual((runtime / local).stat().st_mode & 0o077, 0)

    def test_unrelated_login_item_is_untouched(self):
        self.plist.parent.mkdir(parents=True)
        original = plistlib.dumps({"Label": "unrelated", "WorkingDirectory": "/elsewhere"})
        self.plist.write_bytes(original)
        with patch.object(flclash, "launch", return_value=True), self.assertRaises(ConfigError):
            self.manage("disconnect")
        self.assertEqual(self.plist.read_bytes(), original)
