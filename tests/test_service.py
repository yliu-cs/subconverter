import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from workspace import Workspace

from subconverter.server import URL_FILE, make_server, periodic_refresh


class ServiceTests(Workspace):
    def test_loopback_and_private_subscription_url(self):
        path = Path("demo.yaml")
        data = {
            "proxies": [
                {
                    "name": "demo",
                    "type": "trojan",
                    "server": "example.invalid",
                    "password": "demo",
                    "port": 443,
                }
            ],
            "proxy-groups": [{"name": "Pick", "type": "select", "proxies": ["demo"]}],
            "rules": ["MATCH,Pick"],
        }
        path.write_text(yaml.safe_dump(data))
        with make_server(path, 0) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertEqual(URL_FILE.stat().st_mode & 0o077, 0)
            url = URL_FILE.read_text().strip()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for target in (
                    url + "wrong",
                    url.rsplit("/", 1)[0],
                    urllib.request.Request(url, headers={"Host": "example.invalid"}),
                ):
                    with self.assertRaises(urllib.error.HTTPError) as exc:
                        opener.open(target, timeout=3)
                    self.assertEqual(exc.exception.code, 404)
                for i in range(2):
                    path.write_text(yaml.safe_dump(data) + f"# {i}\n")
                    with opener.open(url, timeout=3) as res:
                        self.assertEqual(res.read(), path.read_bytes())
                        self.assertEqual(res.headers["Cache-Control"], "no-store")
            finally:
                server.shutdown()
                worker.join(3)
        with make_server(path, 0):
            self.assertEqual(url.split("/")[-1], URL_FILE.read_text().strip().split("/")[-1])

    def test_refresh_only_after_timer(self):
        stop = Mock()
        stop.wait.side_effect = [False, True]
        with patch("subconverter.server.subprocess.run", return_value=Mock(returncode=0)) as run:
            periodic_refresh(stop, 12)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][-2:], ["rules", "update"])
        stop.wait.assert_called_with(43200)
