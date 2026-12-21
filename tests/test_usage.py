import collections
import io
import json
import os
import sqlite3
import threading
from contextlib import closing, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from workspace import Workspace

from subconverter import collector
from subconverter.cli import main
from subconverter.server import periodic_refresh
from subconverter.settings import ConfigError, LocalSettings, load_profiles
from subconverter.usage import data, judge
from subconverter.usage.commands import assess
from subconverter.usage.data import aggregate, database, first_day, import_file, insert, sync_mac
from subconverter.usage.policy import DomainIndex

HOST = "media.example.test"
SAMPLE = f"[TCP] 127.0.0.1:1234(app) --> {HOST}:443 match Match using Group[test node]"
FAIL = f"[UDP] dial DIRECT (match Domain) 127.0.0.1:1234 --> {HOST}:443 error: timed out"
MATCH = {"rules": ["MATCH,default"]}


def sample_db(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE usage_records(day INTEGER,host TEXT,direct INTEGER,app TEXT,up INTEGER,down INTEGER)"
        )
        db.executemany(
            "INSERT INTO usage_records VALUES (?,?,?,?,?,?)",
            [
                (int(first_day(age).replace("-", "")), host, direct, app, 20, 30)
                for age, host, direct, app in (
                    (1, HOST, 1, "fake-app"),
                    (1, HOST, 1, "other-app"),
                    (1, HOST, 0, "fake-app"),
                    (1, HOST, 0, "concord"),
                    (1, "192.168.0.1", 1, "fake-app"),
                    (31, HOST, 1, "fake-app"),
                )
            ],
        )


