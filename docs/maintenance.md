# Maintenance

## Updating only the rules

```sh
uv run subconverter status
uv run subconverter rules check --history
uv run subconverter rules diff
uv run subconverter rules update -o preview.yaml
uv run subconverter rules update
uv run subconverter validate
uv run subconverter route chatgpt.com
```

`check` and `diff` leave output and cache untouched. Check reports rule counts, duplicates, conflicts and fetch times. Add `--history` for public GitHub commit dates using gh when available. Unavailable dates appear as unknown. Use `--offline` for cached data only.

`rules update` recovers proxies from the current profile and reapplies filters, groups and DNS without contacting subscription providers. A full update can restore filtered proxies. A preview validates the output without replacing the published cache. After an initial `update`, use `uv run subconverter generate --offline` to rebuild from saved responses.

## macOS login service

Run `uv run subconverter flclash connect` from the project root. It validates the full profile, installs the user LaunchAgent `local.subconverter.flclash`, verifies the served digest and requests import through FlClash. Select the new subscription in the client. Later runs skip the import after a recorded download unless you pass `--reimport`.

The service uses `127.0.0.1:17890`, the same port as foreground mode. Its per-project runtime under `~/Library/Application Support/SubConverter/` stores settings and resources privately. Protect this directory and keep service URLs out of logs and Git.

Full publications sync to the service. Previews leave it untouched. Background updates run every 12 hours, keep valid output on failure and never write back to the repository. Redeploy after code changes. The client refreshes independently.

Run `uv run subconverter flclash status` to check the login item and served digest. A download does not prove the profile is selected. Run `uv run subconverter flclash disconnect` to remove the job and runtime copy while retaining the client and project files.

## Foreground subscription server

```sh
uv run subconverter serve --refresh-hours 12
```

Copy the link with `pbcopy < .cache/subscription.url` from a second terminal on macOS. Only requests with the random key can reach the profile. Change the loopback port with `--port`. To rotate the key, stop the server, remove the link file, restart and update the client.

By default `serve` serves the existing file. The first refresh runs after one interval if configured. Failures preserve previous output. Press Ctrl+C to stop. No login item is installed.

## Switching engines

- Run `rules diff --offline`, then `rules update --engine concord --offline -o preview.yaml`. Compare proxy counts, regional order, direct routes and all 23 rule providers. Prefix these commands with `uv run subconverter`.
- `--engine` overrides the profile for a single build. Background refreshes follow the saved profile. Validation reads the engine header and treats unmarked Smart profiles as Concord.
- Concord uses MMDB. Conversion removes Mihomo's geodata-mode, geox-url.geoip and the unsupported global fingerprint while retaining node fingerprints, GeoSite, MMDB, private DNS and references. See [engine compatibility](https://github.com/concord-net/concord/blob/main/docs/compatibility.md).
- Concord lookup checks `--concord`, `CONCORD_BIN`, a compatible FlClashCore and then PATH. The validator parses JSON from `-t -c` and blocks publication for missing engines, malformed reports, node warnings and behavior warnings. Diagnostics omit raw warning text.
- After a client upgrade, run `uv run subconverter rules update --offline` and refresh FlClash. Check Smart groups, AI Stable, the system proxy, providers and connectivity. To disable Smart temporarily, set `smart: false` in `config/full.yaml` and rebuild.
- Before downgrading the client, set `engine: mihomo`, regenerate, refresh and verify that all seven automatic groups use url-test. Keep any temporary recovery copy private.

## Validation and recovery

Structural checks cover duplicate names, ports, authentication, references, cycles, health checks, providers and MATCH. Mihomo validation uses a temporary directory with the same rule snapshots. Lookup checks `--mihomo`, `MIHOMO_BIN` and PATH. If unavailable, only structural checks run. Geodata lookup checks `MIHOMO_HOME`, `.cache/geodata/`, user Mihomo directories and the Mac FlClash directory.

All outputs and caches are staged before publication. On a recoverable write error, earlier replacements are restored in reverse order. Validate after unexpected termination. Keep generated files and caches private.

## Development checks

```sh
uv sync --locked
uv run python -m unittest discover -s tests -v
git diff --cached --stat
git diff --cached --check
.githooks/pre-commit
```

Use synthetic subscriptions, temporary directories and loopback addresses in tests. Inspect staged changes and keep `config/local.yaml`, `output/`, `.cache/` and private documentation out of commits.
