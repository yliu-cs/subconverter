"""Opt-in background capture for the local FlClash macOS app."""

import datetime as dt
import fcntl
import http.client
import json
import os
import plistlib
import signal
import sqlite3
import subprocess
import threading
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from ..collector import receive
from ..storage import transaction
from .data import database, directory, insert, record_issue

CORE = "/Applications/FlClash.app/Contents/MacOS/FlClashCore"
STATES = {
    "waiting": "waiting for the local FlClash controller",
    "connected": "connected",
    "settings": "needs local controller, key and cross-origin settings checked",
    "unverified": "could not verify the controller process",
    "denied": "denied access by the controller. Check the key",
}


def controller_key():
    prefs = Path.home() / "Library/Preferences/com.follow.clash.plist"
    if prefs.is_symlink() or prefs.stat().st_uid != os.getuid() or prefs.stat().st_mode & 0o077:
        raise ValueError()
    raw = plistlib.loads(prefs.read_bytes())["flutter.config"]
    config = json.loads(raw)["patchClashConfig"]
    secret = config["secret"]
    if (
        config["external-controller"] != "127.0.0.1:9090"
        or config["external-controller-cors"] is not False
        or not isinstance(secret, str)
        or not secret.isascii()
        or not secret.isprintable()
        or len(secret) < 16
    ):
        raise ValueError()
    return secret


def verify_core(sock):
    # Verify the peer of this particular loopback connection before sending a credential.
    peer = f"n127.0.0.1:9090->127.0.0.1:{sock.getsockname()[1]}"
    result = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-a", "-iTCP:9090", "-sTCP:ESTABLISHED", "-Fpn"],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    pid = ""
    for line in result.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        if line == peer and pid.isdigit():
            process = subprocess.run(
                ["/bin/ps", "-p", pid, "-o", "comm="],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            if process.stdout.strip() == CORE:
                return
    raise ValueError()


def enabled(root):
    try:
        return json.loads((root / "enabled.json").read_bytes()).get("record_mac") is True
    except (OSError, ValueError, AttributeError):
        return False


def collect(root, stop, add_event):
    state = None
    rejected = None

    def status(new):
        nonlocal state
        if new != state:
            with transaction() as add:
                add(root / "recorder.state", new.encode())
            state = new

    while not stop.is_set():
        try:
            secret = controller_key()
        except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
            status("settings")
        else:
            if secret != rejected:
                status("waiting")
                try:
                    with closing(
                        receive(
                            9090,
                            secret,
                            verify=verify_core,
                            connected=lambda: status("connected"),
                            detailed=True,
                        )
                    ) as stream:
                        for event in stream:
                            if stop.is_set():
                                return
                            add_event(event)
                    status("waiting")
                except PermissionError:
                    rejected = secret
                    status("denied")
                except (ValueError, subprocess.SubprocessError):
                    status("unverified")
                except (OSError, http.client.HTTPException):
                    status("waiting")
        stop.wait(5)


def persist(root, pending):
    if pending:
        with database(root) as db:
            for (day, host), counts in pending.items():
                if any(
                    counts[key]
                    for key in ("direct", "proxy", "direct_error", "proxy_error", "reject")
                ):
                    insert(db, day, "mac", "live", host, counts)
                for key, n in counts.items():
                    if isinstance(key, tuple):
                        record_issue(db, day, "mac", "live", host, *key, n)
        pending.clear()


def run(root, stop):
    pending = defaultdict(Counter)
    guard = threading.Lock()

    def add_event(event):
        host, outcome, fallback, issue = event
        with guard:
            row = pending[dt.date.today().isoformat(), host]
            if outcome:
                row[outcome] += 1
                row["fallback"] += int(fallback)
            if issue:
                row[issue] += 1

    worker = threading.Thread(target=collect, args=(root, stop, add_event), daemon=True)
    worker.start()
    while True:
        stop.wait(5)
        if not enabled(root):
            stop.set()
        with guard:
            persist(root, pending)
        if stop.is_set():
            return
        if not worker.is_alive():
            raise RuntimeError("collector stopped")


def today_counts(root):
    path = root / "usage.sqlite"
    if not path.is_file() or path.is_symlink():
        return (0, 0, 0)
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(
            """SELECT COUNT(*),TOTAL(direct+proxy+direct_error+proxy_error+reject),
            TOTAL(direct_error+proxy_error) FROM daily WHERE day=? AND device='mac' AND feed='live'""",
            (dt.date.today().isoformat(),),
        ).fetchone()


def main():
    os.umask(0o077)
    root = directory()
    if os.getenv("SUBCONVERTER_AGENT") != "1" or root.is_symlink() or not enabled(root):
        return
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    with (root / ".recorder.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(root, stop)


if __name__ == "__main__":
    main()
