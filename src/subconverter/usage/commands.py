"""Opt-in daily counts and periodic rule assessment. No rule writes or automatic publication."""

import datetime as dt
import fcntl
import json
import shutil
import sqlite3
from pathlib import Path

from ..macos_runtime import runtime_root
from ..rules.audit import from_output
from ..settings import ConfigError, LocalSettings, load_settings, read_mapping
from ..storage import transaction
from .data import (
    aggregate,
    database,
    directory,
    error_report,
    first_day,
    import_file,
    insert,
    sync_antigravity,
    sync_mac,
)
from .judge import codex_decisions, decision, local_decisions
from .policy import analyze


def register(sub):
    usage = sub.add_parser(
        "usage", help="Local routing statistics and assessment across devices (off by default)"
    )
    actions = usage.add_subparsers(dest="operation", required=True)
    for name, desc in (
        ("sync", "Read daily totals from the Mac FlClash traffic database"),
        ("status", "Show the schedule and latest assessment"),
        ("disable", "Disable scheduled statistics"),
        ("tick", "Run scheduled work only when enabled and due"),
        ("demo", "Use synthetic data without recording or calling a model"),
    ):
        actions.add_parser(name, help=desc)
    errors = actions.add_parser(
        "errors", help="Inspect all local failure counts without model calls"
    )
    errors.add_argument("--days", type=int, default=30)
    collect = actions.add_parser(
        "import", help="Merge an exported FlClash log or recorder JSON file"
    )
    collect.add_argument("file", type=Path)
    collect.add_argument("--device", choices=["mac", "android"], default="android")
    for name, desc in (
        ("analyze", "Assess recent observations"),
        ("enable", "Enable daily statistics and periodic assessments"),
    ):
        cmd = actions.add_parser(name, help=desc)
        cmd.add_argument(
            "--days", type=int, default=7, help="Analysis window in days (default 7, maximum 30)"
        )
        cmd.add_argument(
            "--codex",
            action="store_true",
            help="Ask the signed-in Codex CLI to assess anonymized statistics",
        )
        if name == "enable":
            cmd.add_argument(
                "--antigravity",
                action="store_true",
                help="Include local Antigravity CLI error reports during scheduled checks",
            )
            cmd.add_argument(
                "--record-mac",
                action="store_true",
                help="Record local FlClash connection events in the background at login",
            )
            cmd.add_argument(
                "--inbox", type=Path, help="Private directory for android.json and mac.json only"
            )


def due(root, key, days):
    path = root / key
    return (
        not path.exists()
        or (dt.date.today() - dt.date.fromisoformat(path.read_text())).days >= days
    )


def save(root, files):
    with transaction() as add:
        for name, value in files.items():
            raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            add(root / name, raw.encode())


def print_errors(report):
    print(
        f"Dial failures {report['dial_failures']} | affected addresses {report['affected']} | addresses with 1-2 failures {report['low_frequency']}"
    )
    if report["reports"]:
        print("Detailed log signals (reports can overlap, not additional connection counts)")
        for cause, count in sorted(report["reports"].items()):
            print(f"  {cause} | {count}")


def print_result(result):
    labels = {
        "keep": "No rule changes recommended",
        "investigate": "Check network, node or fallback behavior first",
        "consider_update": "Consider adjusting exact domain routes",
        "empty": "Insufficient data for an assessment",
    }
    print(
        f"{result['as_of']} | {result['days']} days | {result['engine']} | {labels[result['decision']]}"
    )
    for device, counts in result["devices"].items():
        events = sum(
            counts.get(key, 0)
            for key in ("direct", "proxy", "reject", "direct_error", "proxy_error")
        )
        failures = sum(counts.get(key, 0) for key in ("direct_error", "proxy_error"))
        size = sum(counts.get(key, 0) for key in ("direct_bytes", "proxy_bytes"))
        print(
            f"{device} | addresses {counts['addresses']} | connections {events or 'n/a'} | failures {failures if events else 'n/a'} | bytes {size or 'n/a'}"
        )
    if "error_report" in result:
        print_errors(result["error_report"])
    sources = result.get("failures_by_source", {})
    if sources:
        print("Dial failures grouped by current static rules:")
        for source in sorted(sources, key=lambda k: -sources[k]["failures"]):
            counts = sources[source]
            print(f"  {source} | addresses {counts['addresses']} | failures {counts['failures']}")
    actions = [r["action"] for r in result["decisions"]]
    direct, proxy = actions.count("try_direct"), actions.count("try_proxy")
    print(
        f"Suggested changes: {direct + proxy} ({direct} direct, {proxy} proxy)"
        f" | investigate {actions.count('investigate')} | subscription rules unchanged"
    )


