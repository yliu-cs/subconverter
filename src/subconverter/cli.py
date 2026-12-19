"""SubConverter commands. All paths are relative to the project working directory."""

import argparse
import os
import re
from contextlib import contextmanager
from pathlib import Path

import yaml

from .cache import ResponseCache
from .engines import ENGINES, adapt, resolve_engine
from .generator import build_clash_config, is_display, render
from .groups import group_policy
from .protocols import clash_dict_to_node
from .rules import build_rules, public_rules
from .rules.acl import parse_acl4ssr_ini
from .rules.audit import compare, from_output, match, regression, statistics
from .settings import ConfigError, load_profiles, load_settings, public, read_mapping, sources
from .storage import encode, publish, report
from .subscription import (
    collect,
    fetch_text_with_headers,
    fmt_bytes,
    fmt_expire,
    parse_subscription_userinfo,
    traffic_summary,
)
from .usage.commands import register, run_usage
from .validator import check_engine, validate


def engine_options(parser):
    parser.add_argument(
        "--engine", choices=ENGINES, help="Choose the engine (defaults to the profile setting)"
    )
    parser.add_argument("--concord", help="Path to Concord or a compatible FlClashCore")
    parser.add_argument("--mihomo", help="Path to Mihomo for validation and MRS conversion")


def options(parser):
    parser.add_argument("--offline", action="store_true", help="Use only cached responses")
    parser.add_argument("--local-config", help="Path to private settings")
    parser.add_argument(
        "-u", "--url", action="append", help="Override subscriptions (repeat for multiple sources)"
    )
    parser.add_argument(
        "-i", "--include", action="append", help="Include proxies matching a regular expression"
    )
    parser.add_argument(
        "-e", "--exclude", action="append", help="Exclude proxies matching a regular expression"
    )
    parser.add_argument("-r", "--rules", help="Use an external ACL4SSR INI file")
    parser.add_argument(
        "--no-rules",
        action="store_true",
        help="Generate only a basic group and exact direct routes",
    )
    engine_options(parser)


def parser_for(legacy):
    parser = argparse.ArgumentParser(
        description="Merge subscriptions and manage Mihomo and Concord profiles"
    )
    if legacy:
        options(parser)
        parser.add_argument("-o", "--output")
        parser.set_defaults(command="generate", profile="full")
        return parser
    sub = parser.add_subparsers(dest="command", required=True)
    register(sub)
    update = sub.add_parser(
        "update", help="Fetch subscriptions, refresh caches and rebuild all profiles"
    )
    options(update)
    update.add_argument(
        "--nodes-only",
        action="store_true",
        help="Fetch proxies in parallel during the access window using cached public rules",
    )
    generate = sub.add_parser(
        "generate", help="Build one profile or all profiles if no name is given"
    )
    generate.add_argument("profile", nargs="?")
    generate.add_argument("-o", "--output", help="Output path for a single profile")
    generate.add_argument(
        "--source-config", help="Build a regional profile from a full configuration"
    )
    options(generate)
    check = sub.add_parser("validate", help="Validate all profiles, a named profile or a file")
    check.add_argument("profile", nargs="?")
    engine_options(check)
    status = sub.add_parser("status", help="Check profiles, subscriptions and caches offline")
    status.add_argument("--local-config")
    rule_parser = sub.add_parser(
        "rules", help="Inspect, compare or update rules without fetching private subscriptions"
    )
    rule_parser.add_argument("action", choices=["check", "diff", "update"])
    rule_parser.add_argument("--offline", action="store_true")
    engine_options(rule_parser)
    rule_parser.add_argument(
        "--history",
        action="store_true",
        help="Look up the latest upstream commit date for each public GitHub file",
    )
    rule_parser.add_argument("-o", "--output", help="Preview path for rules update only")
    route = sub.add_parser("route", help="Check a domain or IP against the local rule snapshot")
    route.add_argument("address")
    route.add_argument("--mihomo")
    flclash = sub.add_parser("flclash", help="Manage the local FlClash subscription on macOS")
    flclash.add_argument("action", choices=["connect", "status", "disconnect"])
    flclash.add_argument(
        "--refresh-hours",
        type=int,
        default=12,
        help="Hours between public rule refreshes (0 serves the existing file only)",
    )
    flclash.add_argument("--reimport", action="store_true", help="Reopen the FlClash import prompt")
    share = sub.add_parser(
        "share", help="Share a temporary LAN subscription using a terminal QR code"
    )
    share.add_argument(
        "--host", help="Private IPv4 address of the local Wi-Fi or Ethernet interface"
    )
    share.add_argument("--port", type=int, default=17891, help="Sharing port (default 17891)")
    share.add_argument(
        "--ttl", type=int, default=600, help="Lifetime in seconds (default 600, maximum 3600)"
    )
    mode = share.add_mutually_exclusive_group()
    mode.add_argument(
        "--qr",
        action="store_true",
        help="Display the current QR code without extending its lifetime",
    )
    mode.add_argument(
        "--reuse", action="store_true", help="Reuse a phone key across active sharing sessions"
    )
    serve = sub.add_parser("serve", help="Serve a private subscription on the loopback interface")
    serve.add_argument("--port", type=int, default=17890)
    serve.add_argument(
        "--refresh-hours",
        type=int,
        default=0,
        help="Refresh public rules periodically (off by default)",
    )
    return parser


