"""Read FlClash aggregates and keep the minimum data needed for a rolling review."""

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

from ..collector import FORMAT, RETENTION, STATS, host_only, parse_event
from ..macos_runtime import runtime_root
from ..settings import ConfigError

COLUMNS = (*STATS, "direct_bytes", "proxy_bytes")
MAC_DB = Path.home() / "Library/Application Support/com.follow.clash/usage.sqlite"


def directory():
    # A deployed agent's current directory is the corresponding runtime_root().
    root = Path.cwd() if os.environ.get("SUBCONVERTER_AGENT") == "1" else runtime_root()
    return root.parent / "Usage" / root.name


def first_day(days=RETENTION):
    return (dt.date.today() - dt.timedelta(days=days - 1)).isoformat()


@contextmanager
def database(root):
    if root.is_symlink() or root.parent.is_symlink():
        raise ConfigError("The statistics directory cannot be a symbolic link.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    path = root / "usage.sqlite"
    if path.is_symlink():
        raise ConfigError("Invalid statistics file.")
    with closing(sqlite3.connect(path, timeout=10)) as db:
        path.chmod(0o600)
        db.execute("PRAGMA secure_delete=ON")
        db.execute(
            "CREATE TABLE IF NOT EXISTS daily (day TEXT,device TEXT,feed TEXT,host TEXT,"
            + ",".join(f"{k} INTEGER" for k in COLUMNS)
            + ", PRIMARY KEY(day,device,feed,host))"
        )
        db.execute("CREATE TABLE IF NOT EXISTS seen(day TEXT, id BLOB PRIMARY KEY)")
        with db:
            db.execute("DELETE FROM daily WHERE day<?", (first_day(),))
            db.execute("DELETE FROM seen WHERE day<?", (first_day(),))
            yield db


def valid_day(value):
    parsed = dt.date.fromisoformat(value)
    return value == parsed.isoformat() and first_day() <= value <= dt.date.today().isoformat()


def insert(db, day, device, feed, host, counts):
    values = [counts.get(k, 0) for k in COLUMNS]
    if not all(type(n) is int and 0 <= n < 2**50 for n in values):
        raise ConfigError("Invalid counter value.")
    mode = "+" if feed in ("log", "live") else "max"
    update = ",".join(
        f"{k}={k}+excluded.{k}" if mode == "+" else f"{k}=max({k},excluded.{k})" for k in COLUMNS
    )
    db.execute(
        "INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day,device,feed,host) DO UPDATE SET "
        + update,
        (day, device, feed, host, *values),
    )


def sync_mac(db, path=None):
    """Read daily bytes only. The client's database uses WAL and local YYYYMMDD dates."""
    if path is None:
        path = MAC_DB
    if not path.is_file():
        raise ConfigError(
            "FlClash usage database missing. Check that traffic statistics are enabled."
        )
    totals = {}
    with closing(
        sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as source:
        source.execute("PRAGMA query_only=ON")
        source.execute("PRAGMA trusted_schema=OFF")
        if not source.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='usage_records'"
        ).fetchone():
            raise ConfigError("Incompatible FlClash database.")
        for stamp, raw, direct, size in source.execute(
            """
              SELECT day,host,direct,SUM(up+down) FROM usage_records
              WHERE day>=? AND host<>'' AND app<>'concord' GROUP BY day,host,direct""",
            (int(first_day().replace("-", "")),),
        ):
            day = dt.datetime.strptime(str(stamp), "%Y%m%d").date().isoformat()
            host = host_only(raw)
            if host and valid_day(day) and size > 0:
                counts = totals.setdefault((day, host), Counter())
                counts["direct_bytes" if direct else "proxy_bytes"] += size
    for (day, host), counts in totals.items():
        insert(db, day, "mac", "native", host, counts)
    return len(totals)


def import_summary(db, data, device):
    if (
        not isinstance(data, dict)
        or data.get("format") != FORMAT
        or not isinstance(data.get("rows"), list)
    ):
        raise ConfigError("Use a JSON snapshot exported by this project.")
    imported = 0
    for row in data["rows"]:
        if not isinstance(row, list) or len(row) != 2 + len(STATS):
            raise ConfigError("Invalid snapshot row.")
        day, raw, *values = row
        host = host_only(raw)
        if host and host == raw and valid_day(day):
            insert(db, day, device, "stream", host, dict(zip(STATS, values)))
            imported += 1
    return imported


def import_log(db, text, device):
    # FlClash 0.9.6 exports Log(..., payload: [TCP] ..., dateTime: ...).
    parsed = added = 0
    for line in text.splitlines():
        event = parse_event(line)
        if not event:
            continue
        parsed += 1
        stamp = re.search(r"\b(20\d\d-\d\d-\d\d)[ T]\d\d:\d\d:\d\d", line)
        day = stamp[1] if stamp else dt.date.today().isoformat()
        if not valid_day(day):
            continue
        digest = hashlib.sha256((device + "\0" + line).encode()).digest()
        if not db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (day, digest)).rowcount:
            continue
        host, kind, fallback = event
        insert(db, day, device, "log", host, {kind: 1, "fallback": int(fallback)})
        added += 1
    if not parsed:
        raise ConfigError(
            "No recognizable TCP or UDP routes in the log. Check the log level or import a snapshot."
        )
    return added


def import_file(db, path, device):
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ConfigError("Logs and snapshots must be at most 32 MiB.")
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        return import_summary(db, json.loads(text), device)
    if path.suffix.lower() not in (".log", ".txt"):
        raise ConfigError("Select a JSON snapshot or a FlClash log.")
    return import_log(db, text, device)


def aggregate(db, days):
    """Prefer continuous observations over overlapping log exports for each device/day/host."""
    result = {}
    query = (
        """SELECT day, device, host, feed, """
        + ",".join(COLUMNS)
        + """ FROM daily d
      WHERE day>=? AND (d.feed NOT IN ('log','stream') OR NOT EXISTS (
        SELECT 1 FROM daily c
        WHERE c.day=d.day AND c.device=d.device AND c.feed='live' AND c.host=d.host
      )) AND (d.feed!='log' OR NOT EXISTS (
        SELECT 1 FROM daily c
        WHERE c.day=d.day AND c.device=d.device AND c.feed='stream' AND c.host=d.host
      )) ORDER BY day,host"""
    )
    for day, device, host, _, *values in db.execute(query, (first_day(days),)):
        row = result.setdefault(
            host,
            {
                "days": set(),
                "observed": {"mac": set(), "android": set()},
                "failure_days": {"mac": Counter(), "android": Counter()},
                "mac": Counter(),
                "android": Counter(),
            },
        )
        row["days"].add(day)
        if any(values[:5]):
            row["observed"][device].add(day)
        counts = dict(zip(COLUMNS, values))
        for path in ("direct", "proxy"):
            if counts[path + "_error"]:
                row["failure_days"][device][path] += 1
        row[device].update(counts)
    return result