def assess(config, entries, settings, traffic, days, with_codex):
    evidence, private = analyze(config, entries, settings, traffic)
    results = codex_decisions(evidence) if with_codex else local_decisions(evidence["cases"])
    has_events = any(
        counts.get(key)
        for counts in evidence["devices"].values()
        for key in ("direct", "proxy", "direct_error", "proxy_error", "reject")
    )
    result = {
        "as_of": dt.date.today().isoformat(),
        "days": days,
        "engine": "Codex" if with_codex and evidence["cases"] else "Local",
        "decision": decision(results) if results or has_events else "empty",
        "decisions": results,
        **evidence,
    }
    return result, private


def demo():
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        with database(Path(folder)) as db:
            for d in (first_day(2), first_day(1)):
                insert(
                    db,
                    d,
                    "android",
                    "stream",
                    "download.example.org",
                    {"direct_error": 3, "proxy": 7},
                )
                insert(db, d, "mac", "native", "download.example.org", {"proxy_bytes": 200000})
                insert(
                    db, d, "android", "stream", "assets.example.org", {"fallback": 10, "proxy": 10}
                )
            stats = aggregate(db, 7)
        result, _ = assess({"rules": ["MATCH,default"]}, {}, LocalSettings(), stats, 7, False)
        print("Simulation only. No device data read or model called.")
        print_result(result)


