#!/usr/bin/env .venv/bin/python
"""
SubConverter - VPN Subscription Converter
Features:
  - Fetch Base64-encoded subscription links
  - Multi-protocol support (SS, SSR, VMess, Trojan, VLESS, Hysteria2)
  - Node filtering & grouping based on ACL4SSR rules
  - Output Clash-compatible YAML configuration
"""

import argparse
import base64
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import yaml

from local_settings import LocalSettings, load_settings


# ---------------------------------------------------------------------------
# Data Model
# ---------------------------------------------------------------------------

@dataclass
class ProxyNode:
    name: str
    type: str  # ss, ssr, vmess, trojan, vless, hysteria2, etc.
    server: str
    port: int
    # protocol-specific fields stored in extras
    extras: Dict = field(default_factory=dict)



@dataclass
class ProxyGroup:
    name: str
    gtype: str  # select, url-test, fallback, load-balance
    proxies: List[str] = field(default_factory=list)
    url: str = "http://www.gstatic.com/generate_204"
    interval: int = 120
    tolerance: int = 50
    filter_regex: Optional[str] = None


@dataclass
class RuleSet:
    name: str
    url: Optional[str] = None
    raw_rule: Optional[str] = None  # for GEOIP,FINAL etc.


# ---------------------------------------------------------------------------
# Subscription Fetcher
# ---------------------------------------------------------------------------

def fetch_text(url: str, timeout: int = 30) -> str:
    text, _ = fetch_text_with_headers(url, timeout=timeout)
    return text


def fetch_text_with_headers(url: str, timeout: int = 30) -> Tuple[str, Dict[str, str]]:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Clash.Meta"
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        headers = {k.lower(): v for k, v in resp.headers.items()}
        try:
            return data.decode("utf-8"), headers
        except UnicodeDecodeError:
            return data.decode("gbk", errors="ignore"), headers


def parse_subscription_userinfo(headers: Dict[str, str]) -> Optional[Dict]:
    """Parse the `subscription-userinfo` header into a dict.

    Format: `upload=N; download=N; total=N; expire=TS` (any subset).
    """
    raw = headers.get("subscription-userinfo")
    if not raw:
        return None
    parsed: Dict[str, int] = {}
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
    import datetime
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except Exception:
        return "unknown"


def _make_info_node(label: str) -> ProxyNode:
    """Build a non-routable pseudo-node so traffic info is visible in Clash UI proxy lists."""
    return ProxyNode(
        name=label,
        type="trojan",
        server="127.0.0.1",
        port=1,
        extras={"password": "info", "sni": "info.local", "skip-cert-verify": True, "__info__": True},
    )


def _is_info_node(n: ProxyNode) -> bool:
    return bool(n.extras.get("__info__"))


def decode_base64_text(text: str) -> str:
    text = text.strip()
    # add padding if needed
    padded = text + "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
    except Exception:
        try:
            return base64.b64decode(padded).decode("utf-8", errors="ignore")
        except Exception:
            return text


def extract_links_from_yaml(text: str) -> List[str]:
    """If the decoded text is a Clash YAML config, extract proxy links from it."""
    try:
        doc = yaml.safe_load(text)
        if isinstance(doc, dict) and "proxies" in doc:
            proxies = doc["proxies"]
            if isinstance(proxies, list):
                links = []
                for p in proxies:
                    if isinstance(p, dict) and "type" in p:
                        # Convert Clash proxy dict back to a link-like scheme for unified parsing
                        links.append(p)
                return links
    except Exception:
        pass
    return []


def fetch_subscription(url: str) -> Tuple[List[str], List[Dict], Optional[Dict]]:
    """Fetch subscription, decode Base64, return (links, raw_dicts, userinfo)."""
    raw, headers = fetch_text_with_headers(url)
    userinfo = parse_subscription_userinfo(headers)
    if userinfo:
        used = userinfo["upload"] + userinfo["download"]
        print(f"[INFO] Traffic: {fmt_bytes(used)} / {fmt_bytes(userinfo['total'])} | Expires: {fmt_expire(userinfo['expire'])}")

    # Try parsing the raw response as a Clash YAML config first. base64 decoding
    # YAML text silently "succeeds" with garbage output, so YAML must come first.
    yaml_proxies = extract_links_from_yaml(raw)
    if yaml_proxies:
        print(f"[INFO] Detected Clash YAML config with {len(yaml_proxies)} proxies")
        return [], yaml_proxies, userinfo

    decoded = decode_base64_text(raw)
    yaml_proxies = extract_links_from_yaml(decoded)
    if yaml_proxies:
        print(f"[INFO] Detected Clash YAML config with {len(yaml_proxies)} proxies")
        return [], yaml_proxies, userinfo

    links = [line.strip() for line in decoded.splitlines() if line.strip()]
    # some subscriptions return multiple base64-encoded links separated by whitespace/newline
    if len(links) == 1 and not any(links[0].startswith(p) for p in PROTOCOL_SCHEMES):
        # try decode again
        decoded2 = decode_base64_text(links[0])
        links = [line.strip() for line in decoded2.splitlines() if line.strip()]
    print(f"[INFO] Fetched {len(links)} proxy links")
    return links, [], userinfo


# ---------------------------------------------------------------------------
# Protocol Parser
# ---------------------------------------------------------------------------

