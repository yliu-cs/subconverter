# Maintenance and recovery

## Before changing a profile

Run `uv run subconverter status` to review local proxy, group and rule counts and cache health. Traffic figures reflect the last successful fetch.

- Run `uv run subconverter update` to refresh all profiles.
- Use `uv run subconverter generate --offline` after a policy edit. New or changed sources require a successful online fetch first. Offline mode never falls back to the network.
- Run `uv run subconverter generate singapore` to refresh only the Singapore profile.

## Validation and recovery

Structural validation detects duplicate names, empty lists, invalid ports, missing credentials, broken references, cycles and misplaced final rules. Mihomo runs when available.

Geodata lookup checks `MIHOMO_HOME`, `cache/geodata/`, user Mihomo directories and Mac FlClash data. Supply local databases as needed. Raw engine output is suppressed to protect credentials.

Each path keeps a single previous output under `backups/`. The first generation has no backup. Prefer a named rollback after updating one profile. Validate restored files before use.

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
