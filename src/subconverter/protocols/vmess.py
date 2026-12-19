import json
from typing import Optional

from ..models import ProxyNode
from .encoding import decode_base64_text


def parse_vmess(link: str) -> Optional[ProxyNode]:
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
            }
            if obj.get("net") == "ws"
            else None,
        },
    )
