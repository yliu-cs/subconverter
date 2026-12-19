# Device statistics and routing assessment

Off by default. The Mac can aggregate daily totals and assess seven days of data without a web interface. Assessments only suggest changes. Public rule updates run independently.

## Try a simulation first

```sh
uv run subconverter usage demo
```

The demo creates synthetic direct failures, proxy successes and frequent fallback events in a temporary directory. It cleans up automatically without reading history, calling a model, installing services or changing profiles. Tests simulate model responses.

## Coverage

| Source | Observations | Limits |
|---|---|---|
| Mac FlClash [usage database](https://github.com/concord-net/FlClash/blob/v0.9.6/lib/database/usage.dart) | Daily direct and proxied bytes per host | Low-volume hosts can be merged. Bytes cannot measure connection counts |
| [Recorder](../src/subconverter/collector.py) on Mac or Android | TCP and UDP route events, dial failures, rejections and fallback counts | Only recognizable events while running |
| Exported FlClash logs | Retained [route events](https://github.com/concord-net/FlClash/blob/v0.9.6/lib/common/log_payload.dart) | Limited by the rolling log buffer |

**One connection can carry many requests.** Traffic outside FlClash, individual HTTP requests, 403 responses and events during downtime may be invisible. The recorder does not decrypt HTTPS or retain URL paths, parameters, bodies, source addresses, app names, proxy names or raw logs. It filters common internal suffixes, nonpublic IPs and long identifiers. Remaining domains and IP addresses are sensitive.

## Enabling assessments

The following steps use real data. Stop at the demo for a simulation.

1. Prepare a private inbox on the Mac outside the repository, Documents and Desktop. Ensure the login service can access it and find the signed-in Codex CLI if needed.
2. Deploy the login service from the project root, then enable statistics. Connecting updates the runtime, verifies the profile and can open the client for import.

```sh
mkdir -p -m 700 "$HOME/.subconverter-inbox"
uv run subconverter flclash connect --refresh-hours 12
uv run subconverter usage enable --days 7 --codex --inbox "$HOME/.subconverter-inbox"
```

`enable` stores the options and start date. The login service checks after public refresh attempts every 1 to 24 hours. It reads up to 30 days of local traffic totals once a day and checks snapshots each cycle. The first assessment runs after the chosen window of 1 to 30 days. Sleep can delay it. Without `--codex` or without candidates, no model request is made.

## Recording connection counts

Enable the local FlClash controller only on `127.0.0.1`, with a separate strong key and cross-origin access disabled. The recorder prompts for the key and keeps it in memory. The default port is 9090. Leave the recorder running. Ctrl+C saves pending data and stops the process.

**Mac** Run in a second terminal at the project root.

```sh
uv run python -m subconverter.collector record --export "$HOME/.subconverter-inbox/mac.json"
```

**Android** Copy `src/subconverter/collector.py` to the Termux home directory. The script needs only the Python standard library. Keep the repository and subscriptions on the Mac.

```sh
pkg install python
mkdir -p -m 700 "$HOME/traffic"
python collector.py record --export "$HOME/traffic/android.json" --interval 900
```

Transfer `android.json` to the Mac inbox manually or through private file sync. The sync tool must be able to read the selected phone directory. The project sets up no transport. QR sharing never receives browsing data. Android can suspend recording. The first flush exports a snapshot and later changes are exported about every 15 minutes by default. After stopping, run `python collector.py export "$HOME/traffic/android.json"` to export again.

Repeated snapshots use the highest count per device, day, host and counter. Run one recorder per device. Resetting the database can reduce same-day counts. Missing phone data does not block analysis. Connection snapshots still work if the Mac traffic database is unavailable.

## Decisions and privacy

- Inspect explicit domain rules and cached providers offline. GeoIP, GeoSite, processes and dynamic resolution may change the actual route. Treat static fallback as a clue. Avoid rerouting public IPs, manual overrides, private exceptions, critical domains and rejected traffic.
- Consider changing a route only after at least three dial failures across two days on one device, at least as many failures as successes on that path and at least five successes on the alternative with failures at most one quarter of its successes. Investigate conflicting devices first. Traffic volume or frequent fallback alone cannot justify a change.
- `--codex` runs the signed-in Codex CLI read-only in a temporary directory and may consume account quota. Only temporary IDs, device categories, numeric statistics and fixed labels are submitted. At most two batches of 40 prioritized cases are submitted per run. Other cases stay local for investigation. Unknown, missing or duplicate IDs and contradictory changes are rejected. A failed assessment preserves the previous result for retry.
- Mac data lives under `~/Library/Application Support/SubConverter/Usage/<project-id>/`. The files `usage.sqlite`, `result.json` and `private-index.json` hold daily totals, anonymized decisions and the private ID mapping respectively. The CLI shows aggregate results. Nothing is posted to Git or chat or applied to the subscription.
- Recorder databases live at `~/.subconverter-events/daily.sqlite` on each device. Processing removes daily records older than 30 days. Disabling retains the latest results, private mappings and exports. Keep all files private.

## Status, shutdown and manual operations

```sh
uv run subconverter usage status
uv run subconverter usage disable
```

`disable` stops scheduled statistics and analysis. Stop each independent recorder with Ctrl+C and disable the controller and sync if desired.

| Command after `uv run subconverter usage` | Behavior |
|---|---|
| `sync` | Read Mac traffic totals now |
| `import --device android <file>` | Merge a JSON snapshot or exported info-level log. Use mac for Mac data |
| `analyze --days 7` | Assess local data and cached rules once. Add `--codex` for model assessment |
| `tick` | Check due work only when enabled |

Repeated imports of the same log count once. Prefer live events over snapshots and snapshots over logs for each device, date and host. Prefer aggregated JSON to raw logs that may contain personal data.
