import urllib.parse
from typing import Optional

from ..models import ProxyNode


def parse_trojan(link: str) -> Optional[ProxyNode]:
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
            "grpc-opts": {"grpc-service-name": query.get("serviceName", [""])[0]}
            if query.get("type") == ["grpc"]
            else None,
            "ws-opts": {
                "path": query.get("path", ["/"])[0],
                "headers": {"Host": query.get("host", [parsed.hostname or ""])[0]},
            }
            if query.get("type", ["tcp"])[0] == "ws"
            else None,
        },
    )


def parse_vless(link: str) -> Optional[ProxyNode]:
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
            }
            if query.get("type", ["tcp"])[0] == "ws"
            else None,
            "flow": query.get("flow", [""])[0] or None,
            "client-fingerprint": query.get("fp", [""])[0] or None,
            "reality-opts": {
                "public-key": query.get("pbk", [""])[0],
                "short-id": query.get("sid", [""])[0],
            }
            if query.get("security", ["none"])[0] == "reality"
            else None,
            "grpc-opts": {
                "grpc-service-name": query.get("serviceName", [""])[0],
            }
            if query.get("type", ["tcp"])[0] == "grpc"
            else None,
        },
    )


def parse_hysteria2(link: str) -> Optional[ProxyNode]:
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
