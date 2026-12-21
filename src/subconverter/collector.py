"""Standalone phone-side collector. Only the Python standard library is needed."""

import argparse
import collections
import datetime as dt
import getpass
import http.client
import ipaddress
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

FORMAT = "subconverter-daily-v1"
RETENTION = 30
STATS = ("direct", "proxy", "direct_error", "proxy_error", "reject", "fallback")
NONPUBLIC = (
    "local",
    "lan",
    "internal",
    "localhost",
    "localdomain",
    "intranet",
    "home.arpa",
    "arpa",
    "onion",
)
TAG = re.compile(r"\[(?:TCP|UDP)\]\s+(.+)")
DEST = re.compile(r" --> (\S+) (.*)")
ERRORS = (
    (
        "certificate",
        r"certificate (?:has expired|verify|signed|is |error|invalid)|x509:|certificate_verify_failed|bad certificate",
    ),
    ("dns", r"no such host|dns (?:resolve|lookup)|name resolution|lookup .+:"),
    ("broken_pipe", r"broken pipe|\bepipe\b"),
    ("reset", r"reset by peer|connection reset|econnreset|rst_stream"),
    ("refused", r"connection refused|econnrefused|os error 61\b"),
    ("unreachable", r"unreachable|no route to host"),
    ("timeout", r"timed out|\btime[- ]?out\b(?![=:]\s*\d)|deadline exceeded"),
    ("eof", r"\beof\b|unexpected end of (?:file|stream)"),
    ("handshake", r"handshake (?:error|failed|failure)|tls:|ssl_error"),
    ("closed", r"connection (?:was )?closed|closed network connection|goaway"),
    ("cancelled", r"context cancel[l]?ed"),
    ("rate_limit", r"(?:status(?: code)?[=: ]+|HTTP(?:/[12](?:\.\d)?)? )429\b|resource_exhausted"),
    ("http_5xx", r"(?:status(?: code)?[=: ]+|HTTP(?:/[12](?:\.\d)?)? )5\d\d\b"),
    ("http_4xx", r"(?:status(?: code)?[=: ]+|HTTP(?:/[12](?:\.\d)?)? )4\d\d\b"),
    (
        "retries_exhausted",
        r"retries exhausted|failed after \d+ retr(?:ies|y attempts)|retry limit exceeded",
    ),
)


def error_cause(message):
    """Return a fixed category. Never expose the original error string."""
    return next((name for name, pattern in ERRORS if re.search(pattern, message, re.I)), None)


def host_only(value):
    """Drop paths, ports and query strings. Never retain source addresses or credentials."""
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if not value or len(value) > 4096 or any(c.isspace() for c in value):
        return None
    try:
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            parsed = urlsplit(value if "://" in value else "//" + value)
            if (
                parsed.scheme not in ("", "http", "https", "ws", "wss", "tcp", "udp")
                or parsed.username is not None
                or parsed.password is not None
            ):
                return None
            if parsed.port == 0:
                return None
            name = (parsed.hostname or "").rstrip(".").encode("idna").decode("ascii")
            try:
                ip = ipaddress.ip_address(name)
            except ValueError:
                parts = name.split(".")
                if (
                    len(parts) < 2
                    or len(name) > 253
                    or parts[-1].isdigit()
                    or any(name == suffix or name.endswith("." + suffix) for suffix in NONPUBLIC)
                ):
                    return None
                if not all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in parts
                ):
                    return None
                if any(re.fullmatch(r"[a-z0-9_-]{32,}", label) for label in parts):
                    return None
                return name
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.is_global and not ip.is_multicast and not ip.is_reserved and "%" not in str(ip):
            return str(ip)
    except (ValueError, UnicodeError):
        pass
    return None


def parse_event(line, *, detailed=False):
    """Read the route portion of a Concord/Mihomo log; ignore other application logs."""
    found = TAG.search(line)
    if not found:
        return None
    text = found[1]
    match = DEST.search(text)
    if not match or re.search(r"(?:^| )concord(?:\(.*?\))? -->", text):
        return None
    host = host_only(match[1])
    if not host:
        return None
    tail = match[2]
    failed = text.startswith("dial ") and tail.startswith("error:")
    cause = None
    if failed:
        route = text[5 : match.start()].partition(" (match ")[0]
        # Without a match clause, strip the source endpoint after the group name.
        route = re.sub(r" (?:\[[^]]+\]|\S+):\d+(?:\(.*\))?$", "", route)
        cause = error_cause(tail) or "other"
    elif detailed and (
        tail.startswith("error:")
        or " error:" in tail
        or (" using " not in tail and not tail.startswith("using ") and error_cause(tail))
    ):
        # A relay failure must never add a second dial or a successful route.
        return host, None, False, ("transport", error_cause(tail) or "other")
    elif " using " in tail or tail.startswith("using "):
        route = tail.rsplit("using ", 1)[-1].partition(", dateTime:")[0].strip()
    else:
        return None
    last = route.rsplit("[", 1)[-1].rstrip("]").strip().upper()
    if last.startswith("REJECT") or "Ad Block" in route:
        key = "reject"
    else:
        # Dial failures often omit the leaf proxy. The built-in Direct Access
        # selector defaults to DIRECT. An explicit leaf always wins.
        direct = last == "DIRECT" or route.startswith("DIRECT ") or route == "Direct Access"
        key = "direct" if direct else "proxy"
        if failed:
            key += "_error"
    fallback = bool(re.search(r"\bmatch MATCH\b|doesn't match any rule", text, re.I))
    event = (host, key, fallback)
    if detailed:
        issue = ("dial", cause) if cause and key != "reject" else None
        return *event, issue
    return event


