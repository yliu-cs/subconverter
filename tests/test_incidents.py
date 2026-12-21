import datetime as dt
import io
import json
from collections import Counter
from contextlib import redirect_stdout
from unittest.mock import patch

from workspace import Workspace

from subconverter.collector import parse_event
from subconverter.rules.audit import match
from subconverter.settings import LocalSettings, public
from subconverter.usage import data, recorder
from subconverter.usage.commands import assess, print_errors


class IncidentTests(Workspace):
    def test_unattributed_socket_errors_have_no_host_and_no_raw_data(self):
        day = dt.date.today()
        start = f"E{day:%m%d} 11:00:00.123 12 stream.go:23] "
        for message, stage, cause in (
            ("write tcp 192.0.2.1:12: broken pipe", "rpc", "broken_pipe"),
            ("stream read: unexpected EOF", "stream", "eof"),
            ('Get "https://example.invalid/private": context canceled', "rpc", "cancelled"),
            (
                "streaming request failed after 8 retries: connection reset by peer",
                "stream",
                "reset",
            ),
        ):
            self.assertEqual(
                data.application_issue(start + message, day), (day.isoformat(), "", (stage, cause))
            )
        self.assertIsNone(data.application_issue(start + "File reader EOF", day))
        self.assertIsNone(
            data.application_issue(
                start + 'Get "https://aicode.googleapis.com/eof?timeout=9": HTTP 200', day
            )
        )
        for message, reason in (
            ("HTTP 429", "rate_limit"),
            ("HTTP/2 503", "http_5xx"),
            ("status code: 403", "http_4xx"),
            ("failed after 8 retries", "retries_exhausted"),
        ):
            self.assertEqual(
                data.application_issue(start + "streaming request: " + message, day)[2],
                ("stream", reason),
            )

    def test_routing_is_exact_for_dedicated_endpoints(self):
        rules = public("custom")["rules"] + ["MATCH,default"]
        apis = [
            "daily-cloudcode-pa",
            "cloudcode-pa",
            "aicode",
            "aicode-webchannel",
            "jetski-webchannel",
            "cloudaicompanion",
            "businessaicode",
            "businessaicode.eu.rep",
            "businessaicode.us.rep",
            "businessaicode.mtls",
        ]
        for label in apis:
            host = label + ".googleapis.com"
            self.assertEqual(match(host, rules, {})[0], "AI Services")
            self.assertEqual(match("test." + host, rules, {})[0], "default")
        for label in [
            "storage",
            "oauth2",
            "www",
            "unrelated",
            "aiplatform",
            "discoveryengine",
            "other-aicode",
        ]:
            self.assertEqual(match(label + ".googleapis.com", rules, {})[0], "default")
        self.assertEqual(match("www.googletagmanager.com", rules, {})[0], "Proxy Select")
        self.assertEqual(match("other.googletagmanager.com", rules, {})[0], "default")
        self.assertTrue(all("PROCESS-NAME,agy" in rule for rule in rules if "aiplatform" in rule))

    def test_dial_and_relay_are_separate(self):
        host = "probe.example.test"
        for text, category in [
            ("broken pipe", "broken_pipe"),
            ("unexpected EOF", "eof"),
            ("connection refused", "refused"),
            ("lookup host: no such host", "dns"),
            ("context deadline exceeded", "timeout"),
            ("reset by peer", "reset"),
            ("TLS handshake failed", "handshake"),
            ("x509: expired", "certificate"),
            ("network unreachable", "unreachable"),
        ]:
            prefix = f"[TCP] dial Direct Access 127.0.0.1:10 --> {host}:443 error: "
            self.assertEqual(
                parse_event(prefix + text, detailed=True),
                (host, "direct_error", False, ("dial", category)),
            )
            relay = f"[TCP] read 127.0.0.1:10 --> {host}:443 error: " + text
            self.assertEqual(
                parse_event(relay, detailed=True), (host, None, False, ("transport", category))
            )
        self.assertIsNone(
            parse_event("[TCP] read 127.0.0.1:10 --> 10.0.0.1:443 error: EOF", detailed=True)
        )

    def test_low_frequency_and_protected_failures_dont_disappear(self):
        root = self.root / "stats"
        day = data.first_day(1)
        recorder.persist(
            root,
            {
                (day, "app.example.test"): Counter({"proxy_error": 1, ("dial", "timeout"): 1}),
                (day, "agent.example.test"): Counter({("transport", "eof"): 1}),
                (day, "fixed.example.test"): Counter({"direct_error": 1}),
            },
        )
        with data.database(root) as db:
            traffic = data.aggregate(db, 7)
            report = data.error_report(db, traffic, 7)
            result, ids = assess(
                {"rules": ["MATCH,Proxy"]},
                {},
                LocalSettings(direct_domains=["fixed.example.test"]),
                traffic,
                7,
                False,
            )
        self.assertEqual(report["dial_failures"], 2)
        self.assertEqual(report["low_frequency"], 2)
        self.assertEqual(report["reports"], {"dial.timeout": 1, "transport.eof": 1})
        self.assertEqual(list(ids.values()), ["app.example.test"])
        self.assertEqual(result["decision"], "investigate")
        self.assertEqual(recorder.today_counts(root), (2, 2, 2))

    def test_cli_logs_are_local_only_deduplicated_and_redacted(self):
        folder = self.root / "diagnostics"
        folder.mkdir()
        stamp = dt.date.today().strftime("%m%d")
        start = f"W{stamp} 09:50:19.123456 1234 worker.go:12] "
        lines = [
            start
            + 'Post "https://daily-cloudcode-pa.googleapis.com/v1internal:loadCodeAssist?private=dummy": EOF',
            start
            + 'Post "https://aicode.googleapis.com/v1internal:streamGenerateContent": write: broken pipe',
            start + "streamGenerateContent: context deadline exceeded",
            start + "File reader error: EOF",
            start + "unrelated token private-content",
            start + "[TCP] dial DIRECT (match Match) 127.0.0.1:10 --> other.test:80 error: EOF",
        ]
        p = folder / "app.log"
        p.write_text("\n".join(lines))
        (folder / "duplicate.log").symlink_to(p)
        with data.database(self.root / "stats") as db:
            self.assertEqual(data.sync_antigravity(db, folder), (3, 0))
            self.assertEqual(data.sync_antigravity(db, folder), (0, 0))
            self.assertFalse(data.aggregate(db, 7))
            report = data.error_report(db, {}, 7)
            self.assertEqual(
                report["reports"], {"rpc.eof": 1, "stream.broken_pipe": 1, "stream.timeout": 1}
            )
            self.assertEqual(report["dial_failures"], 0)
            out = io.StringIO()
            with redirect_stdout(out):
                print_errors(report)
            self.assertNotIn("googleapis", out.getvalue())
            contents = "\n".join(db.iterdump())
            for marker in (
                "dummy",
                "private-content",
                "v1internal",
                "other.test",
                "example.invalid",
            ):
                self.assertNotIn(marker, contents)
            with patch("subconverter.usage.judge.subprocess.run") as model:
                evidence, _ = assess(
                    {"rules": ["MATCH,default"]},
                    {},
                    LocalSettings(),
                    data.aggregate(db, 7),
                    7,
                    True,
                )
                model.assert_not_called()
                self.assertNotIn("rpc.eof", json.dumps(evidence))
