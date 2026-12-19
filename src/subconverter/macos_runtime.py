"""Deploy a private, self-contained job outside macOS's protected Documents tree."""

import hashlib
import os
import shutil
import sys
from pathlib import Path

import yaml

from .cache import ResponseCache
from .settings import ConfigError, read_mapping
from .storage import transaction

INPUTS = ("checks", "clash", "custom", "dns", "full", "groups", "nodes", "rules")


def runtime_root():
    key = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()[:16]
    return Path.home() / "Library/Application Support/SubConverter" / key


def stage_inputs(add, root, online, local=None):
    for name in INPUTS:
        path = Path("config", name + ".yaml")
        add(root / path, path.read_bytes())
    private = Path(local or "config/local.yaml")
    if online:
        # The agent refreshes rules only. It never needs short-lived subscription links.
        settings = read_mapping(private) if private.is_file() else {}
        settings["subscriptions"] = []
        add(root / "config/local.yaml", yaml.safe_dump(settings, allow_unicode=True).encode())


def deploy(output, hours):
    root = runtime_root()
    if root.is_symlink() or root.parent.is_symlink():
        raise ConfigError("The service directory cannot be a symbolic link.")
    if root.exists() and any(root.iterdir()) and not (root / ".installed").is_file():
        raise ConfigError("The service directory contains unrelated files. No changes made.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    with transaction() as add:
        for package in (Path(__file__).parent, Path(yaml.__file__).parent):
            for src in package.rglob("*.py"):
                add(root / package.name / src.relative_to(package), src.read_bytes())
        if hours:
            # A newly installed agent needs the current public snapshots for offline assessment.
            cache = ResponseCache(None, offline=True)
            sources = read_mapping(output).get("rule-providers", {}).values()
            for url in {s["url"] for s in sources if s.get("type") == "http" and s.get("url")}:
                path = cache.path(url, "rules")
                if path.is_file() and not path.is_symlink():
                    add(root / path, path.read_bytes())
            for program in ("mihomo", "concord"):
                core = shutil.which(os.getenv(program.upper() + "_BIN") or program)
                if core:
                    temp = add(root / "bin" / program, Path(core).read_bytes())
                    temp.chmod(0o700)
            for name in ("GeoIP.dat", "GeoSite.dat", "Country.mmdb", "ASN.mmdb"):
                places = [
                    Path(".cache/geodata"),
                    Path.home() / ".config/mihomo",
                    Path.home() / ".config/clash",
                    Path.home() / "Library/Application Support/com.follow.clash",
                ]
                if os.getenv("MIHOMO_HOME"):
                    places.insert(0, Path(os.environ["MIHOMO_HOME"]))
                src = next((folder / name for folder in places if (folder / name).is_file()), None)
                if src:
                    add(root / ".cache/geodata" / name, src.read_bytes())
        stage_inputs(add, root, bool(hours))
        add(root / output, output.read_bytes())
        add(root / ".installed", str(hours).encode())
    if not hours:
        (root / "config/local.yaml").unlink(missing_ok=True)
    return root


def sync_published(outputs, full, local=None):
    """Push only a successfully published full profile. Previews stay in the workspace."""
    if sys.platform != "darwin" or full not in outputs or os.environ.get("SUBCONVERTER_AGENT"):
        return
    root = runtime_root()
    marker = root / ".installed"
    if not marker.is_file() or root.is_symlink() or root.parent.is_symlink():
        return
    import fcntl

    with (root / ".cache/.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with transaction() as add:
            stage_inputs(add, root, bool(int(marker.read_text())), local)
            add(root / full, outputs[full])
    print("Synced the local FlClash subscription.")