def receive(port, secret, *, verify=None, connected=None, detailed=False):
    """No redirect, proxy or remote host. A failed request must not expose log contents."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=75)
    try:
        if verify:
            conn.connect()
            verify(conn.sock)
            conn.auto_open = False
        conn.request("GET", "/logs?level=info", headers={"Authorization": "Bearer " + secret})
        resp = conn.getresponse()
        if resp.status != 200:
            raise PermissionError(f"HTTP {resp.status}")
        if connected:
            # The macOS worker flushes on its own timer. A quiet stream is healthy.
            if conn.sock is not None:
                conn.sock.settimeout(None)
            connected()
        while True:
            line = resp.readline(65537)
            if not line:
                break
            if len(line) > 65536:
                raise ValueError("overlong event")
            try:
                payload = json.loads(line).get("payload")
            except (ValueError, AttributeError):
                continue
            if isinstance(payload, str):
                event = parse_event(payload, detailed=detailed)
                if event:
                    yield event
    finally:
        conn.close()


def flush(db, pending):
    with db:
        for (day, host), counts in pending.items():
            db.execute(
                "INSERT INTO daily VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(day,host) DO UPDATE SET "
                + ",".join(f"{key}={key}+excluded.{key}" for key in STATS),
                (day, host, *(counts[key] for key in STATS)),
            )
        db.execute(
            "DELETE FROM daily WHERE day<?",
            ((dt.date.today() - dt.timedelta(days=RETENTION - 1)).isoformat(),),
        )
    pending.clear()


def record(db, port, export=None, interval=900):
    if not sys.stdin.isatty() or not 60 <= interval <= 86400:
        raise ValueError("use a terminal")
    key = getpass.getpass("Local FlClash controller key (hidden): ")
    if not key or not key.isascii() or not key.isprintable() or not 1 <= port <= 65535:
        raise ValueError("invalid key or port")
    pending = collections.defaultdict(collections.Counter)
    print(
        "Recording daily totals locally. Press Ctrl+C to stop. The key stays in memory.", flush=True
    )
    stamp = time.monotonic()
    next_export = stamp
    dirty = False

    def persist():
        nonlocal stamp, next_export, dirty
        flush(db, pending)
        stamp = time.monotonic()
        if export and dirty and stamp >= next_export:
            export_summary(db, export)
            next_export = stamp + interval
            dirty = False

    try:
        while True:
            with closing(receive(port, key)) as stream:
                while True:
                    try:
                        host, outcome, fallback = next(stream)
                    except StopIteration:
                        break
                    except PermissionError:
                        raise
                    except (OSError, http.client.HTTPException):
                        print("Local log stream unavailable. Retrying in 5 seconds.", flush=True)
                        break
                    dirty = True
                    counts = pending[dt.date.today().isoformat(), host]
                    counts[outcome] += 1
                    counts["fallback"] += int(fallback)
                    if time.monotonic() - stamp >= 10 or len(pending) >= 100:
                        persist()
            persist()
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        flush(db, pending)
        if export and dirty:
            export_summary(db, export)


def export_summary(db, path):
    if path.suffix.lower() != ".json" or path.is_symlink():
        raise ValueError("JSON output required")
    flush(db, {})
    rows = list(db.execute("SELECT * FROM daily ORDER BY day,host"))
    if not rows:
        raise ValueError("empty")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            json.dump({"format": FORMAT, "rows": rows}, f, separators=(",", ":"))
        os.replace(temp, path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    print(
        f"Exported {len(rows)} daily totals. Share this private file only with your own computer."
    )


def open_db(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("invalid storage")
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    path.chmod(0o600)
    db.execute("PRAGMA secure_delete=ON")
    db.execute(
        "CREATE TABLE IF NOT EXISTS daily (day TEXT,host TEXT,"
        + ",".join(f"{k} INTEGER" for k in STATS)
        + ", PRIMARY KEY(day,host))"
    )
    return db


def main():
    parser = argparse.ArgumentParser(description="Summarize FlClash connections on this device")
    actions = parser.add_subparsers(dest="action", required=True)
    capture = actions.add_parser("record")
    capture.add_argument("--port", type=int, default=9090)
    capture.add_argument(
        "--export", type=Path, help="Write periodic atomic snapshots to this JSON file"
    )
    capture.add_argument(
        "--interval", type=int, default=900, help="Snapshot interval in seconds (60 to 86400)"
    )
    actions.add_parser("export").add_argument("file", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with closing(open_db(Path.home() / ".subconverter-events" / "daily.sqlite")) as db:
            if args.action == "record":
                record(db, args.port, args.export, args.interval)
            else:
                export_summary(db, args.file)
    except (OSError, ValueError, sqlite3.Error, http.client.HTTPException):
        parser.error("Check the local controller, key, records and export directory.")


if __name__ == "__main__":
    main()