def destination(name):
    path = Path(name)
    if not os.path.dirname(name):
        path = Path("output") / path
    if path.suffix.lower() not in (".yaml", ".yml"):
        raise ConfigError("Use a .yaml or .yml output path.")
    if path.resolve().is_relative_to(Path("config").resolve()):
        raise ConfigError("Keep output files outside the configuration directory.")
    return path


def status(profiles, settings):
    cache = ResponseCache(None, offline=True)
    print(f"Subscriptions: {len(settings.subscriptions)}")
    for i, entry in enumerate(settings.subscriptions, 1):
        try:
            _, headers = cache.read(entry.url, "subscription", i)
        except ConfigError:
            print(f"Subscription {i} | no valid cache")
            continue
        info = parse_subscription_userinfo(headers)
        detail = "no usage reported"
        if info:
            used = fmt_bytes(info["upload"] + info["download"])
            detail = f"{used} / {fmt_bytes(info['total'])} | expires {fmt_expire(info['expire'])}"
        print(f"Subscription {i} | {detail}")
    rules = public_rules()
    count = sum(cache.path(rule.url, "rules").exists() for rule in rules)
    print(f"Cached rule sources: {count}/{len(rules)}")
    for name, profile in profiles.items():
        path = destination(profile.output)
        if path.exists():
            config = read_mapping(path)
            nodes, groups, n_rules = validate(config)
            print(
                f"{name} | {nodes} proxies | {groups} groups | {n_rules} rules | {len(config.get('rule-providers', {}))} remote rule sets"
            )
        else:
            print(f"{name} | not generated")


def build(args, fetch):
    settings = load_settings(args.local_config)
    entries = sources(args.url) if args.url else settings.subscriptions
    if not entries and args.command != "rules":
        raise ConfigError("Set subscriptions in config/local.yaml or pass -u.")
    nodes_only = getattr(args, "nodes_only", False)
    if nodes_only and (args.offline or args.rules or args.no_rules):
        raise ConfigError("--nodes-only requires online subscriptions and cached built-in rules.")
    if args.no_rules and args.rules:
        raise ConfigError("Choose either --no-rules or -r.")
    if args.rules == "rules.ini" and not Path(args.rules).exists():
        print("Built-in rules moved to config/. Using YAML policies.")
        args.rules = None
    use_public = not args.no_rules and not args.rules
    if args.no_rules:
        rules, groups = [], []
    elif args.rules:
        rules, groups = parse_acl4ssr_ini(args.rules)
    else:
        rules, groups = public_rules(args.mihomo), group_policy()[0]
    filters = public("nodes")
    cache = ResponseCache(fetch, offline=args.offline, binary=args.mihomo, offline_rules=nodes_only)
    if nodes_only and any(not cache.path(rule.url, "rules").is_file() for rule in rules):
        raise ConfigError(
            "Incomplete public rule cache. Run rules update or a full update during the access window."
        )
    if args.command == "rules":
        path = destination(load_profiles()["full"].output)
        if not path.is_file():
            raise ConfigError("No previous output found. Run update first.")
        previous = read_mapping(path)
        validate(previous)
        nodes = []
        for item in previous["proxies"]:
            node = clash_dict_to_node(item)
            if not node:
                raise ConfigError("An existing proxy is invalid. Update cancelled.")
            node.display_only = is_display(item)
            nodes.append(node)
        display = []
        header = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("# Subscription") and "://" not in line
        ]
    else:
        nodes, infos = collect(entries, cache)
        display, header = traffic_summary(infos)
    base = build_clash_config(
        display + nodes,
        rules,
        groups,
        args.exclude or filters["exclude"],
        args.include or filters["include"],
        settings,
        cache=cache,
        use_public=use_public,
        deduplicate=filters["deduplicate"],
    )
    if use_public:
        regression(base["rules"], cache.entries, settings)
    return base, header, cache