PROTOCOL_SCHEMES = ("ss://", "ssr://", "vmess://", "trojan://", "vless://", "hysteria2://", "hy2://")
SINGAPORE_GROUP_NAME = "Singapore"
DEFAULT_SINGAPORE_SOURCE_CONFIG = os.path.join("config", "Clash.yaml")
DEFAULT_TEST_GROUP_TYPE = "fallback"
DEFAULT_TEST_GROUP_LAZY = False
SINGAPORE_NODE_PATTERN = r"(\u65b0\u52a0\u5761|\u72ee\u57ce|\u7345\u57ce|\u5761|Singapore|\U0001f1f8\U0001f1ec|(?<![A-Za-z])SG(?![A-Za-z]))"
SINGAPORE_NODE_RE = re.compile(SINGAPORE_NODE_PATTERN, re.IGNORECASE)
NON_SINGAPORE_REGION_RE = re.compile(
    r"(\u9999\u6e2f|\u53f0\u6e7e|\u53f0\u7063|\u65e5\u672c|\u7f8e\u56fd|\u7f8e\u570b|\u97e9\u56fd|\u97d3\u570b|Hong Kong|Taiwan|Japan|United States|Korea|\U0001f1ed\U0001f1f0|\U0001f1e8\U0001f1f3|\U0001f1ef\U0001f1f5|\U0001f1fa\U0001f1f2|\U0001f1fa\U0001f1f8|\U0001f1f0\U0001f1f7|(?<![A-Za-z])(?:HK|TW|JP|US|KR|KOR)(?![A-Za-z]))",
    re.IGNORECASE,
)


def is_singapore_name(name: str) -> bool:
    return bool(SINGAPORE_NODE_RE.search(name or ""))


def is_non_singapore_region_name(name: str) -> bool:
    if is_singapore_name(name):
        return False
    return bool(NON_SINGAPORE_REGION_RE.search(name or ""))


def resolve_output_path(output_path: str) -> str:
    if not os.path.isabs(output_path) and os.path.dirname(output_path) == "":
        config_dir = os.path.join(os.getcwd(), "config")
        os.makedirs(config_dir, exist_ok=True)
        return os.path.join(config_dir, output_path)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    return output_path


