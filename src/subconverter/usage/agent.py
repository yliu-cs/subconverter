"""Install a dedicated recorder for the current macOS login, never a system daemon."""

import os
import plistlib
import sys
from pathlib import Path

from ..flclash import agent_config, launch
from ..macos_runtime import runtime_root
from ..settings import ConfigError
from ..storage import transaction
from .recorder import STATES, controller_key, today_counts

LABEL = "local.subconverter.usage"


def job():
    return f"gui/{os.getuid()}/{LABEL}"


def setup(root, active):
    path = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    if not active and not path.exists():
        return
    if sys.platform != "darwin" or path.is_symlink():
        raise ConfigError(
            "The background recorder requires macOS and a valid LaunchAgents directory."
        )
    base = runtime_root()
    if active:
        if not (base / "subconverter/usage/recorder.py").is_file():
            raise ConfigError("Run flclash connect to redeploy the local service first.")
        try:
            controller_key()
        except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
            raise ConfigError(
                "Enable the local controller, set a strong key and disable cross-origin access."
            ) from None
    previous = path.read_bytes() if path.exists() else None
    loaded = launch("print", job())
    if previous is not None:
        try:
            existing = plistlib.loads(previous)
        except plistlib.InvalidFileException:
            raise ConfigError("Invalid recorder login item. No changes made.") from None
        if existing.get("Label") != LABEL or existing.get("WorkingDirectory") != str(base):
            raise ConfigError("Another project owns the recorder. No changes made.")
    elif loaded:
        raise ConfigError("Another login item uses this name.")
    if loaded and not launch("bootout", job()):
        raise ConfigError("Could not stop the previous recorder. Settings retained.")
    (root / "recorder.state").unlink(missing_ok=True)
    if not active:
        path.unlink(missing_ok=True)
        return
    config = agent_config(0)
    config["Label"] = LABEL
    config["ProgramArguments"] = [
        config["ProgramArguments"][0],
        "-m",
        "subconverter.usage.recorder",
    ]
    try:
        with transaction() as add:
            add(path, plistlib.dumps(config))
        if not launch("bootstrap", f"gui/{os.getuid()}", str(path)):
            raise ConfigError("Recorder registration failed. Previous settings restored.")
    except (OSError, ConfigError):
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            with transaction() as add:
                add(path, previous)
            if loaded:
                launch("bootstrap", f"gui/{os.getuid()}", str(path))
        raise


def report(root):
    state = root / "recorder.state"
    if not launch("print", job()):
        status = "login item not loaded"
    elif state.is_file():
        status = STATES.get(state.read_text(), "not ready")
    else:
        status = "starting"
    hosts, events, failures = today_counts(root)
    print(
        f"Mac recorder {status} | addresses today {hosts} | connections {int(events)} | dial failures {int(failures)}"
    )
