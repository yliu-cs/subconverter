"""Inspect ordered rules and public provider snapshots without contacting subscriptions."""

import fnmatch
import ipaddress
import json
import shutil
import subprocess
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

from ..cache import ResponseCache
from ..settings import ConfigError, public
from . import expand, split_rule
from .providers import expressions


def from_output(config, binary=None):
    cache = ResponseCache(None, offline=True, binary=binary)
    entries = {}
    for key, source in config.get("rule-providers", {}).items():
        data, _ = cache.read(source["url"], "rules", key)
        entries[key] = expressions(data, source["behavior"], source["format"], binary)
    return entries


def rows(rules, entries):
    for index, rule in enumerate(rules, 1):
        expr, target, suffix = split_rule(rule)
        if expr.startswith("RULE-SET,"):
            key = expr.split(",", 1)[1]
            if key not in entries:
                raise ConfigError(f"Missing rule set data for rule {index}.")
            for item in entries[key]:
                yield index, key, split_rule(expand(item, target)[0])
        else:
            yield index, "inline", (expr, target, suffix)


def conditions(rules, entries):
    return set((expr, target, flags) for _, _, (expr, target, flags) in rows(rules, entries))


def last_change(src):
    """File history is distinct from today's fetch date. Only query public GitHub files."""
    url = urlsplit(src.url)
    if url.hostname != "raw.githubusercontent.com" or url.query:
        return "unknown"
    try:
        owner, repo, branch, path = url.path.strip("/").split("/", 3)
        query = urlencode({"path": path, "sha": branch, "per_page": 1})
        endpoint = f"repos/{owner}/{repo}/commits?{query}"
        if shutil.which("gh"):
            proc = subprocess.run(
                ["gh", "api", "--hostname", "github.com", endpoint],
                capture_output=True,
                timeout=12,
                check=False,
            )
            if proc.returncode == 0:
                return json.loads(proc.stdout)[0]["commit"]["committer"]["date"][:10]
        req = urllib.request.Request(
            f"https://api.github.com/{endpoint}", headers={"User-Agent": "SubConverter"}
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)[0]["commit"]["committer"]["date"][:10]
    except (KeyError, IndexError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return "unknown"


def statistics(sources, cache, rules, *, history=False):
    dates = {}
    if history:
        with ThreadPoolExecutor(max_workers=4) as pool:
            dates = {s.id: d for s, d in zip(sources, pool.map(last_change, sources))}
    seen = defaultdict(set)
    total = 0
    for src in sources:
        data = cache.entries[src.id]
        stamp = cache.timestamps[cache.path(src.url, "rules")]
        when = (
            datetime.fromtimestamp(stamp, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
            if stamp
            else "unknown"
        )
        note = f" | upstream commit {dates[src.id]}" if history else ""
        print(
            f"{src.id:<16} {len(data):>6} rules | {'inline' if src.inline else src.format} | fetched {when}{note}"
        )
    for _, _, (expr, target, flags) in rows(rules, cache.entries):
        seen[expr, flags].add(target)
        total += 1
    unique = sum(map(len, seen.values()))
    print(
        f"{len(sources)} sources | {total} expanded rules | {total - unique} duplicates | "
        f"{sum(len(v) > 1 for v in seen.values())} conditions with competing policies"
    )


def compare(old, new_rules, cache):
    previous = from_output(old, cache.binary)
    before = conditions(old["rules"], previous)
    after = conditions(new_rules, cache.entries)
    print(
        f"Unique rules: {len(before)} -> {len(after)} | added {len(after - before)} | removed {len(before - after)}"
    )

    def first(rules, entries):
        indexed = {}
        for _, _, (expr, target, flags) in rows(rules, entries):
            indexed.setdefault((expr, flags), target)
        return indexed

    a, b = first(old["rules"], previous), first(new_rules, cache.entries)
    print(f"Conditions with a new first match: {sum(a[k] != b[k] for k in a.keys() & b.keys())}")


def match(value, rules, entries):
    """Static preview. Do not resolve DNS or guess GeoSite/GeoIP and process metadata."""
    value = value.strip().lower().rstrip(".")
    if not value or "/" in value or any(c.isspace() for c in value):
        raise ConfigError("Enter a domain or IP address.")
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        address = None
        value = value.encode("idna").decode("ascii")
    for index, source, (expr, target, _) in rows(rules, entries):
        kind, _, arg = expr.partition(",")
        arg = arg.lower()
        if kind == "MATCH":
            return target, index, source, kind
        if address is not None:
            if kind in ("IP-CIDR", "IP-CIDR6") and address in ipaddress.ip_network(
                arg, strict=False
            ):
                return target, index, source, kind
            if (
                kind == "GEOIP"
                and arg == "private"
                and (
                    address.is_loopback
                    or address.is_link_local
                    or any(
                        address in ipaddress.ip_network(n)
                        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
                    )
                )
            ):
                return target, index, source, kind
        elif (
            (kind == "DOMAIN" and value == arg)
            or (kind == "DOMAIN-SUFFIX" and (value == arg or value.endswith("." + arg)))
            or (kind == "DOMAIN-KEYWORD" and arg in value)
            or (kind == "DOMAIN-WILDCARD" and fnmatch.fnmatchcase(value, arg))
        ):
            return target, index, source, kind
    raise ConfigError("No matching policy.")


def regression(rules, entries, settings):
    checks = public("checks")["domains"]
    overrides = [f"DOMAIN,{name},DIRECT" for name in settings.direct_domains] + settings.rules
    skipped = 0
    for i, (domain, expected) in enumerate(checks.items(), 1):
        if match(domain, overrides + ["MATCH,default"], {})[3] != "MATCH":
            skipped += 1
            continue
        if match(domain, rules, entries)[0] != expected:
            raise ConfigError(f"Domain check {i} failed. Review config/checks.yaml and rule order.")
    for name in settings.direct_domains:
        if match(name, rules, entries)[0] != "DIRECT":
            raise ConfigError("An exact direct route failed its regression check.")
    print(
        f"Domain checks passed: {len(checks) - skipped} | private overrides skipped: {skipped} | exact direct routes passed: {len(settings.direct_domains)}"
    )
