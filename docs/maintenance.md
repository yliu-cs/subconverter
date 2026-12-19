# Maintenance

## Updating time-limited sources

Check the rule cache with `uv run subconverter status`. Open the providers and run `uv run subconverter update --nodes-only` within five minutes. Use `uv run subconverter update` for the initial cache. The client fetches up to four unique sources in parallel, applies them in priority order and retries temporary errors once. It skips retries for HTTP 401, 403 and 404. Errors identify sources by number only.

Existing profiles retain proxies from removed sources until you rebuild from updated subscriptions. The local FlClash endpoint serves validated output and needs no upstream access window.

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

The service and the foreground server share `127.0.0.1:17890`. Run only one at a time. The service uses a private per-project directory under `~/Library/Application Support/SubConverter/` to avoid background access to Desktop and Documents. It stores policy overrides, the profile, code and validation resources without private source URLs. Keep the service key and client logs private.

Publishing a full profile syncs its policy and output. Previews stay in the workspace. By default, the first public rule refresh runs after 12 hours and repeats at that interval. The service retains valid output on failure and never writes back to the repository. Redeploy after code changes. Disconnect before moving the project. Client refresh intervals are independent.

Run `uv run subconverter flclash status` to check the login item and served digest. A download does not prove the profile is selected. Run `uv run subconverter flclash disconnect` to remove the job and runtime copy while retaining the client and project files.

## Foreground subscription server

```sh
uv run subconverter serve --refresh-hours 12
```

Copy the link with `pbcopy < .cache/subscription.url` from a second terminal on macOS. Only requests with the random key can reach the profile. Change the loopback port with `--port`. To rotate the key, stop the server, remove the link file, restart and update the client.

By default `serve` only serves the profile. With a refresh interval, the first public rule update runs after one interval. Failed updates keep the previous output. Press Ctrl+C to stop. This command installs no login item.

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
