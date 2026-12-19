"""Native Mihomo providers, backed by the exact public data checked at generation."""

import ipaddress
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ..settings import ConfigError, public


@dataclass(frozen=True)
class Provider:
    id: str
    target: str
    url: str
    interval: int
    behavior: str = "classical"
    format: str = "text"
    inline: bool = False

    def definition(self):
        return {
            "type": "http",
            "behavior": self.behavior,
            "format": self.format,
            "url": self.url,
            "interval": self.interval,
            "path": f"./rules/subconverter-{self.id}.{self.format}",
        }

    def reference(self):
        suffix = ",no-resolve" if self.behavior == "ipcidr" else ""
        return f"RULE-SET,{self.id},{self.target}{suffix}"


def public_rules(binary=None):
    policy = public("rules")
    sources = []
    for item in policy["sources"]:
        data = {"interval": policy["interval"], **item}
        if data.get("format") == "mrs" and not core_path(binary):
            # MetaCubeX publishes the same domain/ipcidr data as plain text.
            if not data["url"].endswith(".mrs") or "/MetaCubeX/meta-rules-dat/" not in data["url"]:
                raise ConfigError("This MRS source requires Mihomo.")
            data.update(format="text", url=data["url"][:-4] + ".list")
        source = Provider(**data)
        if (
            not re.fullmatch("[a-z0-9-]+", source.id)
            or not source.url.startswith("https://")
            or type(source.interval) is not int
            or source.interval <= 0
            or source.behavior not in ("classical", "ipcidr", "domain")
            or source.format not in ("text", "mrs")
            or source.format == "mrs"
            and source.behavior == "classical"
            or source.inline
            and source.behavior != "classical"
        ):
            raise ConfigError("Check the public rule source ID, URL, format and interval.")
        sources.append(source)
    if len({s.id for s in sources}) != len(sources):
        raise ConfigError("Duplicate rule source ID.")
    return sources


def core_path(binary=None):
    value = binary or os.getenv("MIHOMO_BIN") or "mihomo"
    path = shutil.which(value)
    return str(Path(path).resolve()) if path else None


def decode_mrs(data, behavior, binary=None):
    core = core_path(binary)
    if not core or not isinstance(data, bytes) or not data.startswith(bytes.fromhex("28b52ffd")):
        raise ConfigError("Cannot read MRS file or locate Mihomo.")
    with tempfile.TemporaryDirectory() as folder:
        src = Path(folder, "rules.mrs")
        dest = Path(folder, "rules.txt")
        src.write_bytes(data)
        try:
            subprocess.run(
                [core, "convert-ruleset", behavior, "mrs", str(src), str(dest)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=20,
                cwd=folder,
            )
            return dest.read_text(encoding="utf-8")
        except (OSError, subprocess.SubprocessError, UnicodeError):
            raise ConfigError("Mihomo could not parse MRS data.") from None


def expressions(body, behavior, fmt, binary=None, inline=False):
    """Normalize provider entries for inspection only. Never rewrite an HTTP source."""
    text = decode_mrs(body, behavior, binary) if fmt == "mrs" else body
    result = []
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        if behavior == "domain":
            if not re.fullmatch(r"[+*.a-zA-Z0-9_-]+", line):
                raise ConfigError("Invalid domain set.")
            if line.startswith("+."):
                line = "DOMAIN-SUFFIX," + line[2:]
            elif "*" in line or line.startswith("."):
                line = "DOMAIN-WILDCARD," + line
            else:
                line = "DOMAIN," + line
        elif behavior == "ipcidr":
            network = ipaddress.ip_network(line, strict=False)
            line = (
                ("IP-CIDR," if network.version == 4 else "IP-CIDR6,") + str(network) + ",no-resolve"
            )
        else:
            kind, sep, value = (
                line.removesuffix(",no-resolve").removesuffix(",force-remote-dns").partition(",")
            )
            if inline and kind in {"SUB-RULE", "URL-REGEX", "USER-AGENT"}:
                continue
            if (
                not sep
                or not value
                or "," in value
                or kind
                not in {
                    "DOMAIN",
                    "DOMAIN-SUFFIX",
                    "DOMAIN-KEYWORD",
                    "IP-CIDR",
                    "IP-CIDR6",
                    "PROCESS-NAME",
                    "PROCESS-PATH",
                    "DOMAIN-WILDCARD",
                }
            ):
                raise ConfigError("Unsupported classical rule.")
            if kind in ("IP-CIDR", "IP-CIDR6"):
                ipaddress.ip_network(value, strict=False)
        result.append(line)
    if not result:
        raise ConfigError("Empty rule source.")
    return result


def inspect_sources(sources, cache):
    def read(pair):
        index, source = pair
        try:
            body, _ = cache.read(source.url, "rules", index)
            return expressions(body, source.behavior, source.format, cache.binary, source.inline)
        except (OSError, ValueError, TypeError) as exc:
            reason = str(exc) if isinstance(exc, ConfigError) else "Invalid content format."
            raise ConfigError(f"Rule source {source.id} failed validation. {reason}") from None

    with ThreadPoolExecutor(max_workers=5) as pool:
        entries = list(pool.map(read, enumerate(sources, 1)))
    cache.entries = {s.id: rows for s, rows in zip(sources, entries)}
    return cache.entries
