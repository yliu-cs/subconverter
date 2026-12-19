"""Inspect the index, using --all for CI. Never print matching lines or private values."""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit


def git(*args):
    return subprocess.check_output(["git", *args])


def private_terms():
    config = Path("config/local.yaml")
    if not config.exists():
        return set()

    import yaml

    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    terms = set(data.get("direct_domains", []))
    terms.update(host.lstrip("+*.") for host in data.get("system_dns", []))
    for rule in data.get("rules", []):
        fields = rule.split(",")
        if fields[0] in {"DOMAIN", "DOMAIN-SUFFIX"}:
            terms.add(fields[1])
    for item in data.get("subscriptions", []):
        url = item["url"] if isinstance(item, dict) else item
        terms.add(url)
        parsed = urlsplit(unquote(url))
        terms.add(parsed.hostname or "")
        terms.update(value for _, value in parse_qsl(parsed.query) if len(value) >= 12)
        terms.update(part for part in parsed.path.split("/") if len(part) >= 16)
    return {term.lower() for term in terms if term}


CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:github_pat_|gh[pousr]_)[a-zA-Z0-9_]{20,}"
    r"|https?://[^/\s]+/sub/[a-zA-Z0-9_-]{32,}"
    r"|(?:ss|ssr|vmess|vless|trojan|hy2|hysteria2|anytls)://[a-z0-9_%-]{5,}"
    r"|https?://[^/\s]+:[^/\s]+@"
    r"|[?&](?:token\d*|access_token|api[_-]?key|secret|key|password)=[^&\s]{5,}"
    r"|^\s*(?:password|uuid|private-key|api[_-]?key|token)\s*(?::\s*|=\s*['\"])\S{6,}",
    re.IGNORECASE | re.MULTILINE,
)


def main():
    if sys.argv[1:] not in ([], ["--all"]):
        sys.exit("Usage: check_staged.py [--all]")
    try:
        terms = private_terms()
    except Exception:
        sys.exit("Cannot check private settings. Verify config/local.yaml and run uv sync.")
    ignored = git("ls-files", "-ci", "--exclude-from=.gitignore", "-z").split(b"\0")
    if any(ignored):
        sys.exit("Refusing to commit an ignored file. Review git ls-files -ci --exclude-standard.")
    if "--all" in sys.argv:
        paths = git("ls-files", "-z")
    else:
        paths = git("diff", "--cached", "--no-renames", "--name-only", "--diff-filter=ACMT", "-z")
    for path in paths.split(b"\0"):
        if not path:
            continue
        blob = git("show", b":" + path)
        if not path.isascii() or not blob.isascii() or b"\x00" in blob:
            sys.exit("Use English ASCII text and filenames. Do not commit binary data.")
        text = blob.decode("ascii")
        if path.startswith(b"config/") and path.endswith(b".yaml"):
            import yaml

            try:
                values = yaml.safe_load(text)
                if (
                    not isinstance(values, dict)
                    or values.get("subscriptions")
                    or "proxies" in values
                    or path == b"config/local.example.yaml"
                    and any(values.values())
                ):
                    sys.exit("Refusing to commit private subscriptions or a generated config.")
            except yaml.YAMLError:
                sys.exit("Invalid YAML in config/.")
        if text.startswith("SQLite format 3\0") or (
            not path.endswith(b".py")
            and (
                "subconverter-daily-v1" in text
                or re.search(r'\{\s*"H[0-9]+"\s*:\s*"[^"]+\.[^"]+"', text)
                or re.search(r"\[(?:TCP|UDP)\] .+ --> \S+ .*(?:using |error:)", text)
            )
        ):
            sys.exit("Refusing to commit a device usage export.")
        decoded = unquote(unquote(text))
        lower = decoded.lower()
        if CREDENTIAL.search(decoded) or any(term in lower for term in terms):
            sys.exit("Possible private data in the index. Commit stopped.")


if __name__ == "__main__":
    main()
