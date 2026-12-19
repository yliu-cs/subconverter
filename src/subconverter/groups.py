import json
import re

from .models import ProxyGroup
from .protocols import node_to_clash
from .settings import ConfigError, public, strings


def group_policy():
    policy = public("groups")
    defaults = policy["health_check"]
    groups = []
    for entry in policy["groups"]:
        cfg = {**defaults, **entry}
        groups.append(
            ProxyGroup(
                cfg["name"],
                cfg["type"],
                strings(cfg.get("proxies", [])),
                cfg["url"],
                cfg["interval"],
                cfg["tolerance"],
                cfg.get("pattern"),
                cfg["lazy"],
                cfg.get("region", False),
                cfg.get("expand_regions", False),
                members_from=cfg.get("members_from"),
                preferred_group=cfg.get("preferred_group"),
                checks={
                    k: cfg[k]
                    for k in ("timeout", "max-failed-times", "expected-status")
                    if k in cfg
                },
            )
        )
    return groups, policy["ad_group"]


def resolve_nodes(nodes, include, exclude, deduplicate, reserved):
    """Apply filters to routable nodes only. Higher-priority subscriptions come first."""
    include = [re.compile(p, re.I) for p in strings(include)]
    exclude = [re.compile(p, re.I) for p in strings(exclude)]
    proxies, names = [], []
    seen = set(reserved) | {"DIRECT", "REJECT"}
    identities = set()
    duplicates = 0
    for node in nodes:
        if not node.display_only:
            if any(r.search(node.name) for r in exclude):
                continue
            if include and not any(r.search(node.name) for r in include):
                continue
        proxy = node_to_clash(node)
        original = proxy.pop("name").strip().replace(chr(96), "'")
        if not node.display_only:
            identity = json.dumps(proxy, sort_keys=True)
            if identity in identities:
                duplicates += 1
                if deduplicate:
                    continue
            identities.add(identity)
        name, i = original, 0
        while name in seen:
            i += 1
            name = f"{original}_{i}"
        seen.add(name)
        proxies.append({"name": name, **proxy})
        if not node.display_only:
            names.append(name)
    if duplicates:
        action = "merged" if deduplicate else "kept"
        print(f"Duplicate connections: {duplicates} ({action}).")
    return proxies, names


def build_groups(groups, names):
    if not groups:
        return [{"name": "Proxy", "type": "select", "proxies": ["DIRECT", *names]}]
    # Resolve region members before inserting DIRECT placeholders for empty groups.
    members = {}
    for group in groups:
        selected = []
        if group.filter_regex:
            pattern = re.compile(group.filter_regex, re.I)
            selected.extend(name for name in names if pattern.search(name))
        for ref in group.proxies:
            selected.extend(names if ref == ".*" else [ref])
        members[group.name] = selected

    regions = {group.name for group in groups if group.region}
    for group in groups:
        if group.members_from:
            if group.members_from not in regions or group.region:
                raise ConfigError("members_from must reference a separate region.")
            members[group.name] = list(members[group.members_from])
    result = []
    for group in groups:
        selected = members[group.name]
        if group.expand_regions:
            if group.gtype != "select" or not selected or not set(selected) <= regions:
                raise ConfigError("expand_regions requires a select group of regions.")
            available = [ref for ref in selected if members[ref]]
            # An empty region normally offers DIRECT. Never inherit that fallback here.
            selected = available + [node for ref in available for node in members[ref]]
            if group.preferred_group:
                if group.preferred_group not in members:
                    raise ConfigError("preferred_group must reference a defined group.")
                if members[group.preferred_group]:
                    selected.insert(0, group.preferred_group)
        if not selected and (group.members_from or group.expand_regions):
            selected = ["REJECT"]
        data = {
            "name": group.name,
            "type": group.gtype,
            "proxies": list(dict.fromkeys(selected)) or ["DIRECT"],
        }
        if group.gtype in ("url-test", "fallback", "load-balance"):
            data.update(url=group.url, interval=group.interval, lazy=group.lazy)
            data.update(group.checks)
            if group.gtype == "url-test":
                data["tolerance"] = group.tolerance
        elif group.gtype != "select":
            raise ConfigError("Unsupported proxy group type.")
        result.append(data)
    return result
