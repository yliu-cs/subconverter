"""Reduce a multi-device observation window to anonymous routing evidence."""

import fnmatch
import ipaddress
from collections import Counter, defaultdict

from ..collector import host_only
from ..settings import public


class DomainIndex:
    """Index the static, ordered domain subset once per report, not once per address."""

    def __init__(self, rules, entries):
        from ..rules.audit import rows

        self.exact = {}
        self.suffix = {}
        self.patterns = []
        self.default = None
        for i, source, (body, target, _) in rows(rules, entries):
            kind, _, arg = body.partition(",")
            record = (i, target, source)
            if kind == "DOMAIN":
                self.exact.setdefault(arg.lower(), record)
            elif kind == "DOMAIN-SUFFIX":
                self.suffix.setdefault(arg.lower(), record)
            elif kind in ("DOMAIN-KEYWORD", "DOMAIN-WILDCARD"):
                self.patterns.append((kind, arg.lower(), record))
            elif kind == "MATCH":
                self.default = record

    def lookup(self, host):
        found = self.exact.get(host)
        labels = host.split(".")
        for i in range(len(labels)):
            item = self.suffix.get(".".join(labels[i:]))
            if item and (not found or item[0] < found[0]):
                found = item
        for kind, pattern, item in self.patterns:
            if found and item[0] >= found[0]:
                break
            if pattern in host if kind == "DOMAIN-KEYWORD" else fnmatch.fnmatchcase(host, pattern):
                return item
        return found or self.default


def signal(counts, failure_days):
    """Compare paths on one device only. Never infer a bad route from bytes alone."""
    for bad, good in (("direct", "proxy"), ("proxy", "direct")):
        failures = counts.get(bad + "_error", 0)
        successes = counts.get(good, 0)
        if (
            failures >= 3
            and failure_days[bad] >= 2
            and failures >= counts.get(bad, 0)
            and successes >= 5
            and counts.get(good + "_error", 0) * 4 <= successes
        ):
            return "try_" + good
    if counts.get("direct_error", 0) + counts.get("proxy_error", 0) >= 3:
        return "connection_failures"
    if counts.get("fallback", 0) >= 10:
        return "frequent_fallback"
    return "observe"


def analyze(config, entries, settings, traffic):
    index = DomainIndex(config["rules"], entries)
    fixed = DomainIndex([*settings.rules, *public("custom")["rules"]], {})
    protected = {
        v.lstrip("+*.").lower().rstrip(".")
        for v in (*settings.direct_domains, *public("checks")["domains"], *settings.system_dns)
    }
    excluded = {host_only(item.url) for item in settings.subscriptions}
    for node in config.get("proxies", []):
        excluded.update(host_only(node.get(key)) for key in ("server", "sni", "servername"))
    excluded.update(host_only(g.get("url")) for g in config.get("proxy-groups", []))
    summary = Counter()
    # Local-only diagnostics include protected hosts, but never their names.
    public_ids = {source["id"] for source in public("rules")["sources"]}
    failures_by_source = defaultdict(Counter)
    by_device = {}
    candidates = []
    for device in ("mac", "android"):
        items = [
            data[device] for host, data in traffic.items() if host not in excluded and data[device]
        ]
        totals = sum((Counter(item) for item in items), Counter())
        by_device[device] = {"addresses": len(items), **totals}
    for host, data in traffic.items():
        if host in excluded:
            continue
        summary["addresses"] += 1
        try:
            ipaddress.ip_address(host)
            summary["public_ips"] += 1
            first = None
            source = "ip"
        except ValueError:
            first = index.lookup(host)
            source = first[2] if first and first[2] in public_ids else "inline"
            if first == index.default:
                source = "fallback"
        failures = sum(
            data[device].get("direct_error", 0) + data[device].get("proxy_error", 0)
            for device in by_device
        )
        if failures:
            failures_by_source[source].update(addresses=1, failures=failures)
        if first is None:
            continue
        if (
            host in protected
            or fixed.lookup(host)
            or any(host.endswith("." + x) for x in protected if x)
            or first[2] in {"lan", "whitelist", "ads", "app-ads"}
            or first[1] in {"REJECT", "Ad Block"}
            or any(data[dev].get("reject") for dev in by_device)
        ):
            summary["protected"] += 1
            continue
        fallback = first == index.default
        if fallback:
            summary["static_fallback"] += 1
        route = (
            "fallback"
            if fallback
            else "direct"
            if first[1] in {"DIRECT", "Direct Access"}
            else "proxy"
        )
        links = set()
        features = {}
        for device in by_device:
            values = data[device]
            if not values:
                continue
            failures = data["failure_days"][device]
            outcome = signal(values, failures)
            if outcome.startswith("try_"):
                links.add(outcome)
            features[device] = {
                "evidence_days": len(data["observed"][device]),
                "direct_failure_days": failures["direct"],
                "proxy_failure_days": failures["proxy"],
                "signal": outcome,
                **values,
            }
        if len(links) == 1 and "try_" + route not in links:
            kind = next(iter(links))
        elif len(links) > 1:
            kind = "device_conflict"
        elif links and any(
            v["signal"] in links
            and v.get("direct_error", 0) + v.get("proxy_error", 0)
            >= v.get("direct", 0) + v.get("proxy", 0)
            for v in features.values()
        ):
            # The preferred path already matches policy. Heavy failures can
            # indicate stale observations, selector overrides or misclassification.
            kind = "connection_failures"
        elif any(v["signal"] == "connection_failures" for v in features.values()):
            kind = "connection_failures"
        elif any(v["signal"] == "frequent_fallback" for v in features.values()) or (
            fallback
            and len(data["days"]) >= 3
            and sum(v.get("direct_bytes", 0) + v.get("proxy_bytes", 0) for v in features.values())
            >= 1048576
        ):
            kind = "frequent_fallback"
        else:
            continue
        summary[kind] += 1
        candidates.append(
            (host, {"route": route, "days": len(data["days"]), "signal": kind, "devices": features})
        )
    candidates.sort(
        key=lambda pair: (
            not pair[1]["signal"].startswith("try_"),
            -pair[1]["days"],
            -sum(
                x.get("direct_error", 0) + x.get("proxy_error", 0)
                for x in pair[1]["devices"].values()
            ),
            pair[0],
        )
    )
    private = {}
    items = []
    for n, (host, features) in enumerate(candidates, 1):
        code = f"H{n}"
        private[code] = host
        items.append({"id": code, **features})
    return {
        "summary": dict(summary),
        "devices": by_device,
        "cases": items,
        "failures_by_source": dict(failures_by_source),
    }, private