class CollectorTests(Workspace):
    def test_selector_dial_failure_without_leaf(self):
        for route, outcome in (
            ("Direct Access", "direct_error"),
            ("Direct Access[DIRECT]", "direct_error"),
            ("Direct Access[test node]", "proxy_error"),
            ("Proxy Select", "proxy_error"),
        ):
            event = collector.parse_event(FAIL.replace("DIRECT", route))
            self.assertEqual(event, (HOST, outcome, False))

    def test_retained_fields(self):
        self.assertEqual(
            collector.host_only("https://Example.org:443/path?private=excluded#x"), "example.org"
        )
        self.assertEqual(collector.host_only("[2606:4700:4700::1111]:53"), "2606:4700:4700::1111")
        for host in (
            "localhost",
            "169.254.5.1",
            "[fe80::1]:80",
            "10.0.2.3",
            "192.168.1.2",
            "a.local",
            "user@example.test",
            "file:///home/log",
            "x" * 32 + ".test",
            None,
        ):
            self.assertIsNone(collector.host_only(host))
        self.assertEqual(collector.parse_event(SAMPLE), (HOST, "proxy", True))
        self.assertEqual(collector.parse_event(FAIL), (HOST, "direct_error", False))
        self.assertEqual(
            collector.parse_event(FAIL.replace("DIRECT", "Auto Group")),
            (HOST, "proxy_error", False),
        )
        self.assertEqual(
            collector.parse_event(SAMPLE.replace("[test node]", "[DIRECT]")), (HOST, "direct", True)
        )
        self.assertEqual(
            collector.parse_event(SAMPLE.replace("[test node]", "[REJECT]")), (HOST, "reject", True)
        )
        self.assertIsNone(collector.parse_event(SAMPLE.replace("127.0.0.1:1234(app)", "concord")))
        self.assertIsNone(collector.parse_event("not a connection"))

    def test_synthetic_stream_loopback_only_and_no_redirect(self):
        seen = []

        class Simulated(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                if len(seen) == 1:
                    self.send_response(200)
                    self.end_headers()
                    for payload in (SAMPLE, FAIL, "ignored"):
                        self.wfile.write((json.dumps({"payload": payload}) + "\n").encode())
                else:
                    self.send_response(302)
                    self.send_header("Location", "/cannot-follow")
                    self.end_headers()

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Simulated) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                self.assertEqual(
                    list(collector.receive(server.server_port, "sample")),
                    [(HOST, "proxy", True), (HOST, "direct_error", False)],
                )
                with self.assertRaises(PermissionError):
                    list(collector.receive(server.server_port, "sample"))
            finally:
                server.shutdown()
                thread.join(3)
        self.assertEqual(seen, [("/logs?level=info", "Bearer sample")] * 2)

    def test_record_and_export_on_stop(self):
        out = self.root / "android.json"

        def stream(*args):
            yield collector.parse_event(SAMPLE)
            yield collector.parse_event(FAIL)
            raise KeyboardInterrupt()

        messages = io.StringIO()
        with (
            closing(collector.open_db(self.root / "phone/daily.sqlite")) as db,
            patch.object(collector, "receive", side_effect=stream),
            patch.object(collector.getpass, "getpass", return_value="demo-only"),
            patch.object(collector.sys.stdin, "isatty", return_value=True),
            redirect_stdout(messages),
        ):
            collector.record(db, 9090, out)
        self.assertEqual(
            json.loads(out.read_text())["rows"], [[first_day(1), HOST, 0, 1, 1, 0, 0, 1]]
        )
        self.assertEqual(out.stat().st_mode & 0o077, 0)
        for secret in (HOST, "demo-only", "127.0.0.1", "test node"):
            self.assertNotIn(secret, messages.getvalue())
        self.assertNotIn("demo-only", out.read_text())

    def test_merge_deduplication_and_retention(self):
        native = self.root / "native.sqlite"
        sample_db(native)
        before = native.read_bytes()
        daily = self.root / "android.json"
        log = self.root / "sample.log"
        log.write_text(
            f"Log(logLevel: LogLevel.info, payload: {SAMPLE}, dateTime: {first_day(1)} 12:34:56)\n"
        )
        with (
            closing(collector.open_db(self.root / "phone/daily.sqlite")) as stream,
            redirect_stdout(io.StringIO()),
        ):
            collector.flush(
                stream,
                {
                    (first_day(age), HOST): collections.Counter(proxy=8, fallback=2)
                    for age in (1, 31)
                },
            )
            collector.export_summary(stream, daily)
        self.assertEqual(len(json.loads(daily.read_bytes())["rows"]), 1)
        with database(self.root) as db:
            self.assertEqual(import_file(db, log, "android"), 1)
            self.assertEqual(import_file(db, log, "android"), 0)
            self.assertEqual(aggregate(db, 7)[HOST]["android"]["proxy"], 1)
            for _ in range(2):
                self.assertEqual(sync_mac(db, native), 1)
                self.assertEqual(import_file(db, daily, "android"), 1)
            insert(db, first_day(31), "mac", "native", HOST, {"direct_bytes": 10})
        with database(self.root) as db:
            item = aggregate(db, 7)[HOST]
            self.assertEqual(item["android"]["proxy"], 8)
            self.assertEqual(item["mac"]["direct_bytes"], 100)
            self.assertEqual(item["mac"]["proxy_bytes"], 50)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM daily").fetchone()[0], 3)
        self.assertEqual(native.read_bytes(), before)
        self.assertEqual((self.root / "usage.sqlite").stat().st_mode & 0o077, 0)
        for content in (b"fake-app", b"127.0.0.1", b"test node"):
            self.assertNotIn(content, (self.root / "usage.sqlite").read_bytes())

    def test_bad_summary_is_rolled_back(self):
        path = self.root / "mac.json"
        path.write_text(
            json.dumps(
                {
                    "format": collector.FORMAT,
                    "rows": [
                        [first_day(1), HOST, 0, 1, 0, 0, 0, 0],
                        [first_day(1), HOST, 1, -1, 0, 0, 0, 0],
                    ],
                }
            )
        )
        with self.assertRaises(ConfigError), database(self.root) as db:
            import_file(db, path, "mac")
        with database(self.root) as db:
            self.assertFalse(aggregate(db, 7))


