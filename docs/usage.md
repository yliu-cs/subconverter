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

## Login recording and assessment on macOS

The following steps use real data. Stop at the demo for a simulation.

1. Enable login startup, automatic connection and traffic statistics in FlClash. Bind the controller to `127.0.0.1:9090` with a random key of at least 16 printable ASCII characters and disable cross-origin access. The recorder supports FlClash 0.9.6 at `/Applications/FlClash.app`.
2. Deploy the service from the project root before enabling recording. For model assessment the login service must find a signed-in Codex CLI on PATH.

```sh
uv run subconverter flclash connect --refresh-hours 12
uv run subconverter usage enable --record-mac --days 7 --codex
uv run subconverter usage tick
uv run subconverter usage status
```

`--record-mac` installs and starts the user job `local.subconverter.usage`. It reads the controller key from local FlClash preferences and checks the connected process before authentication. It never copies the key into the project, job or statistics. It reconnects after disconnection and waits for a key change after rejected authentication. It saves daily totals about every five seconds and skips `mac.json` imports from the inbox.

The service checks for due work after each public rule refresh attempt, every 1 to 24 hours. The first daily run reads Mac traffic totals for up to 30 days. Each cycle checks snapshots. Assessment starts on the next cycle after the chosen number of days and repeats over the last 1 to 30 days. Sleep and shutdown can delay it. Without `--codex` the assessment stays local. No candidates means no model request.

Running `enable` replaces the previous options. Omitting `--record-mac` removes an existing background recorder. For snapshot imports, create a private directory with `mkdir -p -m 700 "$HOME/.subconverter-inbox"` and add `--inbox "$HOME/.subconverter-inbox"`. Avoid the repository, Documents and Desktop.

## Optional foreground and Android recording

Enable the local FlClash controller only on `127.0.0.1`, with a separate strong key and cross-origin access disabled. The recorder prompts for the key and keeps it in memory. The default port is 9090. Leave the recorder running. Ctrl+C saves pending data and stops the process.

**Mac** Run in a separate terminal at the project root only if the background recorder is disabled.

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

The local report groups dial failures by the first matching rule source in the current snapshot. This count includes protected destinations even when they cannot produce a routing suggestion. All failure buckets appear in the command output. Source names stay local. The snapshot describes current policy and cannot reconstruct historical selections or GeoIP results. Even a single failure can prompt investigation. It cannot trigger a suggested route change on its own.

### Detailed errors and application logs

Run `uv run subconverter usage errors --days 30` to count failures across the retained window, including addresses with just one or two failures. This local report does not call a model, change the schedule or replace the last assessment. Counts can include errors from your own connectivity tests.

The Mac recorder records a category when the controller supplies an explicit dial or transport error. The new table supplements the existing daily counters. Old dial totals remain intact and have no recoverable cause if the original log is unavailable. The recorder cannot see inside an encrypted stream. A connection can fail after the core reports its route.

To include local Antigravity CLI diagnostics, add `--antigravity` when enabling the schedule. Repeat the other desired flags, including `--record-mac`, `--codex` and any custom inbox. Run `uv run subconverter usage tick` for an immediate import. Omit `--antigravity` when re-enabling to stop future imports.

The importer scans regular user-owned logs up to 32 MiB each under `~/.gemini/antigravity-cli/log/` during scheduled checks. It skips symlinks and deduplicates repeated lines. It recognizes timestamped CLI network reports, including RPC and stream failures. It retains daily categories, counts, an optional allowlisted API hostname and a digest for deduplication. Messages, prompts, credentials and query strings are never copied into the database. Application diagnostics stay local and never enter the Codex request. Several log layers can report the same failure. Do not add report counts to connection totals or interpret them as unique failed requests. Missing logs, unrecognized formats and errors visible only on a terminal cannot be recovered.

When a failed dial names only the built-in Direct Access selector, the recorder assumes its default direct path. An explicit leaf overrides that assumption. Manual selector overrides can make unqualified failures ambiguous. Older recorder versions counted these unqualified failures as proxy errors. Historic records are left unchanged.

- Inspect explicit domain rules and cached providers offline. GeoIP, GeoSite, processes and dynamic resolution may change the actual route. Treat static fallback as a clue. Avoid rerouting public IPs, manual overrides, private exceptions, critical domains and rejected traffic.
- Consider changing a route only after at least three dial failures across two days on one device, at least as many failures as successes on that path and at least five successes on the alternative with failures at most one quarter of its successes. Investigate conflicting devices first. Traffic volume or frequent fallback alone cannot justify a change.
- `--codex` runs the signed-in Codex CLI read-only in a temporary directory and may consume account quota. Only temporary IDs, device categories, numeric statistics and fixed labels are submitted. At most two batches of 40 prioritized cases are submitted per run. Other cases stay local for investigation. Unknown, missing or duplicate IDs and contradictory changes are rejected. A failed assessment preserves the previous result for retry.
- Mac data lives under `~/Library/Application Support/SubConverter/Usage/<project-id>/`. The files `usage.sqlite`, `result.json` and `private-index.json` hold daily totals, anonymized decisions and the private ID mapping respectively. The CLI shows aggregate results. Nothing is posted to Git or chat or applied to the subscription.
- Foreground databases live at `~/.subconverter-events/daily.sqlite` on each device. Processing removes daily records older than 30 days. The latest assessment, ID mapping and manual exports are separate and survive disabling. Keep these files and logs private.

## Status, shutdown and manual operations

```sh
uv run subconverter usage status
uv run subconverter usage disable
```

`disable` removes the background Mac recorder and stops scheduled statistics and assessment. The subscription service and existing statistics remain. Control automatic connections and the external controller in FlClash. Stop foreground recorders with Ctrl+C.

| Command after `uv run subconverter usage` | Behavior |
|---|---|
| `sync` | Read Mac traffic totals now |
| `import --device android <file>` | Merge a JSON snapshot or exported info-level log. Use mac for Mac data |
| `analyze --days 7` | Assess local data and cached rules once. Add `--codex` for model assessment |
| `tick` | Check due work only when enabled |

Repeated imports of the same log count once. Prefer live events over snapshots and snapshots over logs for each device, date and host. Prefer aggregated JSON to raw logs that may contain personal data.
