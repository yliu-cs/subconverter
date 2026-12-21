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

from ..collector import FORMAT, RETENTION, STATS, error_cause, host_only, parse_event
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
        db.execute(
            "CREATE TABLE IF NOT EXISTS issues (day TEXT,device TEXT,feed TEXT,host TEXT,"
            "stage TEXT,cause TEXT,n INTEGER, PRIMARY KEY(day,device,feed,host,stage,cause))"
        )
        with db:
            db.execute("DELETE FROM issues WHERE day<?", (first_day(),))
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


def record_issue(db, day, device, feed, host, stage, cause, n=1):
    db.execute(
        "INSERT INTO issues VALUES (?,?,?,?,?,?,?) ON CONFLICT(day,device,feed,host,stage,cause) "
        "DO UPDATE SET n=n+excluded.n",
        (day, device, feed, host, stage, cause, n),
    )


def application_issue(line, reference):
    """Read CLI error reports without storing paths, query strings or raw messages."""
    stamp = re.match(
        r"^[IWEF](\d\d)(\d\d) \d\d:\d\d:\d\d(?:\.\d+)?\s+\d+\s+[\w.]+:\d+\] (.+)$", line
    )
    if not stamp:
        return None
    message = stamp[3]
    # A URL can contain strings such as "timeout" or "eof" unrelated to a failure.
    cause = error_cause(re.sub(r'https?://[^\s"]+', "", message))
    if not cause:
        return None
    target = re.search(r'https://([a-zA-Z0-9.-]+\.googleapis\.com)(?=[:/?\s"]|$)', message)
    allowed = {
        "aicode",
        "daily-cloudcode-pa",
        "cloudcode-pa",
        "businessaicode",
        "cloudaicompanion",
        "aicode-webchannel",
        "jetski-webchannel",
        "generativelanguage",
        "aiplatform",
        "businessaicode.us.rep",
        "businessaicode.eu.rep",
        "businessaicode.mtls",
        "aiplatform.us.rep",
        "aiplatform.eu.rep",
        "aiplatform.mtls",
    }
    host = host_only(target[1]) if target else None
    if host and host.removesuffix(".googleapis.com") not in allowed:
        host = None
    streaming = re.search(
        r"streamGenerate|streaming request|stream (?:read|write|error|failed)", message, re.I
    )
    if (
        not host
        and not streaming
        and not re.search(
            r"loadCodeAssist|fetchAvailableModels|fetchConfig|(?:read|write|dial) (?:tcp|udp)|"
            r"(?:Get|Post) [\"']https://|profile picture: context cancel",
            message,
            re.I,
        )
    ):
        return None
    stage = "stream" if streaming else "rpc"
    try:
        day = dt.date(reference.year, int(stamp[1]), int(stamp[2]))
        if day > reference:
            day = day.replace(year=day.year - 1)
    except ValueError:
        return None
    return day.isoformat(), host or "", (stage, cause)


def import_log(db, text, device, reference=None, *, app_only=False):
    parsed = added = 0
    for line in text.splitlines():
        event = None if app_only else parse_event(line, detailed=True)
        if event:
            host, kind, fallback, issue = event
            stamp = re.search(r"\b(20\d\d-\d\d-\d\d)[ T]\d\d:\d\d:\d\d", line)
            day = stamp[1] if stamp else dt.date.today().isoformat()
        else:
            app = application_issue(line, reference or dt.date.today())
            if not app:
                continue
            day, host, issue = app
            kind = None
        parsed += 1
        if not valid_day(day):
            continue
        digest = hashlib.sha256((device + "\0" + line).encode()).digest()
        if not db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (day, digest)).rowcount:
            continue
        if kind:
            insert(db, day, device, "log", host, {kind: 1, "fallback": int(fallback)})
        if issue:
            record_issue(db, day, device, "log" if event else "app", host, *issue)
        added += 1
    if not parsed and not app_only:
        raise ConfigError("No recognizable routes or network error reports in the log.")
    return added


def import_file(db, path, device):
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ConfigError("Logs and snapshots must be at most 32 MiB.")
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        return import_summary(db, json.loads(text), device)
    if path.suffix.lower() not in (".log", ".txt"):
        raise ConfigError("Select a JSON snapshot or a FlClash log.")
    return import_log(db, text, device, dt.date.fromtimestamp(path.stat().st_mtime))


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


def sync_antigravity(db, folder=None):
    """Import only recognized warnings and errors. Ignore the CLI's latest-log symlink."""
    folder = folder or Path.home() / ".gemini/antigravity-cli/log"
    if folder.is_symlink() or not folder.is_dir():
        return 0, 1
    total = skipped = 0
    for path in folder.glob("*.log"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            stat = path.stat()
            stamp = dt.date.fromtimestamp(stat.st_mtime)
            if stat.st_uid != os.getuid() or stat.st_size > 32 * 1024 * 1024:
                skipped += 1
                continue
            if stamp.isoformat() < first_day():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            skipped += 1
            continue
        total += import_log(db, text, "mac", stamp, app_only=True)
    return total, skipped


def error_report(db, traffic, days):
    """Count reports separately from connections. Never infer success from a selected route."""
    day = first_day(days)
    per_host = Counter()
    for host, item in traffic.items():
        for device in ("mac", "android"):
            value = item[device]
            count = value.get("direct_error", 0) + value.get("proxy_error", 0)
            if count:
                per_host[host] += count
    labels = Counter()
    for stage, cause, n in db.execute(
        """
        SELECT stage,cause,SUM(n) FROM issues i WHERE day>=? AND
        (feed!='log' OR NOT EXISTS (
            SELECT 1 FROM issues j WHERE j.day=i.day AND j.device=i.device AND
            j.feed='live' AND j.host=i.host AND j.stage=i.stage AND j.cause=i.cause
        )) GROUP BY stage,cause
    """,
        (day,),
    ):
        labels[stage + "." + cause] += n
    return {
        "dial_failures": sum(per_host.values()),
        "affected": len(per_host),
        "low_frequency": sum(1 for count in per_host.values() if count <= 2),
        "reports": dict(labels),
    }
