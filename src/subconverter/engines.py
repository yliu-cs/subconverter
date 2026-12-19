"""Support the same profile on Mihomo and Concord, including FlClash's bundled core."""

import os
import plistlib
import re
import shutil
from pathlib import Path

from .settings import ConfigError

FLCLASH = Path("/Applications/FlClash.app")
ENGINES = ("auto", "mihomo", "concord")


def bundled_concord():
    try:
        info = plistlib.loads((FLCLASH / "Contents/Info.plist").read_bytes())
        version = tuple(int(x) for x in info["CFBundleShortVersionString"].split(".")[:3])
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
        return None
    executable = FLCLASH / "Contents/MacOS/FlClashCore"
    if (
        version >= (0, 9, 6)
        and info.get("CFBundleIdentifier") == "com.follow.clash"
        and executable.is_file()
        and os.access(executable, os.X_OK)
    ):
        return str(executable)
    return None


def resolve_engine(choice):
    if choice not in ENGINES:
        raise ConfigError("Choose auto, mihomo or concord.")
    if choice == "auto":
        return "concord" if bundled_concord() else "mihomo"
    return choice


def concord_binary(explicit=None):
    binary = explicit or os.getenv("CONCORD_BIN") or bundled_concord() or "concord"
    resolved = shutil.which(binary)
    if not resolved:
        raise ConfigError("Install Concord or set CONCORD_BIN.")
    return str(Path(resolved).resolve())


def adapt(config, engine, smart=True):
    """Transform the final profile without changing node options or group order."""
    engine = resolve_engine(engine)
    output = dict(config)
    groups = []
    for group in config["proxy-groups"]:
        item = dict(group)
        if item["type"] in ("url-test", "smart"):
            item["type"] = "smart" if engine == "concord" and smart else "url-test"
            if item["type"] == "url-test":
                item.pop("policy-priority", None)
        groups.append(item)
    output["proxy-groups"] = groups
    if engine == "concord":
        for key in (
            "geodata-mode",
            "geodata-loader",
            "geosite-matcher",
            "global-client-fingerprint",
        ):
            output.pop(key, None)
        if "geox-url" in output:
            output["geox-url"] = {k: v for k, v in output["geox-url"].items() if k != "geoip"}
    return output


def profile_engine(path, config, override="auto"):
    if override != "auto":
        return resolve_engine(override)
    with path.open("rb") as stream:
        head = stream.read(250)
    header = re.search(rb"^# engine: (mihomo|concord)\r?$", head, re.M)
    if header:
        return header.group(1).decode()
    return "concord" if any(g["type"] == "smart" for g in config["proxy-groups"]) else "mihomo"
