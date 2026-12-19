"""Short-lived, same-subnet access to one validated profile for Android FlClash."""

import fcntl
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import stat
import sys
import tempfile
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import ifaddr
import segno

from .engines import profile_engine
from .server import subscription_handler
from .settings import ConfigError, read_mapping
from .storage import transaction
from .validator import check_concord, check_mihomo, validate

LOCK = Path(".cache/share.lock")
SESSION = Path(".cache/share-session.json")
REUSABLE = Path(".cache/share.key")
PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def lan_interfaces():
    """Keep physical Ethernet and Wi-Fi addresses, ignoring tunnels and virtual bridges."""
    addresses = []
    for adapter in ifaddr.get_adapters():
        if not adapter.name.startswith(("en", "eth", "wl", "lan")):
            continue
        for item in adapter.ips:
            if not item.is_IPv4:
                continue
            interface = ipaddress.IPv4Interface((item.ip, item.network_prefix))
            if any(interface.network.subnet_of(net) for net in PRIVATE):
                addresses.append(interface)
    return addresses


def select_interface(host):
    choices = lan_interfaces()
    if host:
        choices = [addr for addr in choices if str(addr.ip) == host]
    if not choices:
        raise ConfigError("No private LAN IPv4 address available. Check Wi-Fi or specify --host.")
    if len(choices) == 1:
        return choices[0]
    # UDP connect uses the routing table without sending packets.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            default = sock.getsockname()[0]
        for addr in choices:
            if str(addr.ip) == default:
                return addr
    except OSError:
        pass
    raise ConfigError(
        "Multiple network interfaces found. Use --host to select the interface on the phone's subnet."
    )


def private_read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ConfigError("Missing sharing key or unsafe file permissions.")
    return path.read_text(encoding="utf-8").strip()


def share_key(reuse):
    if reuse and REUSABLE.exists():
        token = private_read(REUSABLE)
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise ConfigError("Invalid phone key. Remove .cache/share.key and scan again.")
        return token
    token = secrets.token_urlsafe(32)
    if reuse:
        with transaction() as add:
            add(REUSABLE, token.encode())
    return token


def snapshot(output):
    """Pin the exact bytes that passed validation so replacements cannot race a download."""
    if output.is_symlink() or not output.is_file():
        raise ConfigError("Generate a full profile first. LAN sharing rejects symbolic links.")
    with os.fdopen(os.open(output, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ConfigError("Only regular files can be shared.")
        content = stream.read()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "profile.yaml")
        path.write_bytes(content)
        config = read_mapping(path)
        validate(config)
        if profile_engine(path, config) == "concord":
            check_concord(path, android=True)
        else:
            check_mihomo(path)
    return content


class LanServer(ThreadingHTTPServer):
    """Bind a single interface and accept clients from its IPv4 subnet only."""

    def __init__(self, interface, port, token, content, ttl):
        self.interface = interface
        self.expires = time.time() + ttl
        self.deadline = time.monotonic() + ttl
        endpoint = "/sub/" + token
        handler = subscription_handler(
            endpoint,
            lambda: content,
            active=self.active,
            on_get=lambda: print("Profile sent. Confirm the import on your phone.", flush=True),
        )
        super().__init__((str(interface.ip), port), handler)
        self.url = f"http://{interface.ip}:{self.server_port}{endpoint}"

    def active(self):
        return time.monotonic() < self.deadline and time.time() < self.expires

    def verify_request(self, request, client_address):
        return self.active() and ipaddress.IPv4Address(client_address[0]) in self.interface.network

    def run(self):
        next_check = 0
        while self.active():
            if time.monotonic() >= next_check:
                if self.interface not in lan_interfaces():
                    raise ConfigError("The network address changed. Sharing stopped.")
                next_check = time.monotonic() + 1
            self.timeout = max(0, min(1, self.deadline - time.monotonic()))
            self.handle_request()


def display(url, expires):
    """Use fixed contrast for both light and dark terminal themes."""
    code = segno.make_qr(url, error="m")
    width, _ = code.symbol_size(border=4)
    if shutil.get_terminal_size().columns < width:
        raise ConfigError(f"Terminal too narrow. Resize to at least {width} columns and try again.")
    print("Android FlClash > Profiles > + > QR code")
    print("Use a trusted LAN. HTTP is unencrypted. Keep the QR code private.")
    print(
        f"Expires at {time.strftime('%H:%M:%S', time.localtime(expires))}. Press Ctrl+C in the sharing terminal to stop early."
    )
    sys.stdout.write("\033[97;40m")
    try:
        code.terminal(out=sys.stdout, compact=True, border=4)
    finally:
        sys.stdout.write("\033[0m")
        sys.stdout.flush()


def redisplay():
    try:
        session = json.loads(private_read(SESSION))
        if session["expires"] <= time.time():
            raise ConfigError("Sharing session expired.")
        url = session["url"]
        match = re.fullmatch(r"http://([0-9.]+):[0-9]{1,5}/sub/[A-Za-z0-9_-]{43}", url)
        if not match or not any(str(addr.ip) == match[1] for addr in lan_interfaces()):
            raise ConfigError("Sharing address no longer valid. Start a new session.")
        display(url, session["expires"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise ConfigError("Sharing is not ready. Try again shortly.") from None


def share(output, host=None, port=17891, ttl=600, *, qr_only=False, reuse=False):
    if not sys.stdout.isatty():
        raise ConfigError("Use an interactive terminal to keep the QR code out of logs.")
    if not 1 <= ttl <= 3600 or not 1024 <= port <= 65535 or port == 17890:
        raise ConfigError(
            "Use 1-3600 seconds and a port from 1024 to 65535. Port 17890 is reserved for the local service."
        )
    LOCK.parent.mkdir(mode=0o700, exist_ok=True)
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if qr_only:
                return redisplay()
            raise ConfigError(
                "Already sharing. Run share --qr to display the code again."
            ) from None
        SESSION.unlink(missing_ok=True)
        if qr_only:
            raise ConfigError("No active session. Run uv run subconverter share first.")
        interface = select_interface(host)
        content = snapshot(output)
        token = share_key(reuse)
        try:
            try:
                server = LanServer(interface, port, token, content, ttl)
            except OSError:
                raise ConfigError(
                    "Cannot listen on this address. Check the interface or choose another --port."
                ) from None
            with server:
                with transaction() as add:
                    add(
                        SESSION, json.dumps({"url": server.url, "expires": server.expires}).encode()
                    )
                if reuse:
                    print(
                        "Run share --reuse at the same address next time to refresh the saved phone profile."
                    )
                display(server.url, server.expires)
                server.run()
        except KeyboardInterrupt:
            pass
        finally:
            SESSION.unlink(missing_ok=True)
        print("LAN sharing stopped.")
