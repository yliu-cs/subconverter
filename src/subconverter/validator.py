"""Structural and isolated, engine-specific validation without logging private data."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .cache import ResponseCache
from .engines import concord_binary, profile_engine
from .generator import is_display
from .rules import split_rule
from .settings import ConfigError, read_mapping


def validate(config):
    proxies = config.get("proxies")
    groups = config.get("proxy-groups")
    rules = config.get("rules")
    if not all(isinstance(items, list) and items for items in (proxies, groups, rules)):
        raise ConfigError("Missing proxies, groups or routing rules.")
    builtin = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"}
    nodes, display = set(), set()
    for i, item in enumerate(proxies, 1):
        if not isinstance(item, dict):
            raise ConfigError("Invalid proxy format.")
        name = item.get("name")
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in nodes | display | builtin
            or not item.get("type")
            or not item.get("server")
            or type(item.get("port")) is not int
            or not 0 < item["port"] <= 65535
        ):
            raise ConfigError(f"Proxy {i} is invalid or has a duplicate name.")
        if item["type"] in ("ss", "ssr") and (not item.get("cipher") or not item.get("password")):
            raise ConfigError(f"Proxy {i} needs a cipher and credentials.")
        if item["type"] in ("vless", "vmess") and not item.get("uuid"):
            raise ConfigError(f"Proxy {i} needs an identity.")
        if item["type"] in ("trojan", "anytls", "hysteria2", "ssr") and not item.get("password"):
            raise ConfigError(f"Proxy {i} needs credentials.")
        (display if is_display(item) else nodes).add(name)
    if not nodes:
        raise ConfigError("No usable proxies remain after filtering.")

    providers = config.get("rule-providers", {})
    if not isinstance(providers, dict):
        raise ConfigError("Invalid rule provider definition.")
    for provider in providers.values():
        if (
            not isinstance(provider, dict)
            or provider.get("type") != "http"
            or not str(provider.get("url", "")).startswith("https://")
            or provider.get("format") not in ("mrs", "text")
            or provider.get("behavior") not in ("domain", "ipcidr", "classical")
            or provider.get("format") == "mrs"
            and provider.get("behavior") == "classical"
            or type(provider.get("interval")) is not int
            or provider["interval"] <= 0
        ):
            raise ConfigError("Invalid rule provider URL, format or interval.")
    graph = {}
    for i, group in enumerate(groups, 1):
        if not isinstance(group, dict):
            raise ConfigError("Invalid proxy group format.")
        name = group.get("name")
        refs = group.get("proxies")
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in graph
            or name in nodes | display | builtin
            or not isinstance(refs, list)
            or not refs
        ):
            raise ConfigError(f"Group {i} is invalid or has a duplicate name.")
        if group.get("type") not in ("select", "fallback", "load-balance", "url-test", "smart"):
            raise ConfigError(f"Group {i} has an invalid type.")
        if group["type"] != "select" and (
            not group.get("url")
            or not isinstance(group.get("interval"), int)
            or group["interval"] <= 0
        ):
            raise ConfigError(f"Invalid health check in group {i}.")
        if group.get("type") == "smart" and (
            group.get("tolerance", 0) not in range(65536) or not isinstance(group.get("url"), str)
        ):
            raise ConfigError(f"Smart settings out of range in group {i}.")
        for field in ("timeout", "max-failed-times", "tolerance"):
            if field in group and (
                type(group[field]) is not int or group[field] < (0 if field == "tolerance" else 1)
            ):
                raise ConfigError(f"Invalid {field} in group {i}.")
        if not all(isinstance(ref, str) for ref in refs):
            raise ConfigError("Group members must be strings.")
        graph[name] = set(refs) - nodes - builtin

    visiting, complete = set(), set()

    def visit(name):
        if name not in graph:
            raise ConfigError("A group references a missing proxy or group.")
        if name in visiting:
            raise ConfigError("Circular proxy group reference.")
        if name not in complete:
            visiting.add(name)
            for child in graph[name]:
                visit(child)
            visiting.remove(name)
            complete.add(name)

    for name in graph:
        visit(name)
    valid = nodes | graph.keys() | builtin
    for i, rule in enumerate(rules, 1):
        match, target, _ = split_rule(rule)
        if match.startswith("RULE-SET,") and match.partition(",")[2] not in providers:
            raise ConfigError(f"Rule {i} references an undefined rule set.")
        if target not in valid:
            raise ConfigError(f"Rule {i} references an unknown policy.")
        if (match == "MATCH") != (i == len(rules)):
            raise ConfigError("A single MATCH rule must appear last.")
    return len(nodes), len(groups), len(rules)


def check_mihomo(path: Path, *, binary=None, cache=None):
    """Use a private scratch home. Never echo core output containing personal data."""
    explicit = binary or os.getenv("MIHOMO_BIN")
    executable = explicit or shutil.which("mihomo")
    if not executable:
        return False
    home = Path.home()
    roots = [
        Path(".cache/geodata"),
        home / ".config/mihomo",
        home / ".config/clash",
        home / "Library/Application Support/com.follow.clash",
    ]
    if os.getenv("MIHOMO_HOME"):
        roots.insert(0, Path(os.environ["MIHOMO_HOME"]))
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = ResponseCache(None, offline=True)
        if cache:
            snapshot.pending = cache.pending
        for key, ref in read_mapping(path).get("rule-providers", {}).items():
            dest = (Path(tmp) / ref["path"]).resolve()
            if not dest.is_relative_to(Path(tmp).resolve()):
                raise ConfigError("Rule set path escapes the working directory.")
            body, _ = snapshot.read(ref["url"], "rules", key)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body if isinstance(body, bytes) else body.encode())
        for filename in ("GeoIP.dat", "GeoSite.dat", "Country.mmdb", "ASN.mmdb"):
            for root in roots:
                source = next(
                    (
                        root / name
                        for name in (
                            filename,
                            Path(filename).stem.upper() + Path(filename).suffix,
                            filename.upper(),
                            filename.lower(),
                        )
                        if (root / name).is_file()
                    ),
                    None,
                )
                if source:
                    shutil.copyfile(source, Path(tmp, filename))
                    break
        # Do not let the core fetch missing geodata while testing an offline build.
        content = path.read_bytes().lower()
        required = []
        if b"geosite:" in content or b"geosite," in content:
            required.append("GeoSite.dat")
        if b"geoip," in content or b"geoip:cn" in content:
            required.append("GeoIP.dat" if b"geodata-mode: true" in content else "Country.mmdb")
        if any(not Path(tmp, name).is_file() for name in required):
            raise ConfigError("Missing geodata. Set MIHOMO_HOME to the data directory.")
        try:
            run = subprocess.run(
                [executable, "-t", "-d", tmp, "-f", str(path.resolve())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ConfigError("Could not run Mihomo. Check MIHOMO_BIN and local geodata.") from None
        if run.returncode:
            raise ConfigError(
                "Mihomo validation failed. Check the configuration and local geodata."
            )
        return True


def check_concord(path: Path, *, binary=None, android=False):
    """Concord can return success after dropping nodes. Treat warnings as a failed build."""
    executable = concord_binary(binary)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [executable, "-t", "-c", str(path.resolve())] + (["--android"] if android else []),
                cwd=tmp,
                env={**os.environ, "HOME": tmp},
                capture_output=True,
                timeout=30,
                check=False,
            )
        if result.returncode:
            raise ConfigError("Concord rejected the configuration. Check engine compatibility.")
        report = json.loads(result.stdout)
        if (
            not isinstance(report, dict)
            or "error" in report
            or not isinstance(report.get("warnings"), list)
        ):
            raise ConfigError("Concord returned an invalid validation report.")
        warnings = report["warnings"]
        if any(
            not isinstance(w, dict)
            or w.get("level") != "info"
            or (w.get("subject") or {}).get("kind") == "node"
            for w in warnings
        ):
            raise ConfigError(
                f"Concord reported {len(warnings)} notices including a behavior warning. Publication stopped."
            )
        if warnings:
            print(f"Concord returned {len(warnings)} informational notices.")
        return True
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, UnicodeError, AttributeError):
        raise ConfigError(
            "Cannot run Concord or parse its report. Check the version and executable path."
        ) from None


def check_engine(path, config, *, engine="auto", mihomo=None, concord=None, cache=None):
    name = profile_engine(path, config, engine)
    if name == "concord":
        check_concord(path, binary=concord)
        return "Concord"
    if any(group["type"] == "smart" for group in config["proxy-groups"]):
        raise ConfigError(
            "Generate a Mihomo profile before using Mihomo with a Smart configuration."
        )
    if check_mihomo(path, binary=mihomo, cache=cache):
        return "Mihomo"
    return None
