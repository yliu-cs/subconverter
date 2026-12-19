# SubConverter

Merge subscriptions into one Mihomo profile in `output/Clash.yaml`. Use latency tests for ordinary traffic and ordered failover for AI services.

## Getting started

Run commands from the project root on macOS or Linux with Python 3.9+, uv and `flock`. Install Mihomo on PATH or set `MIHOMO_BIN` for native validation.

```sh
uv sync --locked
git config --local core.hooksPath .githooks
(umask 077 && cp -n config/local.example.yaml config/local.yaml)
```

Add subscriptions and private overrides to `config/local.yaml`. Review [listener settings](config/clash.yaml) before starting. LAN access is enabled by default. The initial build fetches subscriptions and public rules.

```sh
uv run subconverter update
uv run subconverter validate
uv run subconverter status
```

When upgrading an older workspace, move `configs/local.yaml` to `config/local.yaml` and `config/Clash.yaml` to `output/`. Compare existing destinations first. Run `uv run subconverter rules update` to keep the current proxies.

## Using FlClash

Load `output/Clash.yaml` in rule mode. The client needs access to remote rules and geodata on first use. Select AI Stable under AI Services to follow the Singapore proxies in source order, or choose a region or proxy manually.

Mihomo refreshes remote providers after import. For proxies and inline policies, run the optional local server and add its URL in FlClash with periodic client refresh.

```sh
uv run subconverter serve --refresh-hours 12
```

The service listens on loopback. On macOS, copy the link from another terminal with `pbcopy < .cache/subscription.url`. Keep it private. The imported profile still works while the server is stopped. Restart the service for updates. See [maintenance](docs/maintenance.md).

## Commands

| Command after `uv run subconverter` | Purpose |
|---|---|
| `rules check --history` | Inspect sources, duplicate conditions, conflicts, regression cases and upstream dates |
| `rules diff` | Compare current and proposed rules without publishing |
| `rules update` | Reuse proxies and refresh rules, groups, DNS and runtime settings |
| `rules update --offline -o preview.yaml` | Preview cached policies at `output/preview.yaml` |
| `route chatgpt.com` | Predict the matching policy, position and source offline |
| `update` | Fetch proxies and rules and generate every profile |
| `generate full --offline` | Rebuild the full profile from cached responses |
| `validate [profile or file]` | Validate structure and use Mihomo when installed |
| `status` | Inspect proxies, caches, traffic and output offline |

The legacy `uv run python main.py` entry point still builds full. An external `-r` file or `--no-rules` replaces the default public routing and groups.

## Workspace

| Directory | Contents |
|---|---|
| [config/](config/) | Policies, full profile, regression checks and untracked settings |
| `output/` | Generated FlClash profiles |
| `.cache/` | Successful responses, locks and local links, excluded from Git |
| [src/subconverter/](src/subconverter/) | CLI, conversion, providers and local services |
| [tests/](tests/) | Temporary workspaces and synthetic subscriptions |

Protect settings, output and caches locally. There are no persistent backups. Keep credentials out of Git, documentation and shell history.

[Architecture](docs/architecture.md) | [Preferences](docs/preferences.md) | [Routing](docs/routing.md) | [Maintenance](docs/maintenance.md) | [Changelog](CHANGELOG.md)
