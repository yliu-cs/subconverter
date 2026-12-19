"""Optional loopback subscription endpoint. Never log request paths or secrets."""

import hashlib
import os
import re
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .settings import ConfigError, read_mapping
from .storage import transaction
from .validator import validate

URL_FILE = Path(".cache/subscription.url")
PULL_FILE = Path(".cache/subscription.last")


def subscription_handler(endpoint, read_content, *, active=lambda: True, on_get=None):
    """Serve exactly one authenticated resource without logging its URL."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            address, port = self.server.server_address[:2]
            if (
                self.headers.get_all("Host") != [f"{address}:{port}"]
                or not secrets.compare_digest(self.path.encode(), endpoint.encode())
                or not active()
            ):
                self.send_error(404)
                return
            try:
                content = read_content()
            except (OSError, ConfigError):
                self.send_error(503)
                return
            if not active():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/yaml; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="SubConverter.yaml"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("ETag", '"' + hashlib.sha256(content).hexdigest() + '"')
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(content)
                if on_get:
                    on_get()

    return Handler


def make_server(output, port):
    if not 0 <= port <= 65535 or output.is_symlink():
        raise ConfigError("Invalid listening port or output path.")
    validate(read_mapping(output))
    old = URL_FILE.read_text().strip() if URL_FILE.is_file() and not URL_FILE.is_symlink() else ""
    found = re.fullmatch(r"http://127\.0\.0\.1:\d+/sub/([A-Za-z0-9_-]{43})", old)
    secret = found.group(1) if found else secrets.token_urlsafe(32)
    endpoint = "/sub/" + secret

    def current_output():
        if output.is_symlink():
            raise OSError
        return output.read_bytes()

    def record_get():
        # Only record a completed download. Health probes use HEAD.
        try:
            with transaction() as add:
                add(PULL_FILE, hashlib.sha256(endpoint.encode()).hexdigest().encode())
        except (OSError, ConfigError):
            pass

    handler = subscription_handler(endpoint, current_output, on_get=record_get)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    host = f"127.0.0.1:{server.server_port}"
    try:
        with transaction() as add:
            add(URL_FILE, f"http://{host}{endpoint}\n".encode())
    except BaseException:
        server.server_close()
        raise
    return server


def scheduled_usage():
    if os.environ.get("SUBCONVERTER_AGENT") != "1":
        return
    from .usage.data import directory

    if not (directory() / "enabled.json").is_file():
        return
    try:
        run = subprocess.run(
            [sys.executable, "-m", "subconverter", "usage", "tick"], check=False, timeout=900
        )
        if run.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    print(
        "Scheduled analysis failed. The service will retry next cycle.", file=sys.stderr, flush=True
    )


def periodic_refresh(stop, hours):
    while not stop.wait(hours * 3600):
        try:
            result = subprocess.run(
                [sys.executable, "-m", "subconverter", "rules", "update"], check=False
            )
            if result.returncode == 0:
                continue
        except OSError:
            pass
        finally:
            scheduled_usage()
        print(
            "Public rule update failed. Serving the last valid profile.",
            file=sys.stderr,
            flush=True,
        )


def serve(output, port, hours):
    if not 0 <= hours <= 8760 or not 1 <= port <= 65535:
        raise ConfigError("Invalid port or refresh interval.")
    stop = threading.Event()
    with make_server(output, port) as server:
        print(
            f"Listening on 127.0.0.1:{port} only. Copy the private link from {URL_FILE}.",
            flush=True,
        )
        if hours:
            threading.Thread(target=periodic_refresh, args=(stop, hours), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
