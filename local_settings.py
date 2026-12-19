"""Private inputs for the CLI. Never include their values in diagnostics."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml


@dataclass(repr=False)
class LocalSettings:
    subscriptions: List[str] = field(default_factory=list)
    direct_domains: List[str] = field(default_factory=list)
    system_dns: List[str] = field(default_factory=list)
    rules: List[str] = field(default_factory=list)


def load_settings(path: Optional[str] = None) -> LocalSettings:
    source = Path(path or "configs/local.yaml")
    if path is None and not source.exists():
        return LocalSettings()
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raise ValueError("Cannot read local settings. Check the file and YAML syntax.") from None

    fields = {"subscriptions", "direct_domains", "system_dns", "rules"}
    if not isinstance(data, dict) or data.keys() - fields:
        raise ValueError("Invalid settings. See configs/local.example.yaml for supported fields.")
    for key, values in data.items():
        if not isinstance(values, list) or not all(
            isinstance(value, str) and value.strip() for value in values
        ):
            raise ValueError(f"Expected a list of non-empty strings for {key}.")
        data[key] = [value.strip() for value in values]
    settings = LocalSettings(**data)
    if any(not url.startswith(("https://", "http://")) for url in settings.subscriptions):
        raise ValueError("Subscription URLs in local settings must use HTTP or HTTPS.")
    if any("," in host or host.startswith(("*", "+", ".")) for host in settings.direct_domains):
        raise ValueError("Expected exact hostnames in direct_domains.")
    return settings
