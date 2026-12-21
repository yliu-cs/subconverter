import io
import json
import plistlib
import socket
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from workspace import Workspace

from subconverter.cli import main
from subconverter.collector import receive
from subconverter.macos_runtime import runtime_root
from subconverter.usage import agent, recorder
from subconverter.usage.data import aggregate, database, directory, first_day, insert


class MacRecordingTests(Workspace):
    def setUp(self):
        super().setUp()
        for p in (
            patch("pathlib.Path.home", return_value=self.root),
            patch("sys.platform", "darwin"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.runtime = runtime_root()
        self.stats = directory()
        (self.runtime / "subconverter/usage").mkdir(parents=True)
        (self.runtime / ".installed").write_text("12")
        for name in ("commands.py", "recorder.py"):
            (self.runtime / "subconverter/usage" / name).touch()
        self.prefs = self.root / "Library/Preferences/com.follow.clash.plist"
        self.prefs.parent.mkdir(parents=True)
        self.plist = self.root / "Library/LaunchAgents" / (agent.LABEL + ".plist")
        self.config = {
            "external-controller": "127.0.0.1:9090",
            "secret": "example-only" * 3,
            "external-controller-cors": False,
        }
        self.write_prefs()

    def write_prefs(self):
        self.prefs.write_bytes(
            plistlib.dumps({"flutter.config": json.dumps({"patchClashConfig": self.config})})
        )
        self.prefs.chmod(0o600)

    def test_private_prefs_only(self):
        self.assertEqual(recorder.controller_key(), self.config["secret"])
        self.prefs.chmod(0o644)
        with self.assertRaises(ValueError):
            recorder.controller_key()
        for key, value in (
            ("external-controller-cors", True),
            ("external-controller", "0.0.0.0:9090"),
            ("secret", ""),
        ):
            original = self.config[key]
            self.config[key] = value
            self.write_prefs()
            with self.assertRaises(ValueError):
                recorder.controller_key()
            self.config[key] = original

    def test_verify_peer_before_auth(self):
        sock = Mock()
        sock.getsockname.return_value = ("127.0.0.1", 12345)
        output = Mock(stdout="p123\nf5\nn127.0.0.1:9090->127.0.0.1:12345\n")
        with patch.object(
            recorder.subprocess, "run", side_effect=[output, Mock(stdout=recorder.CORE + "\n")]
        ):
            recorder.verify_core(sock)
        with (
            patch("subconverter.collector.http.client.HTTPConnection") as client,
            patch.object(
                recorder.subprocess, "run", side_effect=[output, Mock(stdout="/tmp/other")]
            ),
        ):
            client.return_value.sock = sock
            with self.assertRaises(ValueError):
                next(receive(9090, self.config["secret"], verify=recorder.verify_core))
            client.return_value.request.assert_not_called()

    def test_install_and_remove_without_secrets(self):
        with (
            patch.object(agent, "launch", side_effect=[False, True, True, True]) as launch,
            redirect_stdout(io.StringIO()),
        ):
            main(["usage", "enable", "--record-mac"])
            self.assertTrue(recorder.enabled(self.stats))
            job = plistlib.loads(self.plist.read_bytes())
            self.assertEqual(job["WorkingDirectory"], str(self.runtime))
            self.assertTrue(job["RunAtLoad"])
            self.assertEqual(job["ProgramArguments"][-1], "subconverter.usage.recorder")
            for path in (self.plist, self.stats / "enabled.json"):
                self.assertNotIn(self.config["secret"], path.read_text())
            main(["usage", "disable"])
            self.assertFalse(self.plist.exists())
            self.assertFalse(recorder.enabled(self.stats))
            self.assertEqual(launch.call_args.args[0], "bootout")

    def test_bootstrap_error_preserves_old_schedule(self):
        with (
            patch.object(agent, "launch", return_value=False),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            main(["usage", "enable"])
            old = (self.stats / "enabled.json").read_bytes()
            with self.assertRaises(SystemExit):
                main(["usage", "enable", "--record-mac"])
            self.assertEqual(old, (self.stats / "enabled.json").read_bytes())
            self.assertFalse(self.plist.exists())

    def test_recorder_reload_tolerates_pending_bootout(self):
        with (
            patch.object(
                agent, "launch", side_effect=[False, True, True, True, False, True]
            ) as launch,
            patch.object(agent.time, "sleep"),
            redirect_stdout(io.StringIO()),
        ):
            main(["usage", "enable", "--record-mac"])
            main(["usage", "enable", "--record-mac", "--antigravity"])
        self.assertEqual(
            [x.args[0] for x in launch.call_args_list][-3:], ["bootout", "bootstrap", "bootstrap"]
        )
        self.assertTrue(json.loads((self.stats / "enabled.json").read_bytes())["antigravity"])

    def test_reconnect_on_timeout_stop_retrying_denied_key(self):
        self.stats.mkdir(parents=True)
        stop = Mock()
        stop.is_set.side_effect = [False, False, False, True]
        with patch.object(
            recorder, "receive", side_effect=[socket.timeout(), PermissionError()]
        ) as stream:
            recorder.collect(self.stats, stop, Mock())
        self.assertEqual(stream.call_count, 2)
        self.assertEqual((self.stats / "recorder.state").read_text(), "denied")

    def test_live_counters_survive_restart_and_exclude_overlapping_snapshots(self):
        day = first_day(1)
        host = "service.example.test"
        with database(self.stats) as db:
            for source in ("log", "stream"):
                insert(db, day, "mac", source, host, {"proxy": 22})
            insert(db, day, "mac", "native", host, {"proxy_bytes": 9})
        for _ in range(2):
            pending = {(day, host): Counter(proxy=2, direct_error=1, fallback=1)}
            recorder.persist(self.stats, pending)
            self.assertFalse(pending)
        self.assertEqual(recorder.today_counts(self.stats), (1, 6, 2))
        with database(self.stats) as db:
            item = aggregate(db, 7)[host]["mac"]
            self.assertEqual(item["proxy"], 4)
            self.assertEqual(item["proxy_bytes"], 9)
