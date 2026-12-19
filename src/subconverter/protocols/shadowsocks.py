import urllib.parse
from typing import Optional

from ..models import ProxyNode
from .encoding import decode_base64_text


def parse_ssr(link: str) -> Optional[ProxyNode]:
    body = link[6:]
    decoded = decode_base64_text(body)
    if not decoded.startswith("ssr://"):
        decoded = "ssr://" + decoded
    decoded = decoded[6:]
    main_part, _, params_part = decoded.partition("/?")
    parts = main_part.split(":")
    if len(parts) < 6:
        return None
    server, port, protocol, method, obfs, password_b64 = parts[:6]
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


def parse_ss(link: str) -> Optional[ProxyNode]:
    """Accept a whole encoded authority or separate SIP002 user information."""
    body, _, name = link[5:].partition("#")
    authority, _, query = body.partition("?")
    authority = authority.rstrip("/")
    if "@" not in authority:
        authority = decode_base64_text(authority)
    credentials, endpoint = authority.rsplit("@", 1)
    credentials = urllib.parse.unquote(credentials)
    if ":" not in credentials:
        credentials = decode_base64_text(credentials)
    cipher, password = credentials.split(":", 1)
    address = urllib.parse.urlsplit("//" + endpoint)
    extras = {"cipher": cipher, "password": password}
    plugin = urllib.parse.parse_qs(query).get("plugin", [""])[0]
    if plugin:
        kind, *opts = plugin.split(";")
        extras["plugin"] = {"obfs-local": "obfs", "simple-obfs": "obfs"}.get(kind, kind)
        aliases = {"obfs": "mode", "obfs-host": "host"}
        extras["plugin-opts"] = {
            aliases.get(key, key): value if sep else True
            for key, sep, value in (opt.partition("=") for opt in opts if opt)
        }
    return ProxyNode(
        urllib.parse.unquote(name) or "SS Node",
        "ss",
        address.hostname or "",
        address.port or 0,
        extras,
    )