def generate(args, profiles, selected, fetch):
    output = getattr(args, "output", None)
    source = getattr(args, "source_config", None)
    region_only = all(profile.region for profile in selected.values())
    if output and len(selected) != 1:
        raise ConfigError("Select a single profile with -o.")
    if source and not region_only:
        raise ConfigError("--source-config requires a regional profile.")
    if region_only:
        if any(
            (args.url, args.rules, args.no_rules, args.include, args.exclude, args.local_config)
        ):
            raise ConfigError(
                "Regional profiles use the full configuration. Rebuild full to change subscriptions or rules."
            )
        source = Path(source) if source else destination(profiles["full"].output)
        if not source.is_file():
            raise ConfigError("No full configuration found. Run update first.")
        base, header, cache = read_mapping(source), [], None
        validate(base)
    else:
        if args.no_rules and len(selected) != 1:
            raise ConfigError("Use --no-rules with generate full.")
        base, header, cache = build(args, fetch)

    outputs = {}
    for name, profile in selected.items():
        target = destination(output or profile.output)
        if args.local_config and target.resolve() == Path(args.local_config).resolve():
            raise ConfigError("Cannot overwrite private settings.")
        if region_only and target.resolve() == source.resolve():
            raise ConfigError("A regional profile cannot overwrite its source.")
        engine = resolve_engine(args.engine or profile.engine)
        config = adapt(render(base, profile), engine, smart=profile.smart)
        lines = [f"# SubConverter | {name}", f"# engine: {engine}"]
        if profile.show_traffic:
            lines.extend(header)
        outputs[target] = encode(config, lines)
    preview = bool(
        output
        and destination(output).resolve()
        != destination(next(iter(selected.values())).output).resolve()
    )
    publish(outputs, cache, args.mihomo, save_cache=not preview, concord=args.concord)
    print("Wrote " + ", ".join(selected))
    if not preview and "full" in selected:
        from .macos_runtime import sync_published

        try:
            sync_published(outputs, destination(profiles["full"].output), args.local_config)
        except (ConfigError, ValueError, OSError) as exc:
            raise ConfigError(
                "Profiles generated but service sync failed. Run flclash connect again."
            ) from exc


@contextmanager
def writer_lock():
    # macOS and Linux release this advisory lock automatically on process exit.
    import fcntl

    folder = Path(".cache")
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / ".lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError("Another update is running.") from None
        yield


def validate_file(path, args):
    doc = read_mapping(path)
    summary = validate(doc)
    engine = check_engine(
        path, doc, engine=args.engine or "auto", mihomo=args.mihomo, concord=args.concord
    )
    report(summary, engine)


def run(args, fetch):
    profiles = load_profiles()
    name = getattr(args, "profile", None)
    if args.command == "share":
        from .share import share

        return share(
            destination(profiles["full"].output),
            args.host,
            args.port,
            args.ttl,
            qr_only=args.qr,
            reuse=args.reuse,
        )
    if args.command == "usage":
        return run_usage(args, destination(profiles["full"].output))
    if args.command == "flclash":
        from .flclash import manage

        return manage(
            args.action, destination(profiles["full"].output), args.refresh_hours, args.reimport
        )
    if args.command == "serve":
        from .server import serve

        return serve(destination(profiles["full"].output), args.port, args.refresh_hours)
    if args.command == "route":
        doc = read_mapping(destination(profiles["full"].output))
        entries = from_output(doc, args.mihomo)
        target, i, source, kind = match(args.address, doc["rules"], entries)
        allowed = {g.name for g in group_policy()[0]} | {"DIRECT", "REJECT"}
        public_target = target if target in allowed else "Private policy"
        print(f"Static match: {public_target} | rule {i} | {source} | {kind}")
        print(
            "This checks explicit domains, IPs and cached rules. The client resolves GeoSite, GeoIP, processes and dynamic DNS."
        )
        return
    if args.command == "rules":
        if args.history and (args.offline or args.action == "update"):
            raise ConfigError("--history requires an online check or comparison.")
        if args.action != "update":
            if args.output:
                raise ConfigError("Only rules update accepts -o.")
            cache = ResponseCache(fetch, offline=args.offline, binary=args.mihomo)
            sources_list = public_rules(args.mihomo)
            settings = load_settings()
            rules = build_rules(settings, sources_list, group_policy()[0], cache, use_public=True)
            statistics(sources_list, cache, rules, history=args.history)
            if args.action == "diff":
                compare(read_mapping(destination(profiles["full"].output)), rules, cache)
            regression(rules, cache.entries, settings)
            return
        args.profile = "full"
        args.rules = args.exclude = args.include = args.local_config = args.url = None
        args.no_rules = False
        name = args.profile
    if args.command == "status":
        return status(profiles, load_settings(args.local_config))
    if name and name not in profiles:
        if args.command == "validate" and Path(name).is_file():
            path = Path(name)
            return validate_file(path, args)
        raise ConfigError("Unknown profile. Available profiles: " + ", ".join(profiles))
    selected = {name: profiles[name]} if name else profiles
    if args.command == "validate":
        for key, profile in selected.items():
            path = destination(profile.output)
            print(key, end=" | ")
            validate_file(path, args)
        return
    with writer_lock():
        generate(args, profiles, selected, fetch)


def main(argv=None, *, legacy=False, fetch=None):
    parser = parser_for(legacy)
    args = parser.parse_args(argv)
    try:
        run(args, fetch or fetch_text_with_headers)
    except ConfigError as exc:
        parser.error(str(exc))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        yaml.YAMLError,
        re.error,
    ) as exc:
        parser.error(
            f"Operation stopped ({type(exc).__name__}). Check settings, caches and file permissions."
        )
