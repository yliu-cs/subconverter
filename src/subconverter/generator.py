"""Build a common configuration, then derive independent policy profiles."""

from .groups import build_groups, group_policy, resolve_nodes
from .models import Profile
from .rules import build_rules, split_rule
from .settings import ConfigError, LocalSettings, public


def build_clash_config(
    nodes,
    rulesets,
    groups,
    exclude_patterns=None,
    include_patterns=None,
    settings=None,
    *,
    cache=None,
    use_public=False,
    deduplicate=False,
):
    settings = settings or LocalSettings()
    proxies, names = resolve_nodes(
        nodes, include_patterns or [], exclude_patterns or [], deduplicate, [g.name for g in groups]
    )
    result = public("clash")
    dns = public("dns")
    result["dns"] = dns
    for component, key in ((dns, "fake-ip-filter"), (result["sniffer"], "skip-domain")):
        component[key] = list(
            dict.fromkeys(settings.direct_domains + component[key] + settings.system_dns)
        )
    dns["nameserver-policy"] = {
        **{host: ["system"] for host in settings.direct_domains + settings.system_dns},
        **dns["nameserver-policy"],
    }
    result["proxies"] = proxies
    result["proxy-groups"] = build_groups(groups, names)
    result["rules"] = build_rules(settings, rulesets, groups, cache, use_public=use_public)
    if use_public:
        result["rule-providers"] = {s.id: s.definition() for s in rulesets if not s.inline}
    return result


def is_display(proxy):
    return (
        proxy.get("server") == "127.0.0.1"
        and proxy.get("port") == 1
        and proxy.get("sni") == "info.local"
    )


def render(base, profile: Profile):
    """Derive a profile from the same full rules, whether fresh or loaded from disk."""
    configured, ad_group = group_policy()
    regions = {group.name for group in configured if group.region}
    groups = base["proxy-groups"]
    selected = {p["name"] for p in base["proxies"] if not is_display(p)}
    removed = set()
    if profile.region:
        if profile.region not in regions:
            raise ConfigError("The profile references an unknown region.")
        refs = next((g["proxies"] for g in groups if g["name"] == profile.region), [])
        selected.intersection_update(refs)
        if not selected:
            raise ConfigError("No proxies available in this region. Previous file retained.")
        removed.update(regions - {profile.region})
        removed.update(g.name for g in configured if g.members_from in removed)
    if not profile.ads:
        removed.add(ad_group)

    result = dict(base)
    result["proxies"] = [
        p
        for p in base["proxies"]
        if p["name"] in selected or (profile.show_traffic and is_display(p))
    ]
    excluded = removed | {p["name"] for p in base["proxies"] if p["name"] not in selected}
    kept = []
    for group in groups:
        if group["name"] not in removed:
            refs = [ref for ref in group["proxies"] if ref not in excluded]
            fallback = (
                "REJECT"
                if group["name"]
                in {g.name for g in configured if g.members_from or g.expand_regions}
                else "DIRECT"
            )
            kept.append({**group, "proxies": refs or [fallback]})
    result["proxy-groups"] = kept
    rules = []
    for rule in base["rules"]:
        match, target, flags = split_rule(rule)
        if target == ad_group and not profile.ads:
            continue
        if target in removed:
            target = profile.region
        rules.append(f"{match},{target}{flags}")
    result["rules"] = rules
    if "rule-providers" in base:
        used = {r.split(",")[1] for r in rules if r.startswith("RULE-SET,")}
        result["rule-providers"] = {k: v for k, v in base["rule-providers"].items() if k in used}
    return result
