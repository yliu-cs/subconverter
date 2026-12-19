"""Shared input records. Keep credentials out of object representations."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass(repr=False)
class ProxyNode:
    name: str
    type: str
    server: str
    port: int
    extras: dict = field(default_factory=dict)
    display_only: bool = False


@dataclass
class ProxyGroup:
    name: str
    gtype: str
    proxies: list[str] = field(default_factory=list)
    url: str = ""
    interval: int = 120
    tolerance: int = 50
    filter_regex: Optional[str] = None
    lazy: bool = False
    region: bool = False
    expand_regions: bool = False
    members_from: Optional[str] = None
    preferred_group: Optional[str] = None
    checks: dict = field(default_factory=dict)


@dataclass
class RuleSet:
    name: str
    url: Optional[str] = None
    raw_rule: Optional[str] = None


@dataclass(frozen=True, repr=False)
class Source:
    url: str
    label: str = ""
    priority: int = 0


@dataclass(frozen=True)
class Profile:
    output: str
    region: Optional[str] = None
    ads: bool = True
    show_traffic: bool = True
    engine: str = "auto"
    smart: bool = True
