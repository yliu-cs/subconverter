"""macOS user agent and FlClash's supported install-config URL handler."""

import hashlib
import http.client
import json
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from .macos_runtime import deploy, runtime_root
from .server import PULL_FILE, URL_FILE
from .settings import ConfigError, read_mapping
from .storage import transaction
from .validator import check_engine, validate

LABEL = "local.subconverter.flclash"
PORT = 17890
APP_ID = "com.follow.clash"


def agent_config(hours):
    if not 0 <= hours <= 8760:
        raise ConfigError("The refresh interval must be between 0 and 8760 hours.")
    root = runtime_root()
    env = {
        "PATH": f"{root}/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
        "SUBCONVERTER_AGENT": "1",
        "SUBCONVERTER_RUNTIME_VERSION": "0.8.0",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return {
        "Label": LABEL,
        "ProgramArguments": [
            str(Path(sys.executable).resolve()),
            "-m",
            "subconverter",
            "serve",
            "--port",
            str(PORT),
            "--refresh-hours",
            str(hours),
        ],
        "WorkingDirectory": str(root),
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Background",
    }


def launch(*args):
    try:
        result = subprocess.run(
            ["/bin/launchctl", *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        raise ConfigError("The login service manager timed out.") from None
    return result.returncode == 0


def endpoint(root=Path(".")):
    path = root / URL_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        return None
    value = path.read_text().strip()
    if re.fullmatch(rf"http://127\.0\.0\.1:{PORT}/sub/[A-Za-z0-9_-]{{43}}", value):
        return value
    return None


def pulled(url, root=Path(".")):
    path = root / PULL_FILE
    expected = hashlib.sha256(urlsplit(url).path.encode()).hexdigest()
    return path.is_file() and path.read_text() == expected


def ready(output, root=Path(".")):
    url = endpoint(root)
    if not url or not output.is_file():
        return False
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        connection.request("HEAD", urlsplit(url).path)
        response = connection.getresponse()
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        return response.status == 200 and response.getheader("ETag") == f'"{digest}"'
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def open_flclash(url=None):
    # Pass the private URL via stdin, never through process arguments or the clipboard.
    deep_link = "flclash://install-config"
    if url:
        deep_link += "?" + urlencode({"url": url})
    script = f"""
ObjC.import("AppKit");
const ws = $.NSWorkspace.sharedWorkspace;
const uri = $.NSURL.URLWithString({json.dumps(deep_link)});
const app = ws.URLForApplicationToOpenURL(uri);
if (!app || ObjC.unwrap($.NSBundle.bundleWithURL(app).bundleIdentifier) !== "{APP_ID}") {{
    throw Error("Unexpected URL handler");
}}
"""
    if url:
        script += 'if (!ws.openURL(uri)) throw Error("Import failed");'
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-"],
            input=script,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ConfigError("The FlClash URL handler timed out.") from None
    if result.returncode:
        raise ConfigError(
            "FlClash is unavailable as a URL handler or could not open the import dialog."
        )


def manage(action, output, hours=12, reimport=False):
    if sys.platform != "darwin":
        raise ConfigError("This command requires macOS. Use serve on other platforms.")
    root = runtime_root()
    domain = f"gui/{os.getuid()}"
    job = f"{domain}/{LABEL}"
    path = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    if path.is_symlink():
        raise ConfigError("The login item cannot be a symbolic link.")
    previous = path.read_bytes() if path.exists() else None
    loaded = launch("print", job)
    if previous is not None:
        try:
            existing = plistlib.loads(previous)
        except plistlib.InvalidFileException:
            raise ConfigError("The existing login item is invalid. No changes made.") from None
        if existing.get("Label") != LABEL or existing.get("WorkingDirectory") != str(root):
            raise ConfigError("The login item belongs to a different directory. No changes made.")
    elif loaded:
        raise ConfigError("Another service uses this name. No changes made.")

    if action == "status":
        healthy = loaded and ready(root / output, root)
        print(
            "Local service matches the published profile"
            if healthy
            else "Local service is not ready"
        )
        if healthy:
            print(
                "Subscription download recorded"
                if pulled(endpoint(root), root)
                else "No client download recorded"
            )
        return
    if action == "disconnect":
        from .usage.data import directory
        from .usage.recorder import enabled

        stats = directory()
        if enabled(stats):
            from .usage.agent import setup

            setup(stats, False)
            (stats / "enabled.json").unlink(missing_ok=True)
        if loaded and not launch("bootout", job):
            raise ConfigError("Could not stop the local service. Login item retained.")
        path.unlink(missing_ok=True)
        if (
            (root / ".installed").is_file()
            and not root.is_symlink()
            and not root.parent.is_symlink()
        ):
            shutil.rmtree(root)
        print("Local subscription service disabled. FlClash profiles are unchanged.")
        return

    if not output.is_file() or output.is_symlink():
        raise ConfigError("Run uv run subconverter update to build the full profile first.")
    doc = read_mapping(output)
    validate(doc)
    check_engine(output, doc)
    open_flclash()
    desired = plistlib.dumps(agent_config(hours))
    if not loaded:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", PORT))
            except OSError:
                raise ConfigError("Local port in use. Check for another serve process.") from None
    if loaded and previous != desired:
        if not launch("bootout", job):
            raise ConfigError("Could not stop the previous service. Login item unchanged.")
    restart = not loaded or previous != desired
    try:
        deploy(output, hours)
        if restart:
            with transaction() as add:
                add(path, desired)
            if not launch("bootstrap", domain, str(path)):
                raise ConfigError("Could not load the login item.")
        for _ in range(40):
            if ready(root / output, root):
                break
            time.sleep(0.25)
        else:
            raise ConfigError(
                "Subscription service not ready. Check directory access for the login item."
            )
    except (ConfigError, OSError, subprocess.TimeoutExpired):
        if restart:
            if launch("print", job):
                launch("bootout", job)
            if previous is None:
                path.unlink(missing_ok=True)
                if (
                    (root / ".installed").is_file()
                    and not root.is_symlink()
                    and not root.parent.is_symlink()
                ):
                    shutil.rmtree(root)
            else:
                with transaction() as add:
                    add(path, previous)
                if loaded:
                    launch("bootstrap", domain, str(path))
        raise

    url = endpoint(root)
    if not url:
        raise ConfigError("Private subscription link missing.")
    if reimport or not pulled(url, root):
        open_flclash(url)
        print("Confirm the SubConverter import in FlClash. The active profile will stay selected.")
    else:
        print("Service ready. A client has downloaded this link. Use --reimport to add it again.")
