# SubConverter

Build a single Mihomo profile at `config/Clash.yaml` from multiple subscriptions with separate AI routing.

## Choosing an AI route

Import the full profile in rule mode. AI Services selects Singapore by default. Choose another available region or a specific proxy without changing ordinary traffic.

Switch clients using the old SG file to the full profile. The built-in Singapore profile and SG-specific flags have been retired.

## First use

Run at the project root with Python 3.9+, uv and a macOS or Linux environment with file locking.

```sh
uv sync --locked
git config --local core.hooksPath .githooks
(umask 077 && cp -n configs/local.example.yaml configs/local.yaml)
```

Set `subscriptions` in `configs/local.yaml`. Add local routing and DNS exceptions there. Initial generation fetches subscriptions and rules.

```sh
uv run subconverter update
uv run subconverter validate
uv run subconverter status
```

## Common operations

| Command after `uv run subconverter` | Purpose |
|---|---|
| `update` | Refresh subscriptions and rules and generate all profiles |
| `generate full` | Refresh the full profile online |
| `generate --offline` | Build from cached responses |
| `generate full --offline -o preview.yaml` | Preview the full profile offline |
| `validate [profile or file]` | Validate selected profiles or a file |
| `status` | Show proxy counts, rule counts, cached usage and backup status |
| `rollback [profile]` | Restore one or all previous profiles |

Validation checks proxies, group references, cycles and the final route. If installed, Mihomo runs with `-t`. Set `MIHOMO_BIN` or `--mihomo` to select an executable and `MIHOMO_HOME` for geodata. Without a binary the report indicates structural validation only.

## Configuration

| File | Settings |
|---|---|
| [Local template](configs/local.example.yaml) | Private subscriptions and overrides |
| [clash.yaml](configs/clash.yaml) | Listener, runtime and sniffing options |
| [nodes.yaml](configs/nodes.yaml) | Filtering and deduplication |
| [custom.yaml](configs/custom.yaml) | Priority routing |
| [full.yaml](configs/profiles/full.yaml) | Full profile settings |

The legacy `uv run python main.py` entry point builds full. Policies moved from `rules.ini` to YAML. Pass `-r` for external ACL4SSR rules.

## Maintenance

- [Architecture and data flow](docs/architecture.md)
- [Defaults and profiles](docs/preferences.md)
- [Routing priority](docs/routing.md)
- [Testing, publication and recovery](docs/maintenance.md)
- [Changelog](CHANGELOG.md)

Keep private settings, output, caches and backups local. Transfer `configs/local.yaml` securely when migrating. Never paste credentials into documentation, tests, shell history or commit messages.
