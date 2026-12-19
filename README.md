# SubConverter

Build full and Singapore Mihomo profiles from multiple subscriptions using shared routing and private settings.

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
| `generate singapore` | Derive Singapore from the current full profile |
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
| [full.yaml](configs/profiles/full.yaml) and [singapore.yaml](configs/profiles/singapore.yaml) | Profile options |

Legacy commands `uv run python main.py -o Clash.yaml` and `uv run python main.py --sg-only -o Clash_SG.yaml` remain available. Public policies moved from `rules.ini` to YAML. Use `-r` for an external ACL4SSR file.

## Maintenance

- [Architecture and data flow](docs/architecture.md)
- [Defaults and profiles](docs/preferences.md)
- [Routing priority](docs/routing.md)
- [Testing, publication and recovery](docs/maintenance.md)
- [Changelog](CHANGELOG.md)

Keep private settings, output, caches and backups local. Transfer `configs/local.yaml` securely when migrating. Never paste credentials into documentation, tests, shell history or commit messages.
