# Maintenance

## Upgrading to 0.8.0

The full profile now uses `output/Clash.yaml`. Update private rule targets and regional profile names to match [groups.yaml](../config/groups.yaml). Keep the conditions and rule order intact. If all source responses are cached, use `uv run subconverter generate full --offline` to rebuild without contacting providers. Otherwise start with a full update in an authorized window.

Validate the new file before removing an older output. Run `uv run subconverter flclash connect` again on a Mac with an existing login service, preserving the refresh interval. The service key remains in its private runtime directory. Refresh the subscription on each client. Saved selections depend on names, so check AI Services and any manual proxy choices.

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

## Optional usage analysis

[Scheduled statistics and assessment](usage.md) are off by default. When enabled, the service checks for due work after each public refresh attempt. A separate login job handles `--record-mac`. Repeat the full enable command to reload the recorder after deployment. Run `uv run subconverter usage disable` before moving the project. Stop foreground recorders separately.

## LAN sharing

Use an interactive terminal on trusted Wi-Fi and the QR scanner inside FlClash. The Mac loopback URL works only on the Mac.

Double-click `Phone Subscription.app` in Finder to open Ghostty and display the code. Keep the app in the project root and create a Finder alias if desired. The commands below work without Ghostty.

| Action | Command |
|---|---|
| Issue a temporary code | `uv run subconverter share` |
| Pair once or reuse the phone key | `uv run subconverter share --reuse` |
| Show the current QR code in another terminal without extending the session | `uv run subconverter share --qr` |
| Share for three minutes | `uv run subconverter share --ttl 180` |
| Choose the local interface and port | `uv run subconverter share --reuse --host <private-ipv4> --port 17892` |

- Update the profile before sharing. Each session serves a fixed, validated snapshot of the full output. Concord also checks Android compatibility with `--android`. Restart sharing after rebuilding.
- Port 17891 is the default. Sessions last 1 to 3600 seconds. Use a private Wi-Fi or Ethernet IPv4 address on the phone's subnet. Never forward the port to the internet. This service runs independently of the Mac loopback service and FlClash LAN proxy settings.
- The launcher runs `share --reuse`. The first session saves a random key in `.cache/share.key` with mode 0600. Start each session manually. Remove the key after stopping to rotate it and scan again. Changes to the Mac address or port also require a new scan. A DHCP reservation helps keep the address stable.
- QR codes contain credentials. Use a private screen, protect terminal history and avoid public networks. HTTP is unencrypted. Consider disabling automatic refresh for this phone subscription.
- If the phone browser can reach the Mac but the scanner times out, pause the phone proxy briefly and retry. Check subnet isolation and local network or firewall permissions for the terminal and Python. Keep the system firewall enabled.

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


The pre-commit hook checks staged content against local private values and common credential formats. Run `uv run python .githooks/check_staged.py --all` to inspect the entire index. Public files and filenames use English ASCII. Regional patterns use numeric Unicode escapes to recognize provider labels. CI runs the index check, scans reachable history with Gitleaks and tests isolated fixtures on Python 3.9 and 3.12. CI has no private subscription settings or client traffic data.