class AnalysisTests(Workspace):
    def test_ordered_domain_index_including_providers(self):
        index = DomainIndex(
            [
                "DOMAIN-KEYWORD,early,DIRECT",
                "RULE-SET,test,proxy",
                "DOMAIN,exact.example.test,DIRECT",
                "MATCH,other",
            ],
            {"test": ["DOMAIN-SUFFIX,example.test"]},
        )
        self.assertEqual(index.lookup("early.example.test")[1], "DIRECT")
        self.assertEqual(index.lookup("exact.example.test")[1], "proxy")
        self.assertEqual(index.lookup("another.test")[1], "other")

    def test_multiday_evidence_and_policy_limits(self):
        config = {
            "rules": ["DOMAIN,existing.test,proxy", "MATCH,default"],
            "proxies": [{"server": "node.test"}],
            "proxy-groups": [{"url": "https://probe.test/path"}],
        }
        settings = LocalSettings(
            direct_domains=["fixed.test"],
            system_dns=["+.corp.test"],
            rules=["DOMAIN-SUFFIX,manual.test,DIRECT"],
        )
        protected = [
            "api.openai.com",
            "fixed.test",
            "a.corp.test",
            "manual.test",
            "node.test",
            "probe.test",
            "1.1.1.1",
            "existing.test",
        ]
        with database(self.root) as db:
            for day in (first_day(2), first_day(1)):
                for host in protected + [HOST, "conflict.test", "blocked.test"]:
                    insert(db, day, "mac", "stream", host, {"proxy": 8, "direct_error": 3})
                insert(
                    db, day, "android", "stream", "conflict.test", {"direct": 7, "proxy_error": 3}
                )
                insert(db, day, "android", "stream", "blocked.test", {"reject": 1})
                insert(
                    db,
                    day,
                    "mac",
                    "stream",
                    "once.test",
                    {"proxy": 9, "direct_error": 5 if day == first_day(1) else 0},
                )
            result, index = assess(config, {}, settings, aggregate(db, 7), 7, False)
        self.assertEqual(
            {index[r["id"]]: r["signal"] for r in result["cases"]},
            {
                HOST: "try_proxy",
                "conflict.test": "device_conflict",
                "once.test": "connection_failures",
            },
        )
        self.assertEqual(result["decision"], "consider_update")
        self.assertNotIn(".test", json.dumps(result))

    def test_native_bytes_are_not_connection_counts(self):
        with database(self.root) as db, patch("subconverter.usage.judge.subprocess.run") as run:
            insert(db, first_day(1), "mac", "native", HOST, {"direct_bytes": 9999999})
            result, private = assess(MATCH, {}, LocalSettings(), aggregate(db, 7), 7, True)
            self.assertEqual(result["decision"], "empty")
            self.assertFalse(private)
            run.assert_not_called()

    def test_route_already_matches_but_high_failure_count_remains_visible(self):
        config = {"rules": ["RULE-SET,google-cn,Direct Access", "MATCH,default"]}
        entries = {"google-cn": ["DOMAIN-SUFFIX,example.test"]}
        settings = LocalSettings(direct_domains=["fixed.example.test"])
        with database(self.root) as db:
            for day in (first_day(1), first_day(2)):
                for name in (HOST, "fixed.example.test"):
                    insert(db, day, "mac", "live", name, {"direct": 6, "proxy_error": 40})
            result, index = assess(config, entries, settings, aggregate(db, 7), 7, False)
        self.assertEqual(
            result["failures_by_source"]["google-cn"], {"addresses": 2, "failures": 160}
        )
        self.assertEqual(list(index.values()), [HOST])
        self.assertEqual(result["decision"], "investigate")
        self.assertNotIn(".test", json.dumps(result))

    def test_model_rejects_wrong_direction_unknown_and_incomplete_ids(self):
        evidence = {"summary": {}, "devices": {}, "cases": [{"id": "H1", "signal": "try_direct"}]}
        base = {"id": "H1", "action": "try_direct", "reason": "route_difference"}
        for rows in (
            [],
            [base, base],
            [dict(base, action="try_proxy")],
            [dict(base, id="H2")],
            [dict(base, reason="private.test")],
        ):

            def response(argv, *, current=rows, **kw):
                Path(argv[argv.index("--output-last-message") + 1]).write_text(
                    json.dumps({"decisions": current})
                )

            with (
                patch.object(judge.shutil, "which", return_value="demo"),
                patch.object(judge.subprocess, "run", side_effect=response),
                self.assertRaises(ConfigError),
            ):
                judge.codex_decisions(evidence)


