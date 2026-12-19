"""Only publish fresh responses after the entire generation has succeeded."""

import base64
import hashlib
import json
import time
from pathlib import Path

from .settings import ConfigError


class ResponseCache:
    def __init__(self, fetch, offline=False, directory=Path(".cache"), binary=None):
        self.fetch = fetch
        self.offline = offline
        self.directory = directory
        self.pending = {}
        self.binary = binary
        self.entries = {}
        self.timestamps = {}

    def path(self, url, kind):
        key = hashlib.sha256(url.encode()).hexdigest()
        return self.directory / f"{kind}-{key}.json"

    def read(self, url, kind, index):
        path = self.path(url, kind)
        what = "subscription" if kind == "subscription" else "rule source"
        try:
            if self.offline or path in self.pending:
                raw = self.pending[path] if path in self.pending else path.read_bytes()
                entry = json.loads(raw)
                self.timestamps[path] = entry.get("fetched", 0)
                body = entry["body"]
                return (
                    base64.b64decode(body, validate=True) if entry.get("binary") else body
                ), entry["headers"]
            body, headers = self.fetch(url)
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
            if self.offline:
                raise ConfigError(f"Missing or invalid cache for {what} {index}. Run update first.") from None
            raise ConfigError(f"Could not fetch {what} {index} ({type(exc).__name__}).") from None
