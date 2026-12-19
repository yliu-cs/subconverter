"""Ordered routing policies and the supported ACL4SSR list format."""

import re

from ..settings import ConfigError, public, strings
from .providers import inspect_sources
from .providers import public_rules as public_rules

MODIFIERS = {"no-resolve", "force-remote-dns"}


def split_rule(rule):
    """Return match expression, policy, and optional modifier including its comma."""
    if not isinstance(rule, str):
        raise ConfigError("Routing rules must be strings.")
    body, _, last = rule.strip().rpartition(",")
    suffix = ""
    if last in MODIFIERS:
        suffix = "," + last
        body, _, last = body.rpartition(",")
    if not body or not last or (body != "MATCH" and "," not in body):
        raise ConfigError("A routing rule is missing a condition or policy.")
    return body, last.strip(), suffix


def expand(text, target):
    rules = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        kind, comma, payload = line.partition(",")
        if kind in {"SUB-RULE", "URL-REGEX", "USER-AGENT"}:
            continue
        if not comma or not payload or not re.fullmatch("[A-Z][A-Z0-9-]*", kind):
            raise ConfigError("Invalid remote rule format.")
        body, _, tail = line.rpartition(",")
        if tail in MODIFIERS:
            rules.append(f"{body},{target},{tail}")
        else:
            rules.append(f"{line},{target}")
    if not rules:
        raise ConfigError("Remote rule list is empty.")
    return rules


def ordered_unique(rules):
    # A later policy may become active when its predecessor (e.g. ads) is removed.
    result = list(dict.fromkeys(rules))
    first, conflicts = {}, 0
    for rule in result:
        body, target, suffix = split_rule(rule)
        if first.setdefault((body, suffix), target) != target:
            conflicts += 1
    if conflicts or len(result) < len(rules):
        print(
            f"Duplicate rules removed: {len(rules) - len(result)}. "
            f"Policy conflicts: {conflicts}. Original priority retained."
        )
    return result


def build_rules(settings, rulesets, groups, cache, *, use_public=False):
    rules = [f"DOMAIN,{d},DIRECT" for d in settings.direct_domains]
    if groups:
        rules.extend(settings.rules)
    if use_public:
        rules.extend(strings(public("rules").get("private", [])))
        rules.extend(strings(public("custom")["rules"]))
        entries = inspect_sources(rulesets, cache)
        for source in rulesets:
            if source.inline:
                rules.extend(expand("\n".join(entries[source.id]), source.target))
            else:
                rules.append(source.reference())
        rules.extend(strings(public("rules")["final"]))
        return ordered_unique(rules)
    for i, source in enumerate(rulesets, 1):
        if source.url:
            raw, _ = cache.read(source.url, "rules", i)
            try:
                rules.extend(expand(raw, source.name))
            except ConfigError as exc:
                raise ConfigError(f"Invalid rule source {i}. {exc}") from None
        else:
            value = source.raw_rule[2:]
            if value == "FINAL":
                rules.append(f"MATCH,{source.name}")
            else:
                rules.extend(expand(value, source.name))
                if value.startswith("GEOIP,") and not value.endswith(",no-resolve"):
                    rules[-1] += ",no-resolve"
    if not rulesets:
        rules.append("MATCH," + (groups[0].name if groups else "Proxy"))
    return ordered_unique(rules)
