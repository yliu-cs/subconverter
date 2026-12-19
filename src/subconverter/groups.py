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
    result = []
    for group in groups:
        selected = []
        if group.filter_regex:
            pattern = re.compile(group.filter_regex, re.I)
            selected.extend(name for name in names if pattern.search(name))
        for ref in group.proxies:
            selected.extend(names if ref == ".*" else [ref])
        data = {
            "name": group.name,
            "type": group.gtype,
            "proxies": list(dict.fromkeys(selected)) or ["DIRECT"],
        }
        if group.gtype in ("url-test", "fallback", "load-balance"):
            data.update(url=group.url, interval=group.interval, lazy=group.lazy)
            if group.gtype == "url-test":
                data["tolerance"] = group.tolerance
        elif group.gtype != "select":
            raise ConfigError("Unsupported proxy group type.")
        result.append(data)
    return result
