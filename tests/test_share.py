import io
import ipaddress
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from workspace import Workspace

from subconverter import share
from subconverter.cli import main, parser_for
from subconverter.server import PULL_FILE, URL_FILE
from subconverter.settings import ConfigError

TEST_NET = ipaddress.IPv4Interface("192.168.20.42/24")
LOOPBACK = ipaddress.IPv4Interface("127.0.0.1/24")


def adapter(name, ip, prefix=24):
    return SimpleNamespace(
        name=name, ips=[SimpleNamespace(is_IPv4=True, ip=ip, network_prefix=prefix)]
    )


class ShareTests(Workspace):
    def setUp(self):
        super().setUp()
        self.path = Path("output/Clash.yaml")
        self.path.parent.mkdir()
        self.path.write_text(
            "# engine: concord\n"
            + yaml.safe_dump(
                {
                    "proxies": [
                        {
                            "name": "Demo",
                            "type": "trojan",
                            "server": "sample.invalid",
                            "port": 443,
                            "password": "demo",
                        }
                    ],
                    "proxy-groups": [{"name": "Pick", "type": "select", "proxies": ["Demo"]}],
                    "rules": ["MATCH,Pick"],
                }
            )
        )
        self.assertFalse(share.SESSION.exists())

    def test_interfaces_and_explicit_host_restrictions(self):
        adapters = [
            adapter("lo0", "127.0.0.1"),
            adapter("utun1", "10.1.1.4"),
            adapter("eth0", "169.254.4.1"),
            adapter("wlan0", "198.51.100.2"),
            adapter("en1", "192.168.20.42"),
            adapter("en2", "192.168.30.42", 8),
        ]
        with patch("ifaddr.get_adapters", return_value=adapters):
            self.assertEqual(share.select_interface(None), TEST_NET)
            self.assertEqual(share.select_interface("192.168.20.42"), TEST_NET)
            for host in (
                "0.0.0.0",
                "127.0.0.1",
                "::1",
                "10.1.1.4",
                "192.168.20.43",
                "198.51.100.2",
            ):
                with self.assertRaises(ConfigError):
                    share.select_interface(host)

    def test_ambiguous_network_fails_closed(self):
        with (
            patch.object(
                share,
                "lan_interfaces",
                return_value=[TEST_NET, ipaddress.IPv4Interface("10.0.0.2/24")],
            ),
            patch("socket.socket", side_effect=OSError),
        ):
            with self.assertRaisesRegex(ConfigError, "--host"):
                share.select_interface(None)

    def test_snapshot_validates_exact_android_bytes_and_no_symlinks(self):
        with (
            patch("subconverter.validator.concord_binary", return_value="/mock/concord"),
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, b'{"warnings":[]}'),
            ) as run,
        ):
            self.assertEqual(share.snapshot(self.path), self.path.read_bytes())
            self.assertEqual(run.call_args.args[0][-1], "--android")
        link = Path("link.yaml")
        link.symlink_to(self.path)
        with self.assertRaises(ConfigError):
            share.snapshot(link)
        self.path.write_text("proxies: []")
        with self.assertRaises(ConfigError):
            share.snapshot(self.path)

    def test_default_rotates_reuse_is_explicit_and_private(self):
        self.assertNotEqual(share.share_key(False), share.share_key(False))
        self.assertFalse(share.REUSABLE.exists())
        key = share.share_key(True)
        self.assertEqual(share.REUSABLE.stat().st_mode & 0o077, 0)
        self.assertEqual(key, share.share_key(True))
        self.assertNotEqual(key, share.share_key(False))
        share.REUSABLE.chmod(0o644)
        with self.assertRaises(ConfigError):
            share.share_key(True)

    def test_host_path_subnet_and_automatic_close(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        body = self.path.read_bytes()
        token = share.share_key(False)
        log = io.StringIO()
        with (
            patch.object(share, "lan_interfaces", return_value=[LOOPBACK]),
            redirect_stdout(log),
            redirect_stderr(log),
            share.LanServer(LOOPBACK, 0, token, body, 1) as server,
        ):
            self.assertTrue(server.verify_request(None, ("127.0.0.2", 0)))
            self.assertFalse(server.verify_request(None, ("127.0.1.2", 0)))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            try:
                for bad in (
                    server.url + "x",
                    server.url + "?x",
                    server.url.split("/sub/")[0] + "/",
                    urllib.request.Request(server.url, headers={"Host": "invalid.example"}),
                ):
                    with self.assertRaises(urllib.error.HTTPError) as exc:
                        opener.open(bad, timeout=2)
                    self.assertEqual(exc.exception.code, 404)
                with opener.open(
                    urllib.request.Request(server.url, method="HEAD"), timeout=2
                ) as head:
                    self.assertEqual(head.read(), b"")
                    self.assertEqual(head.headers.get("Content-Length"), str(len(body)))
                self.path.write_text("new and invalid")
                with opener.open(server.url, timeout=2) as response:
                    self.assertEqual(response.read(), body)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertIn("SubConverter.yaml", response.headers["Content-Disposition"])
                thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertFalse(server.active())
                self.assertFalse(server.verify_request(None, ("127.0.0.2", 0)))
            finally:
                server.deadline = 0
                thread.join(2)
        self.assertFalse(PULL_FILE.exists())
        self.assertFalse(URL_FILE.exists())
        self.assertNotIn(token, log.getvalue())

    def test_network_change_and_wall_clock_expiry(self):
        with share.LanServer(LOOPBACK, 0, share.share_key(False), b"demo", 600) as server:
            with patch.object(share, "lan_interfaces", return_value=[]):
                with self.assertRaisesRegex(ConfigError, "network address"):
                    server.run()
            with patch("time.time", return_value=server.expires + 1):
                self.assertFalse(server.active())

    def test_terminal_code_hides_plaintext_and_respects_width(self):
        url = "http://example.invalid/sub/" + share.share_key(False)
        log = io.StringIO()
        with (
            redirect_stdout(log),
            patch("shutil.get_terminal_size", return_value=os.terminal_size((80, 32))),
        ):
            share.display(url, time.time() + 600)
        text = log.getvalue()
        self.assertIn("\u2588", text)
        self.assertNotIn(url, text)
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((15, 40))):
            with self.assertRaisesRegex(ConfigError, "too narrow"):
                share.display(url, time.time() + 600)

    def test_cli_defaults_and_qr_reprint_without_new_server(self):
        args = parser_for(False).parse_args(["share"])
        self.assertEqual((args.port, args.ttl, args.reuse), (17891, 600, False))

        def running(server):
            self.assertEqual(share.SESSION.stat().st_mode & 0o077, 0)
            state = json.loads(share.SESSION.read_bytes())
            self.assertEqual(state["url"], server.url)
            main(["share", "--qr"])
            self.assertEqual(json.loads(share.SESSION.read_bytes()), state)
            with self.assertRaisesRegex(ConfigError, "Already sharing"):
                share.share(self.path)
            raise KeyboardInterrupt

        log = io.StringIO()
        with socket.socket() as temp:
            temp.bind(("127.0.0.1", 0))
            port = temp.getsockname()[1]
        with (
            redirect_stdout(log),
            patch.object(log, "isatty", return_value=True),
            patch.object(share, "lan_interfaces", return_value=[LOOPBACK]),
            patch.object(share, "check_concord"),
            patch.object(share.LanServer, "run", running),
            patch.object(share, "display") as show,
        ):
            main(["share", "--port", str(port)])
            self.assertEqual(show.call_count, 2)
            self.assertEqual(show.call_args_list[0], show.call_args_list[1])
            with self.assertRaisesRegex(ConfigError, "No active session"):
                share.share(self.path, qr_only=True)
        self.assertFalse(share.SESSION.exists())
        self.assertFalse(share.REUSABLE.exists())

    def test_reject_bad_limits_and_noninteractive_output(self):
        with patch("sys.stdout.isatty", return_value=True), patch.object(share, "snapshot") as snap:
            for port, ttl in [(17890, 600), (0, 600), (70000, 600), (17891, 0), (17891, 3601)]:
                with self.assertRaises(ConfigError):
                    share.share(self.path, port=port, ttl=ttl)
            snap.assert_not_called()
        with (
            redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(ConfigError, "interactive terminal"),
        ):
            share.share(self.path)
