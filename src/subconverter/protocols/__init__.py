"""Link adapters and lossless conversion of existing YAML proxy options."""

from typing import Optional

from ..models import ProxyNode
from .shadowsocks import parse_ss, parse_ssr
from .tls import parse_hysteria2, parse_trojan, parse_vless
from .vmess import parse_vmess

SCHEMES = {
    "ss": parse_ss,
    "ssr": parse_ssr,
    "trojan": parse_trojan,
    "vmess": parse_vmess,
    "vless": parse_vless,
    "hysteria2": parse_hysteria2,
    "hy2": parse_hysteria2,
}
BASE_KEYS = {"name", "type", "server", "port"}


def valid_node(node):
    return (
        node
        and all(isinstance(v, str) and v.strip() for v in (node.name, node.type, node.server))
        and 0 < node.port <= 65535
    )


def parse_proxy_link(link: str) -> Optional[ProxyNode]:
    parse = SCHEMES.get(link.partition("://")[0])
    if parse:
        try:
            node = parse(link.strip())
            if valid_node(node):
                return node
        except (ValueError, TypeError, IndexError, AttributeError):
            pass
    return None


def clash_dict_to_node(data: dict) -> Optional[ProxyNode]:
    try:
        extras = {k: v for k, v in data.items() if k not in BASE_KEYS}
        node = ProxyNode(data["name"], data["type"], data["server"], int(data["port"]), extras)
        if valid_node(node):
            return node
    except (TypeError, ValueError, KeyError, AttributeError):
        pass
    return None


def node_to_clash(node: ProxyNode) -> dict:
    result = dict(name=node.name, type=node.type, server=node.server, port=node.port)
    result.update(
        {
            k: v
            for k, v in node.extras.items()
            if k not in BASE_KEYS and k != "__info__" and v is not None
        }
    )
    if node.type in ("vmess", "trojan", "vless", "hysteria2"):
        result.setdefault("client-fingerprint", "chrome")
    if node.type in SCHEMES or node.type == "anytls":
        result.setdefault("udp", True)
    return result
