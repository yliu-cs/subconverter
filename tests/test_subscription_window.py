"""Time-limited subscriptions must never be polled by the background task."""

import io
from contextlib import redirect_stdout
from threading import Barrier
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from subconverter.cache import ResponseCache
from subconverter.models import Source
from subconverter.settings import ConfigError
from subconverter.subscription import collect


class WindowTests(TestCase):
    def test_concurrent_fetch_keeps_source_priority_and_deduplicates_urls(self):
        barrier = Barrier(4)

        def fetch(url):
            barrier.wait(timeout=4)
            return (
                "proxies: [{name: SG, type: trojan, server: sample.invalid, port: 443, password: demo}]",
                {},
            )

        request = Mock(side_effect=fetch)
        sources = [Source(f"https://sample.invalid/{i}", str(i)) for i in range(4)]
        with redirect_stdout(io.StringIO()):
            nodes, _ = collect(sources + [sources[0]], ResponseCache(request))
        self.assertEqual([node.name for node in nodes], [f"[{i}] SG" for i in [0, 1, 2, 3, 0]])
        self.assertEqual(request.call_count, 4)

    def test_private_denials_happen_only_once_and_reveal_no_urls(self):
        url = "https://sample.invalid/private-value"
        for status in (401, 403, 404):
            request = Mock(side_effect=HTTPError(url, status, url, {}, None))
            with self.assertRaises(ConfigError) as err:
                collect([Source(url)], ResponseCache(request))
            self.assertIn(f"HTTP {status}", str(err.exception))
            self.assertIn("5-minute", str(err.exception))
            self.assertNotIn("private-value", str(err.exception))
            request.assert_called_once_with(url)

    @patch("subconverter.cache.time.sleep")
    def test_timeout_retries_once(self, wait):
        request = Mock(side_effect=[URLError(TimeoutError()), ("ok", {})])
        self.assertEqual(
            ResponseCache(request).read("https://sample.invalid/", "rules", 1), ("ok", {})
        )
        self.assertEqual(request.call_count, 2)
        wait.assert_called_once()
        failing = Mock(side_effect=TimeoutError())
        with self.assertRaises(ConfigError):
            ResponseCache(failing).read("https://sample.invalid/", "rules", 1)
        self.assertEqual(failing.call_count, 2)
