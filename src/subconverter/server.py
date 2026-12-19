"""Optional loopback subscription endpoint. Never log request paths or secrets."""

import hashlib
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


def make_server(output, port):
    if not 0 <= port <= 65535 or output.is_symlink():
        raise ConfigError("Invalid listening port or output path.")
    validate(read_mapping(output))
    old = URL_FILE.read_text().strip() if URL_FILE.is_file() and not URL_FILE.is_symlink() else ""
    found = re.fullmatch(r"http://127\.0\.0\.1:\d+/sub/([A-Za-z0-9_-]{43})", old)
    secret = found.group(1) if found else secrets.token_urlsafe(32)
    endpoint = "/sub/" + secret

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if self.headers.get("Host") != host or not secrets.compare_digest(
                self.path.encode(), endpoint.encode()
            ):
                self.send_error(404)
                return
            try:
                if output.is_symlink():
                    raise OSError
                content = output.read_bytes()
            except OSError:
                self.send_error(503)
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
                # Only record a completed download. Health probes use HEAD.
                try:
                    with transaction() as add:
                        add(PULL_FILE, hashlib.sha256(endpoint.encode()).hexdigest().encode())
                except (OSError, ConfigError):
                    pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    host = f"127.0.0.1:{server.server_port}"
    try:
        with transaction() as add:
            add(URL_FILE, f"http://{host}{endpoint}\n".encode())
    except BaseException:
        server.server_close()
        raise
    return server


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
        print("Public rule update failed. Serving the last valid profile.", file=sys.stderr, flush=True)


def serve(output, port, hours):
    if not 0 <= hours <= 8760 or not 1 <= port <= 65535:
        raise ConfigError("Invalid port or refresh interval.")
    stop = threading.Event()
    with make_server(output, port) as server:
        print(f"Listening on 127.0.0.1:{port} only. Copy the private link from {URL_FILE}.", flush=True)
        if hours:
            threading.Thread(target=periodic_refresh, args=(stop, hours), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