class ScheduleTests(Workspace):
    def setUp(self):
        super().setUp()
        self.stats = self.root / "private"
        self.native = self.root / "mock.sqlite"
        self.agent = self.root / "runtime"
        self.out = self.root / "output" / load_profiles()["full"].output
        self.out.parent.mkdir()
        self.out.write_text(yaml.safe_dump(MATCH))
        for target, value in (
            ("subconverter.usage.commands.directory", self.stats),
            ("subconverter.usage.commands.runtime_root", self.agent),
            ("subconverter.usage.data.directory", self.stats),
        ):
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        source = patch.object(data, "MAC_DB", self.native)
        source.start()
        self.addCleanup(source.stop)

    def invoke(self, *args, fail=False):
        log = io.StringIO()
        fetch = Mock(side_effect=AssertionError("no network"))
        with redirect_stdout(log), redirect_stderr(log):
            if fail:
                with self.assertRaises(SystemExit):
                    main(["usage", *args], fetch=fetch)
            else:
                main(["usage", *args], fetch=fetch)
        self.assertNotIn(HOST, log.getvalue())
        return log.getvalue()

    def prepare(self):
        feature = self.agent / "subconverter/usage/commands.py"
        feature.parent.mkdir(parents=True)
        feature.touch()
        (self.agent / ".installed").write_text("12")
        sample_db(self.native)
        inbox = self.root / "sync"
        inbox.mkdir()
        (inbox / "android.json").write_text(
            json.dumps(
                {
                    "format": collector.FORMAT,
                    "rows": [[first_day(age), HOST, 0, 6, 4, 0, 0, 0] for age in (1, 2)],
                }
            )
        )
        return str(inbox)

    def test_defaults_do_nothing_and_demo_is_isolated(self):
        with (
            patch("subconverter.usage.commands.sync_mac") as read,
            patch.object(judge.subprocess, "run") as model,
        ):
            self.assertIn("disabled", self.invoke("status"))
            self.invoke("tick")
            self.assertIn("Suggested changes: 1", self.invoke("demo"))
            self.assertFalse(self.stats.exists())
            self.invoke("enable", fail=True)
            self.invoke("tick")
            self.assertFalse((self.stats / "enabled.json").exists())
            read.assert_not_called()
            model.assert_not_called()

    def test_opt_in_tick_model_boundary_and_retry(self):
        inbox = self.prepare()
        snapshot = self.out.read_bytes()
        result = self.stats / "result.json"
        last = self.stats / "last-analysis"

        def reply(argv, **kw):
            self.assertIn("--ephemeral", argv)
            self.assertIn("read-only", argv)
            self.assertNotIn(HOST, kw["input"])
            self.assertNotIn(str(self.stats), kw["input"])
            payload = json.loads(kw["input"].splitlines()[-1])
            self.assertNotIn("failures_by_source", payload)
            self.assertEqual(payload["cases"][0]["signal"], "try_proxy")
            self.assertEqual(payload["devices"]["android"]["direct_error"], 8)
            self.assertEqual(payload["devices"]["mac"]["direct_bytes"], 100)
            Path(argv[argv.index("--output-last-message") + 1]).write_text(
                json.dumps(
                    {
                        "decisions": [
                            {"id": "H1", "action": "try_proxy", "reason": "route_difference"}
                        ]
                    }
                )
            )

        with (
            patch.object(judge.shutil, "which", return_value="demo"),
            patch.object(judge.subprocess, "run", side_effect=reply) as model,
            patch("subconverter.usage.commands.sync_mac", wraps=sync_mac) as native,
        ):
            self.invoke("enable", "--codex", "--inbox", inbox)
            native.assert_not_called()
            self.invoke("tick")
            self.assertFalse(result.exists())
            last.write_text(first_day(8))
            self.invoke("tick")
            self.invoke("tick")
            self.assertEqual(native.call_count, 1)
            self.assertEqual(model.call_count, 1)
            self.assertIn("Suggested changes: 1", self.invoke("status"))
            self.assertNotIn(HOST, result.read_text())
            self.assertEqual(
                json.loads((self.stats / "private-index.json").read_text()), {"H1": HOST}
            )
            old = result.read_bytes()
            model.side_effect = OSError("sensitive message")
            last.write_text(first_day(8))
            self.assertNotIn("sensitive message", self.invoke("tick", fail=True))
            self.assertIn("Last scheduled run failed", self.invoke("status"))
            self.assertEqual(result.read_bytes(), old)
            self.assertEqual(last.read_text(), first_day(8))
            self.invoke("disable")
            self.invoke("tick")
            self.assertEqual(model.call_count, 2)
        self.assertEqual(self.out.read_bytes(), snapshot)

    def test_phone_only_when_native_unavailable(self):
        inbox = self.prepare()
        self.native.unlink()
        self.invoke("enable", "--inbox", inbox)
        (self.stats / "last-analysis").write_text(first_day(8))
        self.assertIn("Suggested changes: 1", self.invoke("tick"))
        self.assertFalse((self.stats / "last-sync").exists())

    def test_server_only_runs_opted_in_agent_after_refresh_attempt(self):
        self.stats.mkdir()
        marker = self.stats / "enabled.json"
        for enabled, agent, expected in ((False, "1", 1), (True, "0", 1), (True, "1", 2)):
            if enabled:
                marker.touch()
            stop = Mock()
            stop.wait.side_effect = [False, True]
            with (
                patch.dict(os.environ, {"SUBCONVERTER_AGENT": agent}),
                patch("subconverter.server.subprocess.run", return_value=Mock(returncode=1)) as run,
                redirect_stderr(io.StringIO()),
            ):
                periodic_refresh(stop, 12)
                self.assertEqual(run.call_count, expected)
                if expected == 2:
                    self.assertEqual(run.call_args.args[0][-2:], ["usage", "tick"])
