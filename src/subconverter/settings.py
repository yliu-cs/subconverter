"""Read repository policy and private inputs separately."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import yaml

from .models import Profile, Source


class ConfigError(ValueError):
    """A diagnostic safe to display without exposing input values."""


def read_mapping(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raise ConfigError("Cannot read YAML. Check the path and syntax.") from None
    if not isinstance(data, dict):
        raise ConfigError("The top level of the configuration must be a mapping.")
    return data


def public(name: str) -> dict:
    try:
        return read_mapping(Path("config", name + ".yaml"))
    except ConfigError as exc:
        raise ConfigError(f"config/{name}.yaml - {exc}") from None


def strings(values) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise ConfigError("Expected a list of nonempty strings.")
    return [v.strip() for v in values]


@dataclass(repr=False)
class LocalSettings:
    subscriptions: list[Source] = field(default_factory=list)
    direct_domains: list[str] = field(default_factory=list)
    system_dns: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    auto_exclude_types: list[str] = field(default_factory=list)


def sources(items) -> list[Source]:
    result = []
    if not isinstance(items, list):
        raise ConfigError("subscriptions must be a list.")
    for item in items:
        if isinstance(item, str):
            item = {"url": item}
        try:
            source = Source(**item)
            parsed = urlsplit(source.url)
            if (
                parsed.scheme not in ("https", "http")
                or not parsed.hostname
                or not isinstance(source.label, str)
                or not isinstance(source.priority, int)
            ):
                raise ValueError()
        except (TypeError, ValueError, AttributeError):
            raise ConfigError(
                "Each subscription needs an HTTP or HTTPS URL. label and priority are optional."
            ) from None
        result.append(source)
    return sorted(result, key=lambda entry: entry.priority, reverse=True)


def load_settings(path: Optional[str] = None) -> LocalSettings:
    source = Path(path or "config/local.yaml")
    if path is None and not source.exists():
        return LocalSettings()
    data = read_mapping(source)
    entries = sources(data.pop("subscriptions", []))
    if data.keys() - {"direct_domains", "system_dns", "rules", "auto_exclude_types"}:
        raise ConfigError("Unknown local settings. See local.example.yaml.")
    settings = LocalSettings(entries, **{k: strings(v) for k, v in data.items()})
    if any("," in host or host.startswith(("*", "+", ".")) for host in settings.direct_domains):
        raise ConfigError("direct_domains accepts exact domains only.")
    return settings


def load_profiles() -> dict:
    profiles = {}
    outputs = set()
    for path in [Path("config/full.yaml"), *sorted(Path("config/profiles").glob("*.yaml"))]:
        try:
            profile = Profile(**read_mapping(path))
        except TypeError:
            raise ConfigError("Invalid profile fields. Check config/profiles/.") from None
        if (
            not isinstance(profile.output, str)
            or Path(profile.output).name != profile.output
            or not profile.output.endswith(".yaml")
            or profile.output.casefold() in outputs
            or profile.engine not in ("auto", "concord", "mihomo")
            or type(profile.smart) is not bool
            or type(profile.ads) is not bool
            or type(profile.show_traffic) is not bool
            or (profile.region is not None and not isinstance(profile.region, str))
        ):
            raise ConfigError(
                "Duplicate output, invalid YAML filename or invalid profile field type."
            )
        outputs.add(profile.output.casefold())
        if path.stem in profiles:
            raise ConfigError("Duplicate profile name.")
        profiles[path.stem] = profile
    if "full" not in profiles or profiles["full"].region is not None:
        raise ConfigError("Run from the project root with a full profile in config/full.yaml.")
    return profiles
