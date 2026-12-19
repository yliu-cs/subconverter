"""Only publish fresh responses after the entire generation has succeeded."""

import base64
import hashlib
import json
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

from .settings import ConfigError


class ResponseCache:
    def __init__(
        self, fetch, offline=False, directory=Path(".cache"), binary=None, offline_rules=False
    ):
        self.fetch = fetch
        self.offline = offline
        self.offline_rules = offline_rules
        self.directory = directory
        self.pending = {}
        self.binary = binary
        self.entries = {}
        self.timestamps = {}

    def path(self, url, kind):
        key = hashlib.sha256(url.encode()).hexdigest()
        return self.directory / f"{kind}-{key}.json"

    def _request(self, url):
        # Only retry transient failures. Never repeat a denied or expired request.
        try:
            return self.fetch(url)
        except HTTPError as exc:
            if exc.code not in (408, 502, 503, 504):
                raise
        except (URLError, TimeoutError, ConnectionError) as exc:
            if isinstance(getattr(exc, "reason", exc), ssl.SSLCertVerificationError):
                raise
        time.sleep(0.4)
        return self.fetch(url)

    def read(self, url, kind, index):
        path = self.path(url, kind)
        what = "subscription" if kind == "subscription" else "rule source"
        offline = self.offline or (kind == "rules" and self.offline_rules)
        try:
            if offline or path in self.pending:
                raw = self.pending[path] if path in self.pending else path.read_bytes()
                entry = json.loads(raw)
                self.timestamps[path] = entry.get("fetched", 0)
                body = entry["body"]
                return (
                    base64.b64decode(body, validate=True) if entry.get("binary") else body
                ), entry["headers"]
            body, headers = self._request(url)
            safe = {k: v for k, v in headers.items() if k == "subscription-userinfo"}
            self.timestamps[path] = int(time.time())
            binary = isinstance(body, bytes)
            self.pending[path] = json.dumps(
                {
                    "body": base64.b64encode(body).decode() if binary else body,
                    "headers": safe,
                    "binary": binary,
                    "fetched": self.timestamps[path],
                },
                ensure_ascii=False,
            ).encode()
            return body, safe
        except Exception as exc:
            if offline:
                raise ConfigError(
                    f"Missing or invalid cache for {what} {index}. Run update first."
                ) from None
            status = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            hint = ""
            if (
                kind == "subscription"
                and isinstance(exc, HTTPError)
                and exc.code in (401, 403, 404)
            ):
                hint = "Check that the 5-minute subscription window is open."
            raise ConfigError(f"Could not fetch {what} {index} ({status}). {hint}") from None