def write_yaml_config(output_path: str, config: Dict, header_lines: List[str]) -> None:
    header = "\n".join(header_lines) + "\n\n"
    # Keep credentials private even during serialization, then replace atomically.
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=os.path.dirname(os.path.abspath(output_path)),
        suffix=".yaml", delete=False,
    )
    try:
        with tmp:
            tmp.write(header)
            yaml.safe_dump(config, tmp, allow_unicode=True, sort_keys=False, width=float("inf"))
        os.replace(tmp.name, output_path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    print(f"[INFO] Clash config written to: {output_path}")


def default_test_group_type(gtype: str) -> str:
    return DEFAULT_TEST_GROUP_TYPE if gtype == "url-test" else gtype


def apply_default_test_group_options(group: Dict) -> None:
    gtype = group.get("type")
    if gtype == "url-test":
        group["type"] = DEFAULT_TEST_GROUP_TYPE
        group.pop("tolerance", None)
        gtype = group["type"]

    if gtype in ("fallback", "load-balance"):
        group["lazy"] = DEFAULT_TEST_GROUP_LAZY


def find_singapore_group(proxy_groups: List[Dict]) -> Optional[Dict]:
    for group in proxy_groups:
        if isinstance(group, dict) and group.get("name") == SINGAPORE_GROUP_NAME:
            return group
    for group in proxy_groups:
        name = group.get("name", "") if isinstance(group, dict) else ""
        if isinstance(name, str) and "Singapore" in name:
            return group
    return None


def retarget_rule_for_singapore_only(rule: str) -> str:
    parts = rule.split(",")
    if len(parts) < 2:
        return rule

    target_idx = -2 if parts[-1] in {"no-resolve", "force-remote-dns"} else -1
    if is_non_singapore_region_name(parts[target_idx].strip()):
        parts[target_idx] = SINGAPORE_GROUP_NAME
    return ",".join(parts)


def build_singapore_only_config_from_existing(source_path: str) -> Tuple[Dict, int]:
    with open(source_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    if not isinstance(config, dict):
        raise ValueError(f"Invalid Clash YAML config: {source_path}")

    proxies = config.get("proxies", [])
    proxy_groups = config.get("proxy-groups", [])
    if not isinstance(proxies, list) or not isinstance(proxy_groups, list):
        raise ValueError(f"Missing proxies or proxy-groups in Clash YAML config: {source_path}")

    singapore_group = find_singapore_group(proxy_groups)
    if not singapore_group:
        raise ValueError(f"Singapore group not found: {SINGAPORE_GROUP_NAME}")

    proxy_by_name = {
        p.get("name"): p
        for p in proxies
        if isinstance(p, dict) and isinstance(p.get("name"), str)
    }
    singapore_group_proxies = singapore_group.get("proxies", [])
    if not isinstance(singapore_group_proxies, list):
        raise ValueError(f"Singapore group has no proxy list: {SINGAPORE_GROUP_NAME}")

    selected_names = [
        name
        for name in singapore_group_proxies
        if isinstance(name, str) and name in proxy_by_name
    ]
    if not selected_names:
        raise ValueError(f"Singapore group contains no matching proxy nodes: {SINGAPORE_GROUP_NAME}")

    dropped_group_names = {
        group.get("name")
        for group in proxy_groups
        if isinstance(group, dict) and is_non_singapore_region_name(group.get("name", ""))
    }
    kept_group_names = {
        group.get("name")
        for group in proxy_groups
        if isinstance(group, dict) and group.get("name") not in dropped_group_names
    }
    allowed_proxy_refs = set(selected_names)
    allowed_policy_refs = kept_group_names | {"DIRECT", "REJECT"}

    filtered_groups: List[Dict] = []
    for group in proxy_groups:
        if not isinstance(group, dict):
            continue
        group_name = group.get("name", "")
        if group_name in dropped_group_names:
            print(f"[FILTER] Removed non-Singapore group: {group_name}")
            continue

        filtered_group = dict(group)
        refs = group.get("proxies", [])
        if isinstance(refs, list):
            if group_name == singapore_group.get("name"):
                filtered_refs = selected_names
            else:
                filtered_refs = [
                    ref
                    for ref in refs
                    if isinstance(ref, str)
                    and ref not in dropped_group_names
                    and (ref in allowed_proxy_refs or ref in allowed_policy_refs)
            ]
            filtered_group["proxies"] = filtered_refs if filtered_refs else ["DIRECT"]
        apply_default_test_group_options(filtered_group)
        filtered_groups.append(filtered_group)

    filtered_rules = [
        retarget_rule_for_singapore_only(rule) if isinstance(rule, str) else rule
        for rule in config.get("rules", [])
    ]

    singapore_config = dict(config)
    singapore_config["proxies"] = [dict(proxy_by_name[name]) for name in selected_names]
    singapore_config["proxy-groups"] = filtered_groups
    singapore_config["rules"] = filtered_rules
    return singapore_config, len(selected_names)


def parse_ss(link: str) -> Optional[ProxyNode]:
    # The encoded portion may include the endpoint or just the credentials.
    try:
        body = link[5:]
        if "#" in body:
            b64, name = body.split("#", 1)
            name = urllib.parse.unquote(name)
        else:
            b64 = body
            name = "SS Node"
        decoded = decode_base64_text(b64)
        # method:password@server:port  or  method:password (server:port in b64 tail)
        if "@" in decoded:
            method_pwd, server_port = decoded.rsplit("@", 1)
        else:
            # base64 only encodes method:password, server:port is after base64 part
            method_pwd = decoded
            pre_hash = body.split("#", 1)[0]
            if "@" in pre_hash:
                _, server_port = pre_hash.rsplit("@", 1)
            else:
                return None
        method, password = method_pwd.split(":", 1)
        server, port_str = server_port.rsplit(":", 1)
        # handle plugin info if present in query (rare in raw decoded)
        return ProxyNode(
            name=name,
            type="ss",
            server=server,
            port=int(port_str),
            extras={"cipher": method, "password": password},
        )
    except Exception as e:
        print(f"[WARN] Failed to parse SS link ({type(e).__name__})")
        return None


def parse_ssr(link: str) -> Optional[ProxyNode]:
    try:
        body = link[6:]
        decoded = decode_base64_text(body)
        if not decoded.startswith("ssr://"):
            decoded = "ssr://" + decoded
        decoded = decoded[6:]
        main_part, _, params_part = decoded.partition("/?")
        parts = main_part.split(":")
        if len(parts) < 6:
            return None
        server, port, protocol, method, obfs, password_b64 = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
        password = decode_base64_text(password_b64)
        params = urllib.parse.parse_qs(params_part) if params_part else {}
        remarks = decode_base64_text(params.get("remarks", [""])[0]) or "SSR Node"
        return ProxyNode(
            name=remarks,
            type="ssr",
            server=server,
            port=int(port),
            extras={
                "cipher": method,
                "password": password,
                "protocol": protocol,
                "obfs": obfs,
                "protocol-param": decode_base64_text(params.get("protoparam", [""])[0]),
                "obfs-param": decode_base64_text(params.get("obfsparam", [""])[0]),
            },
        )
    except Exception as e:
        print(f"[WARN] Failed to parse SSR link ({type(e).__name__})")
        return None


def parse_vmess(link: str) -> Optional[ProxyNode]:
    try:
        body = link[8:]
        decoded = decode_base64_text(body)
        obj = json.loads(decoded)
        name = obj.get("ps", "VMess Node")
        return ProxyNode(
            name=name,
            type="vmess",
            server=obj.get("add", ""),
            port=int(obj.get("port", 0)),
            extras={
                "uuid": obj.get("id", ""),
                "alterId": int(obj.get("aid", 0)),
                "cipher": obj.get("scy", "auto"),
                "tls": obj.get("tls", "") == "tls",
                "servername": obj.get("sni", ""),
                "network": obj.get("net", "tcp"),
                "ws-opts": {
                    "path": obj.get("path", "/"),
                    "headers": {"Host": obj.get("host", "")},
                } if obj.get("net") == "ws" else None,
            },
        )
    except Exception as e:
        print(f"[WARN] Failed to parse VMess link ({type(e).__name__})")
        return None


def parse_trojan(link: str) -> Optional[ProxyNode]:
    try:
        parsed = urllib.parse.urlparse(link)
        name = urllib.parse.unquote(parsed.fragment) if parsed.fragment else "Trojan Node"
        query = urllib.parse.parse_qs(parsed.query)
        return ProxyNode(
            name=name,
            type="trojan",
            server=parsed.hostname or "",
            port=parsed.port or 443,
            extras={
                "password": urllib.parse.unquote(parsed.username or ""),
                "sni": query.get("sni", [parsed.hostname or ""])[0],
                "skip-cert-verify": query.get("allowInsecure", ["0"])[0] == "1",
                "network": query.get("type", ["tcp"])[0],
                "ws-opts": {
                    "path": query.get("path", ["/"])[0],
                    "headers": {"Host": query.get("host", [parsed.hostname or ""])[0]},
                } if query.get("type", ["tcp"])[0] in ("ws", "grpc") else None,
            },
        )
    except Exception as e:
        print(f"[WARN] Failed to parse Trojan link ({type(e).__name__})")
        return None


def parse_vless(link: str) -> Optional[ProxyNode]:
    try:
        parsed = urllib.parse.urlparse(link)
        name = urllib.parse.unquote(parsed.fragment) if parsed.fragment else "VLESS Node"
        query = urllib.parse.parse_qs(parsed.query)
        return ProxyNode(
            name=name,
            type="vless",
            server=parsed.hostname or "",
            port=parsed.port or 443,
            extras={
                "uuid": urllib.parse.unquote(parsed.username or ""),
                "tls": query.get("security", ["none"])[0] in ("tls", "xtls", "reality"),
                "servername": query.get("sni", [parsed.hostname or ""])[0],
                "skip-cert-verify": query.get("allowInsecure", ["0"])[0] == "1",
                "network": query.get("type", ["tcp"])[0],
                "ws-opts": {
                    "path": query.get("path", ["/"])[0],
                    "headers": {"Host": query.get("host", [parsed.hostname or ""])[0]},
                } if query.get("type", ["tcp"])[0] == "ws" else None,
                "flow": query.get("flow", [""])[0] or None,
                "client-fingerprint": query.get("fp", [""])[0] or None,
                "reality-opts": {
                    "public-key": query.get("pbk", [""])[0],
                    "short-id": query.get("sid", [""])[0],
                } if query.get("security", ["none"])[0] == "reality" else None,
                "grpc-opts": {
                    "grpc-service-name": query.get("serviceName", [""])[0],
                } if query.get("type", ["tcp"])[0] == "grpc" else None,
            },
        )
    except Exception as e:
        print(f"[WARN] Failed to parse VLESS link ({type(e).__name__})")
        return None


def parse_hysteria2(link: str) -> Optional[ProxyNode]:
    try:
        parsed = urllib.parse.urlparse(link)
        name = urllib.parse.unquote(parsed.fragment) if parsed.fragment else "Hysteria2 Node"
        query = urllib.parse.parse_qs(parsed.query)
        return ProxyNode(
            name=name,
            type="hysteria2",
            server=parsed.hostname or "",
            port=parsed.port or 443,
            extras={
                "password": urllib.parse.unquote(parsed.username or ""),
                "sni": query.get("sni", [parsed.hostname or ""])[0],
                "skip-cert-verify": query.get("insecure", ["0"])[0] == "1",
                "up": query.get("upmbps", [""])[0] or None,
                "down": query.get("downmbps", [""])[0] or None,
            },
        )
    except Exception as e:
        print(f"[WARN] Failed to parse Hysteria2 link ({type(e).__name__})")
        return None


def parse_proxy_link(link: str) -> Optional[ProxyNode]:
    link = link.strip()
    if link.startswith("ss://"):
        return parse_ss(link)
    elif link.startswith("ssr://"):
        return parse_ssr(link)
    elif link.startswith("vmess://"):
        return parse_vmess(link)
    elif link.startswith("trojan://"):
        return parse_trojan(link)
    elif link.startswith("vless://"):
        return parse_vless(link)
    elif link.startswith("hysteria2://") or link.startswith("hy2://"):
        return parse_hysteria2(link)
    return None


def clash_dict_to_node(d: Dict) -> Optional[ProxyNode]:
    """Convert a Clash YAML proxy dict directly to a ProxyNode."""
    try:
        ptype = d.get("type", "")
        name = d.get("name", "")
        server = d.get("server", "")
        port = int(d.get("port", 0))
        if not name or not server or not port:
            return None
        extras: Dict = {}
        if ptype == "ss":
            extras["cipher"] = d.get("cipher", "none")
            extras["password"] = d.get("password", "")
            if d.get("plugin"):
                extras["plugin"] = d["plugin"]
                extras["plugin-opts"] = d.get("plugin-opts", {})
        elif ptype == "ssr":
            extras["cipher"] = d.get("cipher", "none")
            extras["password"] = d.get("password", "")
            extras["protocol"] = d.get("protocol", "origin")
            extras["obfs"] = d.get("obfs", "plain")
            extras["protocol-param"] = d.get("protocol-param", "")
            extras["obfs-param"] = d.get("obfs-param", "")
        elif ptype == "vmess":
            extras["uuid"] = d.get("uuid", "")
            extras["alterId"] = int(d.get("alterId", 0))
            extras["cipher"] = d.get("cipher", "auto")
            extras["tls"] = d.get("tls", False)
            extras["servername"] = d.get("servername", "")
            extras["network"] = d.get("network", "tcp")
            if d.get("ws-opts"):
                extras["ws-opts"] = d["ws-opts"]
        elif ptype == "trojan":
            extras["password"] = d.get("password", "")
            extras["sni"] = d.get("sni", "")
            extras["skip-cert-verify"] = d.get("skip-cert-verify", False)
            extras["network"] = d.get("network", "tcp")
            if d.get("ws-opts"):
                extras["ws-opts"] = d["ws-opts"]
        elif ptype == "vless":
            extras["uuid"] = d.get("uuid", "")
            extras["tls"] = d.get("tls", False)
            extras["servername"] = d.get("servername", "")
            extras["skip-cert-verify"] = d.get("skip-cert-verify", False)
            extras["network"] = d.get("network", "tcp")
            if d.get("ws-opts"):
                extras["ws-opts"] = d["ws-opts"]
            if d.get("grpc-opts"):
                extras["grpc-opts"] = d["grpc-opts"]
            if d.get("flow"):
                extras["flow"] = d["flow"]
            if d.get("client-fingerprint"):
                extras["client-fingerprint"] = d["client-fingerprint"]
            if d.get("reality-opts"):
                extras["reality-opts"] = d["reality-opts"]
        elif ptype == "hysteria2":
            extras["password"] = d.get("password", "")
            extras["sni"] = d.get("sni", "")
            extras["skip-cert-verify"] = d.get("skip-cert-verify", False)
            if d.get("up"):
                extras["up"] = d["up"]
            if d.get("down"):
                extras["down"] = d["down"]
        else:
            # Preserve all extra fields for an unknown but valid type.
            for k, v in d.items():
                if k not in ("name", "type", "server", "port"):
                    extras[k] = v
        return ProxyNode(name=name, type=ptype, server=server, port=port, extras=extras)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Node -> Clash Proxy Dict
# ---------------------------------------------------------------------------

def node_to_clash(node: ProxyNode) -> Optional[Dict]:
    base = {"name": node.name, "type": node.type, "server": node.server, "port": node.port}
    if node.type in ("vmess", "trojan", "vless", "hysteria2"):
        base["client-fingerprint"] = node.extras.get("client-fingerprint", "chrome")
    if node.type == "ss":
        base["cipher"] = node.extras.get("cipher", "none")
        base["password"] = node.extras.get("password", "")
        if node.extras.get("plugin"):
            base["plugin"] = node.extras["plugin"]
            base["plugin-opts"] = node.extras.get("plugin-opts", {})
        base["udp"] = True
    elif node.type == "ssr":
        base["cipher"] = node.extras.get("cipher", "none")
        base["password"] = node.extras.get("password", "")
        base["protocol"] = node.extras.get("protocol", "origin")
        base["protocol-param"] = node.extras.get("protocol-param", "")
        base["obfs"] = node.extras.get("obfs", "plain")
        base["obfs-param"] = node.extras.get("obfs-param", "")
        base["udp"] = True
    elif node.type == "vmess":
        base["uuid"] = node.extras.get("uuid", "")
        base["alterId"] = node.extras.get("alterId", 0)
        base["cipher"] = node.extras.get("cipher", "auto")
        base["tls"] = node.extras.get("tls", False)
        if base["tls"] and node.extras.get("servername"):
            base["servername"] = node.extras["servername"]
        base["skip-cert-verify"] = node.extras.get("skip-cert-verify", False)
        base["network"] = node.extras.get("network", "tcp")
        if node.extras.get("ws-opts"):
            base["ws-opts"] = node.extras["ws-opts"]
        base["udp"] = True
    elif node.type == "trojan":
        base["password"] = node.extras.get("password", "")
        if node.extras.get("sni"):
            base["sni"] = node.extras["sni"]
        base["skip-cert-verify"] = node.extras.get("skip-cert-verify", False)
        base["network"] = node.extras.get("network", "tcp")
        if node.extras.get("ws-opts"):
            base["ws-opts"] = node.extras["ws-opts"]
        base["udp"] = True
    elif node.type == "vless":
        base["uuid"] = node.extras.get("uuid", "")
        base["tls"] = node.extras.get("tls", False)
        if node.extras.get("servername"):
            base["servername"] = node.extras["servername"]
        base["skip-cert-verify"] = node.extras.get("skip-cert-verify", False)
        base["network"] = node.extras.get("network", "tcp")
        if node.extras.get("ws-opts"):
            base["ws-opts"] = node.extras["ws-opts"]
        if node.extras.get("grpc-opts"):
            base["grpc-opts"] = node.extras["grpc-opts"]
        if node.extras.get("flow"):
            base["flow"] = node.extras["flow"]
        if node.extras.get("reality-opts"):
            base["reality-opts"] = node.extras["reality-opts"]
        base["udp"] = True
    elif node.type == "hysteria2":
        base["password"] = node.extras.get("password", "")
        if node.extras.get("sni"):
            base["sni"] = node.extras["sni"]
        base["skip-cert-verify"] = node.extras.get("skip-cert-verify", False)
        if node.extras.get("up"):
            base["up"] = node.extras["up"]
        if node.extras.get("down"):
            base["down"] = node.extras["down"]
        base["udp"] = True
    elif node.type == "anytls":
        base["password"] = node.extras.get("password", "")
        base["sni"] = node.extras.get("sni", "")
        base["skip-cert-verify"] = node.extras.get("skip-cert-verify", False)
        base["udp"] = True
    else:
        # Pass through unknown types with all extra fields
        for k, v in node.extras.items():
            if k not in base:
                base[k] = v
    return base


# ---------------------------------------------------------------------------
# ACL4SSR Rule Parser
# ---------------------------------------------------------------------------

def parse_acl4ssr_ini(path: str) -> Tuple[List[RuleSet], List[ProxyGroup]]:
    rulesets: List[RuleSet] = []
    groups: List[ProxyGroup] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith(";") or line.startswith("#"):
                continue
            if line.startswith("ruleset="):
                _, content = line.split("=", 1)
                if "," in content:
                    name, url = content.split(",", 1)
                    if url.startswith("[]"):
                        rulesets.append(RuleSet(name=name, raw_rule=url))
                    else:
                        rulesets.append(RuleSet(name=name, url=url))
            elif line.startswith("custom_proxy_group="):
                _, content = line.split("=", 1)
                parts = content.split("`")
                if len(parts) < 2:
                    continue
                gname = parts[0]
                gtype = parts[1]
                proxies = []
                url = "http://www.gstatic.com/generate_204"
                interval = 120
                tolerance = 50
                filter_regex = None
                idx = 2
                while idx < len(parts):
                    p = parts[idx]
                    if p.startswith("http://") or p.startswith("https://"):
                        url = p
                    elif p.isdigit():
                        # could be interval or tolerance
                        if interval == 300:
                            interval = int(p)
                        else:
                            tolerance = int(p)
                    elif p.startswith("(") and p.endswith(")"):
                        filter_regex = p[1:-1]
                    elif p == ".*":
                        proxies.append(".*")
                    elif p.startswith("[]"):
                        proxies.append(p[2:])
                    elif p:
                        proxies.append(p)
                    idx += 1
                groups.append(ProxyGroup(
                    name=gname,
                    gtype=gtype,
                    proxies=proxies,
                    url=url,
                    interval=interval,
                    tolerance=tolerance,
                    filter_regex=filter_regex,
                ))
    return rulesets, groups


# ---------------------------------------------------------------------------
# Inline Remote Rulesets
# ---------------------------------------------------------------------------

def inline_ruleset(url: str, target_name: str) -> List[str]:
    """Download a remote .list file and append target policy to each rule."""
    try:
        text = fetch_text(url, timeout=15)
        rules: List[str] = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(",")
            rule_type = parts[0] if parts else ""
            # Skip rule types not supported by Clash Meta
            if rule_type in ("SUB-RULE", "URL-REGEX", "USER-AGENT"):
                print(f"[FILTER] Skipped unsupported rule type '{rule_type}'")
                continue
            if line.endswith(",no-resolve"):
                line = line[: -len(",no-resolve")] + f",{target_name},no-resolve"
            elif line.endswith(",force-remote-dns"):
                line = line[: -len(",force-remote-dns")] + f",{target_name},force-remote-dns"
            else:
                line = f"{line},{target_name}"
            rules.append(line)
        return rules
    except Exception as e:
        print(f"[WARN] Failed to inline ruleset for {target_name} ({type(e).__name__})")
        return []


# ---------------------------------------------------------------------------
# Build Clash Config
# ---------------------------------------------------------------------------

def build_clash_config(
    nodes: List[ProxyNode],
    rulesets: List[RuleSet],
    groups: List[ProxyGroup],
    exclude_patterns: Optional[List[str]] = None,
    include_patterns: Optional[List[str]] = None,
    settings: Optional[LocalSettings] = None,
) -> Dict:
    settings = settings or LocalSettings()
    # 0. filter nodes by name patterns
    exclude_patterns = exclude_patterns or []
    include_patterns = include_patterns or []
    exclude_re = [re.compile(p, re.IGNORECASE) for p in exclude_patterns]
    include_re = [re.compile(p, re.IGNORECASE) for p in include_patterns]

    filtered_nodes: List[ProxyNode] = []
    for n in nodes:
        if not n.server or not n.port:
            continue
        name = n.name
        # Display entries bypass inclusion and exclusion filters.
        if _is_info_node(n):
            filtered_nodes.append(n)
            continue
        # exclusion
        if any(r.search(name) for r in exclude_re):
            print("[FILTER] Excluded node by name")
            continue
        # inclusion
        if include_re and not any(r.search(name) for r in include_re):
            print("[FILTER] Skipped node (not matching include)")
            continue
        filtered_nodes.append(n)

    # 1. deduplicate by name
    seen_names = set()
    valid_nodes: List[ProxyNode] = []
    for n in filtered_nodes:
        safe_name = n.name.strip().replace("`", "'")
        orig = safe_name
        cnt = 1
        while safe_name in seen_names:
            safe_name = f"{orig}_{cnt}"
            cnt += 1
        n.name = safe_name
        seen_names.add(safe_name)
        valid_nodes.append(n)

    # 2. List display entries without adding them to groups.
    proxies = []
    node_names = []
    for n in valid_nodes:
        pd = node_to_clash(n)
        if not pd:
            continue
        pd.pop("__info__", None)
        proxies.append(pd)
        if not _is_info_node(n):
            node_names.append(n.name)

    # 3. build proxy-groups
    proxy_groups = []
    all_node_names = node_names.copy()
    all_node_names.append("DIRECT")
    all_node_names.append("REJECT")

    # no-rules mode: generate a single select group with all nodes
    if not groups:
        proxy_groups.append({
            "name": "Proxy",
            "type": "select",
            "proxies": ["DIRECT"] + node_names,
        })

    # auto-select/fallback provider groups
    for g in groups:
        gtype = default_test_group_type(g.gtype)
        pg = {"name": g.name, "type": gtype}
        if gtype in ("url-test", "fallback", "load-balance"):
            pg["url"] = g.url
            pg["interval"] = g.interval
            pg["lazy"] = DEFAULT_TEST_GROUP_LAZY
            if gtype == "url-test":
                pg["tolerance"] = g.tolerance

        # resolve proxies list
        selected = []
        if g.filter_regex:
            pattern = re.compile(g.filter_regex, re.IGNORECASE)
            matched = [n.name for n in valid_nodes if pattern.search(n.name)]
            selected.extend(matched)
        else:
            for p in g.proxies:
                if p == ".*":
                    selected.extend(node_names)
                elif p in all_node_names or any(g2.name == p for g2 in groups):
                    selected.append(p)
                else:
                    # maybe it's a regex-like literal? skip if not found
                    pass
        # dedup preserve order
        deduped = []
        seen = set()
        for s in selected:
            if s not in seen:
                seen.add(s)
                deduped.append(s)
        pg["proxies"] = deduped if deduped else ["DIRECT"]
        proxy_groups.append(pg)

    # 4. build rules
    rules = [f"DOMAIN,{domain},DIRECT" for domain in settings.direct_domains]
    if groups:
        rules.extend(settings.rules)
    if not rulesets:
        rules.append("MATCH,Proxy")
    for rs in rulesets:
        if rs.raw_rule:
            if rs.raw_rule.startswith("[]GEOIP,"):
                _, cc = rs.raw_rule.split(",", 1)
                rules.append(f"GEOIP,{cc},{rs.name},no-resolve")
            elif rs.raw_rule == "[]FINAL":
                rules.append(f"MATCH,{rs.name}")
            else:
                # other inline rules
                rules.append(f"{rs.raw_rule[2:]},{rs.name}")
        elif rs.url:
            # Always inline ruleset content instead of using external RULE-SET reference
            inlined = inline_ruleset(rs.url, rs.name)
            rules.extend(inlined)

    config: Dict = {
        "mixed-port": 7890,
        "allow-lan": True,
        "bind-address": "*",
        "mode": "rule",
        "log-level": "info",
        "ipv6": True,
        "external-controller": "127.0.0.1:9090",
        "find-process-mode": "strict",
        "unified-delay": True,
        "tcp-concurrent": True,
        "global-client-fingerprint": "chrome",
        "keep-alive-interval": 30,
        "global-ua": "clash.meta",
        "geodata-mode": True,
        "geo-auto-update": True,
        "geo-update-interval": 24,
        "geox-url": {
            "geoip": "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/geoip-lite.dat",
            "geosite": "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/geosite.dat",
            "mmdb": "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/country-lite.mmdb",
            "asn": "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/GeoLite2-ASN.mmdb",
        },
        "profile": {
            "store-selected": True,
            "store-fake-ip": True,
        },
        "sniffer": {
            "enable": True,
            "force-dns-mapping": True,
            "parse-pure-ip": True,
            "sniff": {
                "HTTP": {"ports": [80, "8080-8880"], "override-destination": True},
                "TLS": {"ports": [443, 8443]},
                "QUIC": {"ports": [443, 8443]},
            },
            "skip-domain": [
                *settings.direct_domains,
                "+.push.apple.com",
                "+.apple.com",
                "Mijia Cloud",
                *settings.system_dns,
            ],
        },
        "dns": {
            "enable": True,
            "listen": ":1053",
            "ipv6": True,
            "prefer-h3": True,
            "respect-rules": True,
            "proxy-server-nameserver": [
                "https://dns.alidns.com/dns-query",
                "https://doh.pub/dns-query",
            ],
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "cache-algorithm": "arc",
            "use-system-hosts": True,
            "fake-ip-filter": [
                *settings.direct_domains,
                "+.lan", "+.local",
                "+.msftconnecttest.com", "+.msftncsi.com",
                "localhost.ptlogin2.qq.com",
                "+.srv.nintendo.net", "*.n.n.srv.nintendo.net",
                "+.stun.playstation.net",
                "xbox.*.microsoft.com", "+.xboxlive.com",
                "+.time.edu.cn", "+.ntp.org.cn",
                "+.pool.ntp.org", "time1.cloud.tencent.com",
                "+.music.163.com", "+.126.net",
                "musicapi.taihe.com", "music.taihe.com",
                "+.y.qq.com", "+.music.tc.qq.com",
                "+.kuwo.cn", "+.kugou.com",
                "+.miyoushe.com", "+.mihoyo.com",
                "+.ghproxy.com", "+.push.apple.com",
                *settings.system_dns,
                "+.stun.*.*.stun.*.*",
                "lens.l.google.com",
                "stun.l.google.com",
            ],
            "default-nameserver": [
                "223.5.5.5",
                "119.29.29.29",
            ],
            "nameserver": [
                "https://dns.alidns.com/dns-query",
                "https://doh.pub/dns-query",
            ],
            "nameserver-policy": {
                **{host: ["system"] for host in settings.direct_domains + settings.system_dns},
                "geosite:cn,private": [
                    "https://dns.alidns.com/dns-query",
                    "https://doh.pub/dns-query",
                ],
                "geosite:geolocation-!cn": [
                    "https://dns.cloudflare.com/dns-query",
                    "https://dns.google/dns-query",
                ],
            },
        },
        "proxies": proxies,
        "proxy-groups": proxy_groups,
        "rules": rules,
    }
    return config


# ---------------------------------------------------------------------------
# Main Entry
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="SubConverter - Convert VPN subscriptions to Clash config")
    parser.add_argument("--url", "-u", action="append", default=[],
                        help="Subscription URL(s). Can be specified multiple times to aggregate nodes from different sources.")
    parser.add_argument("--local-config", help="Private settings file (default: configs/local.yaml if present)")
    parser.add_argument("--output", "-o", default="clash_config.yaml", help="Output YAML file name (stored under ./config/ by default)")
    parser.add_argument("--rules", "-r", default="rules.ini", help="ACL4SSR rules INI file")
    parser.add_argument("--no-rules", action="store_true", help="Skip loading rules, only output proxy nodes")
    parser.add_argument("--singapore-only", "--sg-only", action="store_true",
                        help=f"Build a Singapore-only config from existing {DEFAULT_SINGAPORE_SOURCE_CONFIG}; no subscription URLs are fetched.")
    parser.add_argument("--source-config", default=DEFAULT_SINGAPORE_SOURCE_CONFIG,
                        help=f"Existing Clash YAML used by --sg-only. Default: {DEFAULT_SINGAPORE_SOURCE_CONFIG}")
    parser.add_argument("--exclude", "-e", action="append", default=None,
                        help="Regex pattern to exclude nodes by name. Can be used multiple times. (default: Traffic|Expire)")
    parser.add_argument("--include", "-i", action="append", default=None,
                        help="Regex pattern to include only matching nodes by name. Can be used multiple times.")
    args = parser.parse_args()

    if args.singapore_only:
        source_path = args.source_config
        if not os.path.isabs(source_path):
            source_path = os.path.join(os.getcwd(), source_path)
        output_path = resolve_output_path(args.output)

        if args.url:
            print("[INFO] Singapore-only mode reads existing config; subscription URLs are ignored")

        try:
            config, kept_count = build_singapore_only_config_from_existing(source_path)
        except (OSError, ValueError, yaml.YAMLError) as e:
            print(f"[ERROR] Cannot build Singapore configuration ({type(e).__name__})")
            sys.exit(1)

        header_lines = [
            "# ============================================================",
            "# SubConverter - Singapore Profile",
            "# ============================================================",
            f"# Group         : {SINGAPORE_GROUP_NAME}",
            f"# Nodes kept    : {kept_count}",
            "# ============================================================",
        ]
        write_yaml_config(output_path, config, header_lines)
        return

    try:
        settings = load_settings(args.local_config)
    except ValueError as exc:
        parser.error(str(exc))
    args.url = args.url or settings.subscriptions
    if not args.url:
        parser.error("add subscriptions to configs/local.yaml or supply --url/-u")

    if not args.no_rules and not os.path.exists(args.rules):
        print(f"[ERROR] Rules file not found: {args.rules}")
        sys.exit(1)

    # fetch & parse subscriptions (multiple URLs supported)
    nodes: List[ProxyNode] = []
    agg = {"upload": 0, "download": 0, "total": 0, "expire": 0}
    sub_infos: List[Optional[Dict]] = []
    for index, sub_url in enumerate(args.url, 1):
        print(f"[INFO] Fetching subscription {index}/{len(args.url)}")
        try:
            links, raw_dicts, userinfo = fetch_subscription(sub_url)
        except Exception as e:
            print(f"[WARN] Failed to fetch subscription {index} ({type(e).__name__}), skipping")
            sub_infos.append(None)
            continue
        sub_infos.append(userinfo)
        if userinfo:
            agg["upload"] += userinfo["upload"]
            agg["download"] += userinfo["download"]
            agg["total"] += userinfo["total"]
            # earliest non-zero expire across subscriptions
            if userinfo["expire"] > 0:
                agg["expire"] = userinfo["expire"] if agg["expire"] == 0 else min(agg["expire"], userinfo["expire"])
        count_before = len(nodes)
        if raw_dicts:
            for d in raw_dicts:
                node = clash_dict_to_node(d)
                if node:
                    nodes.append(node)
        else:
            for link in links:
                node = parse_proxy_link(link)
                if node:
                    nodes.append(node)
        print(f"[INFO] Parsed {len(nodes) - count_before} nodes from subscription {index}")
    print(f"[INFO] Total: {len(nodes)} nodes from {len(args.url)} subscription(s)")
    if not nodes:
        parser.error("no nodes found, leaving existing output untouched")

    # build traffic-info pseudo-nodes (displayed in Clash UI as fake proxies)
    info_nodes: List[ProxyNode] = []
    reporting = sum(info is not None for info in sub_infos)
    if reporting:
        used = agg["upload"] + agg["download"]
        info_nodes.append(_make_info_node(f"Data used: {fmt_bytes(used)}"))
        info_nodes.append(_make_info_node(f"Total data: {fmt_bytes(agg['total'])}"))
        if agg["total"] > 0:
            pct = used / agg["total"] * 100
            info_nodes.append(_make_info_node(f"Usage: {pct:.1f}%"))
        info_nodes.append(_make_info_node(f"Expires: {fmt_expire(agg['expire'])}"))
        info_nodes.append(_make_info_node(f"Subscriptions: {reporting}/{len(sub_infos)}"))
        nodes = info_nodes + nodes

    # parse rules
    if args.no_rules:
        rulesets: List[RuleSet] = []
        groups: List[ProxyGroup] = []
        print("[INFO] Skipping rules (--no-rules)")
    else:
        rulesets, groups = parse_acl4ssr_ini(args.rules)
        print(f"[INFO] Loaded {len(rulesets)} rulesets and {len(groups)} proxy groups")

    # resolve output path
    output_path = resolve_output_path(args.output)

    # build config
    exclude_patterns = args.exclude if args.exclude else ["Traffic|Expire"]
    include_patterns = args.include if args.include else []
    config = build_clash_config(
        nodes, rulesets, groups,
        exclude_patterns=exclude_patterns,
        include_patterns=include_patterns,
        settings=settings,
    )

    # build header comment block summarizing aggregated traffic
    header_lines: List[str] = ["# ============================================================"]
    header_lines.append("# SubConverter - Aggregated Subscription Info")
    header_lines.append("# ============================================================")
    if reporting:
        used = agg["upload"] + agg["download"]
        header_lines.append(f"# Subscriptions : {reporting}/{len(sub_infos)} reporting traffic")
        header_lines.append(f"# Upload        : {fmt_bytes(agg['upload'])}")
        header_lines.append(f"# Download      : {fmt_bytes(agg['download'])}")
        header_lines.append(f"# Used (total)  : {fmt_bytes(used)}")
        header_lines.append(f"# Quota         : {fmt_bytes(agg['total'])}")
        if agg["total"] > 0:
            header_lines.append(f"# Usage         : {used/agg['total']*100:.1f}%")
        header_lines.append(f"# Earliest expire: {fmt_expire(agg['expire'])}")
        header_lines.append("# Per-subscription:")
        for index, info in enumerate(sub_infos, 1):
            if info:
                u = info["upload"] + info["download"]
                header_lines.append(f"#   - Subscription {index}")
                header_lines.append(f"#     used {fmt_bytes(u)} / {fmt_bytes(info['total'])}, expire {fmt_expire(info['expire'])}")
            else:
                header_lines.append(f"#   - Subscription {index}  [no traffic info]")
    else:
        header_lines.append("# (no subscription-userinfo header reported by any source)")
    header_lines.append("# ============================================================")
    write_yaml_config(output_path, config, header_lines)


if __name__ == "__main__":
    main()