def execute(args, root, output):
    op = args.operation
    enabled = root / "enabled.json"
    today = dt.date.today().isoformat()
    if op == "disable":
        if enabled.is_file() and json.loads(enabled.read_bytes()).get("record_mac"):
            from .agent import setup

            setup(root, False)
        enabled.unlink(missing_ok=True)
        print("Scheduled statistics, background recording and assessment disabled.")
        return
    if op == "status":
        print(
            "Scheduled statistics enabled" if enabled.is_file() else "Scheduled statistics disabled"
        )
        if enabled.is_file():
            cfg = json.loads(enabled.read_bytes())
            print(f"Every {cfg['days']} days | Codex assessment {'on' if cfg['codex'] else 'off'}")
            if cfg.get("antigravity"):
                print("Antigravity CLI error import enabled (local only)")
            if cfg.get("record_mac"):
                from .agent import report

                report(root)
            if (root / "last-sync").is_file():
                print(f"Last Mac usage sync: {(root / 'last-sync').read_text()}")
            if (root / "last-error").is_file():
                print(
                    "Last scheduled run failed. The next cycle will retry. Only completed results appear below."
                )
        if (root / "result.json").is_file():
            print_result(json.loads((root / "result.json").read_bytes()))
        return
    days = getattr(args, "days", 7)
    if op == "enable":
        base = runtime_root()
        if (
            not (base / ".installed").is_file()
            or not 0 < int((base / ".installed").read_text()) <= 24
            or not (base / "subconverter/usage/commands.py").is_file()
        ):
            raise ConfigError(
                "Run flclash connect with a public rule refresh interval of 1 to 24 hours first."
            )
        if not 1 <= days <= 30:
            raise ConfigError("Choose an analysis window of 1 to 30 days.")
        if args.codex and not shutil.which("codex"):
            raise ConfigError("Install Codex CLI and sign in first.")
        inbox = args.inbox.absolute() if args.inbox else root / "inbox"
        if inbox.is_symlink() or (args.inbox and not inbox.is_dir()):
            raise ConfigError("Select the local directory containing the phone snapshot.")
        inbox.mkdir(mode=0o700, exist_ok=True)
        previous = enabled.read_text() if enabled.exists() else None
        old = json.loads(previous) if previous else {}
        options = {
            "days": days,
            "codex": args.codex,
            "inbox": str(inbox),
            "record_mac": args.record_mac,
            "antigravity": args.antigravity,
        }
        save(root, {"enabled.json": options})
        try:
            if args.record_mac or old.get("record_mac"):
                from .agent import setup

                setup(root, args.record_mac)
        except (ConfigError, OSError):
            if previous is None:
                enabled.unlink(missing_ok=True)
            else:
                save(root, {"enabled.json": previous})
            raise
        if not old or old.get("days") != days:
            save(root, {"last-analysis": today})
        print(
            f"Daily statistics enabled. Assessing every {days} days. Routing rules will stay unchanged."
        )
        return
    scheduled = op == "tick"
    if scheduled:
        if not enabled.is_file():
            return
        cfg = json.loads(enabled.read_bytes())
        days = cfg["days"]
    if not 1 <= days <= 30:
        raise ConfigError("Choose an analysis window of 1 to 30 days.")
    with database(root) as db:
        if op == "errors":
            print_errors(error_report(db, aggregate(db, days), days))
            return
        if op == "import":
            n = import_file(db, args.file, args.device)
            print(f"Processed {n} records. Repeated snapshots count only once.")
            return
        sync = op == "sync" or scheduled and due(root, "last-sync", 1)
        if sync:
            try:
                n = sync_mac(db)
                print(f"Aggregated {n} host and day pairs on this Mac.")
            except (ConfigError, sqlite3.Error, OSError):
                if not scheduled:
                    raise
                sync = False
                print("Local traffic database unavailable. Continuing with recorded connections.")
        if scheduled:
            if cfg.get("antigravity"):
                added, skipped = sync_antigravity(db)
                print(f"New local CLI error reports {added} | skipped sources {skipped}")
            for device in ("mac", "android"):
                if device == "mac" and cfg.get("record_mac"):
                    continue
                snapshot = Path(cfg["inbox"]) / f"{device}.json"
                if not snapshot.is_symlink() and snapshot.is_file():
                    import_file(db, snapshot, device)
        should_analyze = op == "analyze" or scheduled and due(root, "last-analysis", days)
        if should_analyze:
            traffic = aggregate(db, days)
            diagnostics = error_report(db, traffic, days)
            if scheduled and not traffic and not diagnostics["reports"]:
                print("No usable data yet. Retrying next cycle.")
                return
    if sync:
        save(root, {"last-sync": today})
    if not should_analyze:
        return
    config = read_mapping(output)
    result, private = assess(
        config,
        from_output(config),
        load_settings(),
        traffic,
        days,
        cfg["codex"] if scheduled else args.codex,
    )
    # Application diagnostics never enter the Codex request or the route decision engine.
    result["error_report"] = diagnostics
    if result["decision"] in ("keep", "empty") and (
        diagnostics["reports"] or diagnostics["dial_failures"]
    ):
        result["decision"] = "investigate"
    files = {"result.json": result, "private-index.json": private}
    if scheduled:
        files["last-analysis"] = today
    save(root, files)
    print_result(result)


def run_usage(args, output):
    try:
        if args.operation == "demo":
            demo()
            return
        root = directory()
        if args.operation == "tick" and not (root / "enabled.json").is_file():
            return
        if not root.exists() and args.operation in ("status", "disable"):
            print("Scheduled statistics disabled. No data yet.")
            return
        if root.is_symlink() or root.parent.is_symlink():
            raise ConfigError("The statistics directory cannot be a symbolic link.")
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.operation != "tick":
                return execute(args, root, output)
            # A crash or timeout must not leave an old report looking current.
            if (root / "enabled.json").is_file():
                save(root, {"last-error": dt.date.today().isoformat()})
                execute(args, root, output)
                (root / "last-error").unlink(missing_ok=True)
    except ConfigError:
        raise
    except (
        sqlite3.Error,
        ValueError,
        TypeError,
        OSError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ConfigError(
            f"Could not process statistics ({type(exc).__name__}). Check the source, results and file format."
        ) from None
