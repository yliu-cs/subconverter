# Maintenance and recovery

## Before changing a profile

Run `uv run subconverter status` to review local proxy, group and rule counts and cache health. Traffic figures reflect the last successful fetch.

- Run `uv run subconverter update` to refresh all profiles.
- Use `uv run subconverter generate --offline` after a policy edit. New or changed sources require a successful online fetch first. Offline mode never falls back to the network.
- Preview AI changes with `uv run subconverter generate full --offline -o preview.yaml`. Run `uv run subconverter validate config/preview.yaml`, then check AI candidate order and precedence over media rules.

## Validation and recovery

Structural validation detects duplicate names, empty lists, invalid ports, missing credentials, broken references, cycles and misplaced final rules. Mihomo runs when available.

Geodata lookup checks `MIHOMO_HOME`, `cache/geodata/`, user Mihomo directories and Mac FlClash data. Supply local databases as needed. Raw engine output is suppressed to protect credentials.

Each output keeps one previous copy under `backups/` after replacement. Use `uv run subconverter rollback full` or omit the name to restore all profiles. Restoration validates first and can be reversed. Caches, policies and the retired SG profile are unaffected.

## Development checks

```sh
uv sync --locked
uv run python -m unittest discover -s tests -v
uv run subconverter validate
git diff --cached --stat
git diff --cached --check
.githooks/pre-commit
```

Skip current profile validation in a fresh clone. Use temporary fixtures for tests. Keep subscriptions, keys, caches, backups and internal documentation out of Git. Review staged files even with hooks installed.
