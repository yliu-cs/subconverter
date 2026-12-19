import base64
import json
import unittest

from subconverter.protocols import node_to_clash
from subconverter.subscription import parse_subscription


def encoded(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class ProtocolTests(unittest.TestCase):
    def test_raw_and_encoded_formats(self):
        text = "proxies: [{name: SG, server: host.invalid, port: 443, type: anytls, udp: false}]"
        for raw in [text, encoded(text), encoded(encoded(text))]:
            (node,) = parse_subscription(raw)
            self.assertEqual(node.type, "anytls")
            self.assertFalse(node_to_clash(node)["udp"])

    def test_shadowsocks_authorities_and_plugin(self):
        credentials = "aes-128-gcm:demo"
        endpoint = "demo.invalid:5000"
        for authority in (
            encoded(credentials + "@" + endpoint),
            credentials + "@" + endpoint,
            encoded(credentials) + "@" + endpoint,
        ):
            (node,) = parse_subscription("ss://" + authority + "#demo")
            self.assertEqual(node.extras["password"], "demo")
            self.assertEqual(node.port, 5000)
        link = "ss://" + encoded(credentials) + "@" + endpoint + "/?plugin=obfs-local%3Bobfs%3Dhttp"
        (node,) = parse_subscription(link)
        self.assertEqual(node.extras["plugin-opts"], {"mode": "http"})

    def test_protocol_links_and_transports(self):
        vmess = json.dumps({"add": "demo.invalid", "port": 443, "id": "sample", "net": "ws"})
        links = [
            "ssr://" + encoded("demo.invalid:443:origin:aes-128-gcm:plain:" + encoded("demo")),
            "vmess://" + encoded(vmess),
            "trojan://" + "demo@demo.invalid?type=grpc&serviceName=example",
            "vless://" + "demo@demo.invalid?security=reality&pbk=sample&sid=test",
            "hy2://" + "demo@demo.invalid?insecure=1",
            "hysteria2://" + "demo@demo.invalid?upmbps=10",
        ]
        for raw in ("\n".join(links), encoded("\n".join(links))):
            nodes = [node_to_clash(n) for n in parse_subscription(raw)]
            self.assertEqual(
                [n["type"] for n in nodes],
                ["ssr", "vmess", "trojan", "vless", "hysteria2", "hysteria2"],
            )
            self.assertIn("ws-opts", nodes[1])
            self.assertEqual(nodes[2]["grpc-opts"]["grpc-service-name"], "example")
            self.assertEqual(nodes[3]["reality-opts"]["short-id"], "test")
            self.assertTrue(nodes[4]["skip-cert-verify"])

    def test_invalid_source(self):
        for value in ("<html>Forbidden</html>", "ss://!", "", "proxies: [invalid]"):
            self.assertEqual(parse_subscription(value), [])
