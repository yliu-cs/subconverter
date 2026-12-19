import datetime
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import yaml

from .models import ProxyNode
from .protocols import SCHEMES, clash_dict_to_node, parse_proxy_link
from .protocols.encoding import decode_base64_text
from .settings import ConfigError


def fetch_text_with_headers(url: str, timeout: int = 30) -> tuple[object, dict[str, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": "Clash.Meta"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        headers = {k.lower(): v for k, v in resp.headers.items()}
        if url.endswith(".mrs"):
            return data, headers
        try:
            return data.decode("utf-8"), headers
        except UnicodeDecodeError:
            return data.decode("gbk", errors="ignore"), headers


def parse_subscription_userinfo(headers: dict[str, str]) -> Optional[dict]:
    """Parse the `subscription-userinfo` header into a dict.

    Format: `upload=N; download=N; total=N; expire=TS` (any subset).
    """
    raw = headers.get("subscription-userinfo")
    if not raw:
        return None
    parsed: dict[str, int] = {}
    for part in raw.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            parsed[k.strip()] = int(v.strip())
        except ValueError:
            pass
    if not parsed:
        return None
    return {
        "upload": parsed.get("upload", 0),
        "download": parsed.get("download", 0),
        "total": parsed.get("total", 0),
        "expire": parsed.get("expire", 0),
    }


def fmt_bytes(n: int) -> str:
    if n <= 0:
        return "0 B"
    f = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if f < 1024:
            return f"{int(f)} {u}" if u == "B" else f"{f:.2f} {u}"
        f /= 1024
    return f"{f:.2f} PB"


def fmt_expire(ts: int) -> str:
    if not ts:
        return "never"
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except (OverflowError, ValueError, OSError):
        return "unknown"


def _make_info_node(label: str) -> ProxyNode:
    """Build a non-routable pseudo-node so traffic info is visible in Clash UI proxy lists."""
    return ProxyNode(
        name=label,
        type="trojan",
        server="127.0.0.1",
        port=1,
        display_only=True,
        extras={"password": "info", "sni": "info.local", "skip-cert-verify": True},
    )


def parse_subscription(text: str) -> list[ProxyNode]:
    """Prefer plaintext formats. Some plain links also decode as garbage Base64."""
    for _ in range(3):
        text = text.strip().lstrip("\ufeff")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if any(line.partition("://")[0] in SCHEMES for line in lines):
            return [node for line in lines if (node := parse_proxy_link(line))]
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("proxies"), list):
            return [node for item in data["proxies"] if (node := clash_dict_to_node(item))]
        decoded = decode_base64_text("".join(lines))
        if decoded == text:
            break
        text = decoded
    return []


def collect(entries, cache):
    nodes, infos = [], []
    # Fetch unique URLs at the same time, then parse in subscription priority order.
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {}
        for index, entry in enumerate(entries, 1):
            if entry.url not in jobs:
                jobs[entry.url] = pool.submit(cache.read, entry.url, "subscription", index)
    failures = [
        str(job.exception()) for job in jobs.values() if isinstance(job.exception(), ConfigError)
    ]
    if failures:
        raise ConfigError(" ".join(failures))
    for index, entry in enumerate(entries, 1):
        raw, headers = jobs[entry.url].result()
        batch = parse_subscription(raw)
        if not batch:
            raise ConfigError(f"Subscription {index} returned no usable proxies. Update cancelled.")
        if entry.label:
            for node in batch:
                node.name = f"[{entry.label}] {node.name}"
        nodes.extend(batch)
        infos.append(parse_subscription_userinfo(headers))
        print(f"Subscription {index}/{len(entries)} | {len(batch)} proxies")
    return nodes, infos


def traffic_summary(infos):
    reports = [item for item in infos if item is not None]
    if not reports:
        return [], []
    used = sum(r["upload"] + r["download"] for r in reports)
    quota = sum(r["total"] for r in reports)
    expires = min((r["expire"] for r in reports if r["expire"] > 0), default=0)
    count = f"{len(reports)}/{len(infos)}"
    labels = [f"Data used: {fmt_bytes(used)}", f"Total data: {fmt_bytes(quota)}"]
    if quota:
        labels.append(f"Usage: {used / quota:.1%}")
    labels.extend([f"Expires: {fmt_expire(expires)}", f"Subscriptions: {count}"])
    header = [f"# Subscriptions: {count} reporting traffic"]
    for index, report in enumerate(infos, 1):
        if report is not None:
            traffic = fmt_bytes(report["upload"] + report["download"])
            header.append(
                f"# Subscription {index}: {traffic} / {fmt_bytes(report['total'])}"
                f" | {fmt_expire(report['expire'])}"
            )
    return [_make_info_node(label) for label in labels], header
