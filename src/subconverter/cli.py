"""SubConverter commands. All paths are relative to the project working directory."""

import argparse
import os
import re
from contextlib import contextmanager
from pathlib import Path

import yaml

from .cache import ResponseCache
from .generator import build_clash_config, render
from .groups import group_policy
from .rules import public_rules
from .rules.acl import parse_acl4ssr_ini
from .settings import ConfigError, load_profiles, load_settings, public, read_mapping, sources
from .storage import backup_path, encode, publish, report
from .subscription import (
    collect,
    fetch_text_with_headers,
    fmt_bytes,
    fmt_expire,
    parse_subscription_userinfo,
    traffic_summary,
)
from .validator import check_mihomo, validate


def options(parser):
    parser.add_argument("--offline", action="store_true", help="Use only cached responses")
    parser.add_argument("--local-config", help="Path to private settings")
    parser.add_argument("-u", "--url", action="append", help="Override subscriptions (repeat for multiple sources)")
    parser.add_argument("-i", "--include", action="append", help="Include proxies matching a regular expression")
    parser.add_argument("-e", "--exclude", action="append", help="Exclude proxies matching a regular expression")
    parser.add_argument("-r", "--rules", help="Use an external ACL4SSR INI file")
    parser.add_argument("--no-rules", action="store_true", help="Generate only a basic group and exact direct routes")
    parser.add_argument("--mihomo", help="Path to the required Mihomo validator")


def parser_for(legacy):
    parser = argparse.ArgumentParser(description="Merge subscriptions and manage Mihomo and Concord profiles")
    if legacy:
        options(parser)
        parser.add_argument("--sg-only", "--singapore-only", action="store_true")
        parser.add_argument("--source-config")
        parser.add_argument("-o", "--output", default="clash_config.yaml")
        parser.set_defaults(command="generate")
        return parser
    sub = parser.add_subparsers(dest="command", required=True)
    update = sub.add_parser("update", help="Fetch subscriptions, refresh caches and rebuild all profiles")
    options(update)
    generate = sub.add_parser("generate", help="Build one profile or all profiles if no name is given")
    generate.add_argument("profile", nargs="?")
    generate.add_argument("-o", "--output", help="Output path for a single profile")
    generate.add_argument("--source-config", help="Build a regional profile from a full configuration")
    options(generate)
    check = sub.add_parser("validate", help="Validate all profiles, a named profile or a file")
    check.add_argument("profile", nargs="?")
    check.add_argument("--mihomo")
    status = sub.add_parser("status", help="Check profiles, subscriptions and caches offline")
    status.add_argument("--local-config")
    rollback = sub.add_parser("rollback", help="Restore the previous backup for one or more profiles")
    rollback.add_argument("profile", nargs="?")
    rollback.add_argument("--mihomo")
    return parser


def destination(name):
    path = Path(name)
    if not os.path.dirname(name):
        path = Path("config") / path
    if path.suffix.lower() not in (".yaml", ".yml"):
        raise ConfigError("Use a .yaml or .yml output path.")
    if path.resolve().is_relative_to(Path("configs").resolve()):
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
            nodes, groups, n_rules = validate(read_mapping(path))
            backup = "backup available" if backup_path(path).exists() else "no backup"
            print(f"{name} | {nodes} proxies | {groups} groups | {n_rules} rules | {backup}")
        else:
            print(f"{name} | not generated")


def build(args, fetch):
    settings = load_settings(args.local_config)
    entries = sources(args.url) if args.url else settings.subscriptions
    if not entries:
        raise ConfigError("Set subscriptions in configs/local.yaml or pass -u.")
    if args.no_rules and args.rules:
        raise ConfigError("Choose either --no-rules or -r.")
    if args.rules == "rules.ini" and not Path(args.rules).exists():
        print("Built-in rules moved to configs/. Using YAML policies.")
        args.rules = None
    use_public = not args.no_rules and not args.rules
    if args.no_rules:
        rules, groups = [], []
    elif args.rules:
        rules, groups = parse_acl4ssr_ini(args.rules)
    else:
        rules, groups = public_rules(), group_policy()[0]
    filters = public("nodes")
    cache = ResponseCache(fetch, offline=args.offline)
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
            raise ConfigError("Regional profiles use the full configuration. Rebuild full to change subscriptions or rules.")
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
        config = render(base, profile)
        lines = [f"# SubConverter | {name}"]
        if profile.show_traffic:
            lines.extend(header)
        outputs[target] = encode(config, lines)
    publish(outputs, cache, args.mihomo)
    print("Wrote " + ", ".join(selected))


@contextmanager
def writer_lock():
    # macOS and Linux release this advisory lock automatically on process exit.
    import fcntl

    folder = Path("cache")
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / ".lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError("Another update is running.") from None
        yield


def run(args, fetch, legacy):
    profiles = load_profiles()
    if legacy:
        args.profile = "singapore" if args.sg_only else "full"
    name = getattr(args, "profile", None)
    if args.command == "status":
        return status(profiles, load_settings(args.local_config))
    if name and name not in profiles:
        if args.command == "validate" and Path(name).is_file():
            path = Path(name)
            return report(validate(read_mapping(path)), check_mihomo(path, binary=args.mihomo))
        raise ConfigError("Unknown profile. Available profiles: " + ", ".join(profiles))
    selected = {name: profiles[name]} if name else profiles
    if args.command == "validate":
        for key, profile in selected.items():
            path = destination(profile.output)
            print(key, end=" | ")
            report(validate(read_mapping(path)), check_mihomo(path, binary=args.mihomo))
        return
    with writer_lock():
        if args.command == "rollback":
            outputs = {}
            for profile in selected.values():
                path = destination(profile.output)
                previous = backup_path(path)
                if not previous.is_file():
                    raise ConfigError("Missing backup. No changes made. Choose a profile that has a backup.")
                outputs[path] = previous.read_bytes()
            publish(outputs, binary=args.mihomo)
            print("Restored " + ", ".join(selected))
        else:
            generate(args, profiles, selected, fetch)


def main(argv=None, *, legacy=False, fetch=None):
    parser = parser_for(legacy)
    args = parser.parse_args(argv)
    try:
        run(args, fetch or fetch_text_with_headers, legacy)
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
        parser.error(f"Operation stopped ({type(exc).__name__}). Check settings, caches and file permissions.")
