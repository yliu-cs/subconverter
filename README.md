# SubConverter

[![Checks](https://github.com/yliu-cs/subconverter/actions/workflows/checks.yml/badge.svg)](https://github.com/yliu-cs/subconverter/actions/workflows/checks.yml) [MIT license](LICENSE)

SubConverter merges proxy subscriptions into one validated FlClash profile for Mihomo or Concord. Refresh public routing rules while your private subscriptions are closed, and keep the same local subscription URL across updates.

- Choose general traffic routes with Concord Smart or Mihomo latency tests.
- Keep AI traffic on an ordered Singapore fallback group or select a specific proxy.
- Preview rule changes offline and check critical domains before publishing.
- Serve a private Mac subscription or share a temporary Android QR code.

## How it works

```mermaid
flowchart LR
    A[Private subscriptions] -->|Manual fetch| B[Local proxy cache]
    B --> D[Profile builder]
    C[Public rules and local overrides] --> D
    D --> E{Validate}
    E -->|Pass| F[output/Clash.yaml]
    E -->|Fail| G[Keep the previous profile]
    F --> H[Mac loopback service]
    F --> I[Temporary LAN QR code]
```

## Getting started

Use macOS or Linux with Python 3.9+, [uv](https://docs.astral.sh/uv/) and `flock`. Run project commands from the repository root. Install Mihomo on PATH or set `MIHOMO_BIN` for native validation.

```sh
git clone https://github.com/yliu-cs/subconverter.git
cd subconverter
uv sync --locked
git config --local core.hooksPath .githooks
(umask 077 && cp -n config/local.example.yaml config/local.yaml)
```

Edit the ignored `config/local.yaml` and replace the example URL with your own. Open the provider access window before the first build.

```yaml
subscriptions:
  - url: https://source.invalid/example
    label: Example
    priority: 10
direct_domains: []
system_dns: []
rules: []
```

**Check [listener settings](config/clash.yaml) before use.** The generated proxy allows LAN access by default. Set `allow-lan: false` if other devices should not use the proxy. QR sharing operates independently. Keep private URLs, generated profiles, logs and keys out of public issues and commits.

```sh
uv run subconverter update
uv run subconverter validate
uv run subconverter status
```

The validated result is `output/Clash.yaml`. Import it in rule mode or use [FlClash integration](#using-flclash). With an existing workspace, review the [upgrade steps](docs/maintenance.md#upgrading-to-080) before rebuilding.

## Time-limited subscriptions

Open the provider access window before fetching. With a complete rule cache, run `uv run subconverter update --nodes-only` within five minutes. Parallel requests preserve source priority. If any request fails, the current profile and cache remain intact. Use `uv run subconverter rules update --offline` to adjust routing or probes locally.

## Choosing an engine

With `engine: auto` in [full.yaml](config/full.yaml), the generator selects Concord for FlClash 0.9.6 or later at `/Applications/FlClash.app` with an executable FlClashCore. Otherwise it selects Mihomo. Set `concord` or `mihomo` to override detection. Set `smart: false` for url-test on Concord. Both engines keep the AI Stable group.

With a full profile and cached rules, preview both engines offline without changing the published subscription.

```sh
uv run subconverter rules update --offline --engine mihomo -o preview-mihomo.yaml
uv run subconverter rules update --offline --engine concord -o preview-concord.yaml
uv run subconverter validate output/preview-concord.yaml
```

Validation follows the engine marker in the file header. Use `CONCORD_BIN` or `--concord` for a standalone Concord validator. Concord profiles require native validation. Mihomo decodes MRS. Without it, compatible MetaCubeX sources use text. See [maintenance](docs/maintenance.md).

## Using FlClash

Load `output/Clash.yaml` in rule mode. The client needs access to remote rules and geodata on first use. Select AI Stable under AI Services to follow the Singapore proxies in source order, or choose a region or proxy manually.

### macOS integration

Run these commands after building the full profile. Confirm the initial import of `SubConverter.yaml` in FlClash and select the subscription. Existing profiles remain available.

```sh
uv run subconverter flclash connect
uv run subconverter flclash status
```

The login service serves the profile on loopback using a random key. Every 12 hours it refreshes public rules with existing proxies. It never contacts private providers. Full publications sync automatically. Refresh the subscription in FlClash to apply changes immediately. Use `connect --refresh-hours 0` to serve only published files.

Run `uv run subconverter flclash disconnect` to stop the service and remove its login item and runtime copy. Client profiles remain intact. Run `uv run subconverter flclash connect --reimport` to reopen the import dialog.

### Foreground service

You can also start a foreground server and add its link manually.

```sh
uv run subconverter serve --refresh-hours 12
```

The service listens on loopback. On macOS, copy the link from another terminal with `pbcopy < .cache/subscription.url`. Keep it private. The imported profile still works while the server is stopped. Restart the service for updates. See [maintenance](docs/maintenance.md).

## Android QR subscription

1. Connect your phone and Mac to the same trusted Wi-Fi network. Generate a full profile first.
2. Open [Phone Subscription.app](./Phone%20Subscription.app) on the Mac to show the QR code in Ghostty. Alternatively, run `uv run subconverter share --reuse` from the project root. Leave the terminal open.
3. In Android FlClash, choose Profiles > + > QR code, scan the code and select SubConverter. Use FlClash 0.9.6 or a compatible build for Smart groups.
4. **For later updates**, rebuild the profile and reopen the launcher. Refresh the saved subscription on the phone if the Mac address and port have stayed the same.

Sharing stops after ten minutes or when you press Ctrl+C. For a fresh key each time, run `uv run subconverter share`. Run `uv run subconverter share --qr` in another terminal to show the active code again. Neither command fetches subscriptions.

Only the local subnet can connect. HTTP transfers the secret link and profile in cleartext. Avoid public Wi-Fi and screenshots. The downloaded profile remains usable after sharing ends. Start another session to refresh it. See [LAN sharing](docs/maintenance.md#lan-sharing).

## Periodic routing assessments

Off by default. Try `uv run subconverter usage demo` with simulated data. Once enabled, the Mac aggregates daily statistics and assesses the last seven days by default. With `--codex`, Codex CLI receives temporary case IDs and anonymized statistics. Assessments never modify routing.

Use `uv run subconverter usage enable --record-mac --codex` after deploying the service, enabling the local controller and disabling cross-origin access. Check daily counts with `usage status`. Stop recording and assessment with `usage disable`. Phone setup is separate. See [usage analysis](docs/usage.md).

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
| `validate [profile or file]` | Check structure and run the target validator |
| `status` | Inspect proxies, caches, traffic and output offline |
| `usage status` | Check scheduling and the latest assessment |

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

## Contributing

Use synthetic data for tests. Review the [development checks](docs/maintenance.md#development-checks) before opening a pull request. The [security policy](SECURITY.md) explains how to report a problem privately.

## License

The project code is available under the [MIT License](LICENSE). External rules, geodata, proxy subscriptions, clients and engines remain subject to their respective providers' terms.
