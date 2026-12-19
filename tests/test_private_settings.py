import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from local_settings import LocalSettings, load_settings
from main import main, write_yaml_config


class PrivateSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.private = Path(temp.name) / "local.yaml"
        self.output = Path(temp.name) / "output.yaml"
        self.url = "https://source.invalid/private-test-value"
        self.private.write_text(yaml.safe_dump({"subscriptions": [self.url]}))
        self.args = ["main.py", "--no-rules", "--local-config", str(self.private),
                     "-o", str(self.output)]

    def test_example_has_no_private_values(self):
        self.assertEqual(load_settings("configs/local.example.yaml"), LocalSettings())

    def test_invalid_yaml_does_not_echo_input(self):
        self.private.write_text("subscriptions: [" + self.url)
        with self.assertRaises(ValueError) as error:
            load_settings(str(self.private))
        self.assertNotIn(self.url, str(error.exception))

    @patch("main.fetch_text_with_headers")
    def test_urls_hidden_in_logs_and_generated_header(self, fetch):
        fetch.return_value = (
            "proxies: [{name: demo, type: ss, server: demo.invalid, port: 1234}]",
            {"subscription-userinfo": "total=100; download=10"},
        )
        log = io.StringIO()
        with patch.object(sys, "argv", self.args), redirect_stdout(log):
            main()
        fetch.assert_called_once_with(self.url)
        output = self.output.read_text()
        self.assertIn("1/1 reporting traffic", output)
        self.assertNotIn("private-test-value", log.getvalue() + output)
        self.assertEqual(self.output.stat().st_mode & 0o077, 0)

    @patch("main.fetch_text_with_headers")
    def test_cli_override_and_network_error_do_not_leak_link(self, fetch):
        override = self.url + "/override"
        fetch.side_effect = OSError(override)
        self.output.write_text("previous")
        log = io.StringIO()
        with patch.object(sys, "argv", self.args + ["-u", override]),\
                redirect_stdout(log), redirect_stderr(log), self.assertRaises(SystemExit):
            main()
        fetch.assert_called_once_with(override)
        self.assertNotIn("private-test-value", log.getvalue())
        self.assertEqual(self.output.read_text(), "previous")

    def test_serialization_failure_preserves_old_file(self):
        self.output.write_text("previous")
        with self.assertRaises(yaml.YAMLError):
            write_yaml_config(str(self.output), {"invalid": object()}, [])
        self.assertEqual(self.output.read_text(), "previous")
        self.assertEqual(set(self.output.parent.iterdir()), {self.output, self.private})
