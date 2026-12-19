"""Read legacy -r files without maintaining a second copy of the policy."""

import re
from pathlib import Path

from ..models import ProxyGroup, RuleSet
from ..settings import ConfigError, public


def parse_acl4ssr_ini(path):
    rules, groups = [], []
    defaults = public("groups")["health_check"]
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        key, _, value = raw.strip().partition("=")
        if key == "ruleset":
            target, _, item = value.partition(",")
            if not item:
                raise ConfigError("Incomplete INI rule.")
            if item.startswith("[]"):
                rules.append(RuleSet(target, raw_rule=item))
            elif item.startswith(("http://", "https://")):
                rules.append(RuleSet(target, url=item))
            else:
                raise ConfigError("INI rule sources require HTTP or HTTPS URLs.")
        elif key == "custom_proxy_group":
            name, kind, *items = value.split(chr(96))
            group = ProxyGroup(
                name,
                kind,
                url=defaults["url"],
                interval=defaults["interval"],
                lazy=defaults["lazy"],
                tolerance=defaults["tolerance"],
            )
            for item in items:
                if item.startswith(("http://", "https://")):
                    group.url = item
                elif re.fullmatch(r"[0-9]+(?:,[0-9]*,[0-9]*)?", item):
                    values = item.split(",")
                    group.interval = int(values[0])
                    if len(values) == 3 and values[2]:
                        group.tolerance = int(values[2])
                elif item.startswith("(") and item.endswith(")"):
                    group.filter_regex = item[1:-1]
                elif item:
                    group.proxies.append(item.removeprefix("[]"))
            groups.append(group)
    if not groups or not rules:
        raise ConfigError("Include both groups and rules in the INI file.")
    return rules, groups
