"""Compatibility entry point. New commands use uv run subconverter."""

from subconverter.cli import main as cli
from subconverter.generator import build_clash_config
from subconverter.models import ProxyGroup, ProxyNode, RuleSet
from subconverter.storage import write_yaml_config
from subconverter.subscription import fetch_text_with_headers

__all__ = ["main", "build_clash_config", "ProxyGroup", "ProxyNode", "RuleSet", "write_yaml_config"]


def main():
    cli(legacy=True, fetch=fetch_text_with_headers)


if __name__ == "__main__":
    main()
