"""Private staging and replacement for configs, one-step backups and cache."""

import hashlib
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

import yaml

from .settings import ConfigError, read_mapping
from .validator import check_mihomo, validate


def encode(config, header):
    text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False, width=10**6)
    return ("\n".join(header) + "\n\n" + text).encode()


def stage(target, content):
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".yaml", delete=False) as f:
        path = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            return path
        except BaseException:
            path.unlink(missing_ok=True)
            raise


def backup_path(path):
    key = hashlib.sha256(str(path.absolute()).encode()).hexdigest()[:12]
    return Path("backups", f"{path.stem}-{key}.yaml")


@contextmanager
def transaction():
    """Stage every new and previous value on the destination filesystem."""
    staged, old, installed = {}, {}, []

    def add(target, data):
        if target.is_symlink() or target in staged:
            raise ConfigError("Duplicate output path or symbolic link.")
        staged[target] = stage(target, data)
        old[target] = stage(target, target.read_bytes()) if target.exists() else None
        return staged[target]

    try:
        yield add
        for target, temp in staged.items():
            os.replace(temp, target)
            installed.append(target)
    except BaseException:
        for target in reversed(installed):
            if old[target] is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(old[target], target)
        raise
    finally:
        for path in [*staged.values(), *old.values()]:
            if path:
                path.unlink(missing_ok=True)


def publish(outputs, cache=None, binary=None):
    previous = {path: path.read_bytes() for path in outputs if path.is_file()}
    changed = previous != outputs
    with transaction() as add:
        for target, data in outputs.items():
            if changed and target in previous:
                add(backup_path(target), previous[target])
            temp = add(target, data)
            summary = validate(read_mapping(temp))
            engine = check_mihomo(temp, binary=binary)
            report(summary, engine)
        if cache:
            for path, data in cache.pending.items():
                add(path, data)


def report(summary, engine):
    nodes, groups, rules = summary
    method = "Structure and Mihomo validation passed" if engine else "Structure validated. Mihomo unavailable"
    print(f"{nodes} proxies | {groups} groups | {rules} rules | {method}")


def write_yaml_config(output_path, config, header_lines):
    """Compatibility writer for callers using the former main module."""
    with transaction() as add:
        add(Path(output_path), encode(config, header_lines))
