# Architecture and data flow

Run from the project root. Python code lives in `src/subconverter/` and editable policies live in the workspace. PyYAML handles configurations. LAN sharing loads ifaddr for interface discovery and Segno for offline QR generation.

| Module | Responsibility |
|---|---|
| `cli.py` | Parse arguments, select profiles, coordinate validation and acquire the write lock |
| `settings.py`, `models.py` | Separate public policy and private settings and define sources, nodes, groups and profiles |
| `subscription.py`, `protocols/` | Parse YAML, links, Base64 feeds, headers and proxy protocols |
| `groups.py` | Filter proxies, detect duplicates, resolve name collisions and expand groups |
| `rules/` | Build provider references and inline rules, audit snapshots and parse ACL4SSR INI |
| `generator.py` | Apply runtime settings and private overrides and derive profiles from the full output |
| `engines.py` | Detect FlClash versions and adapt Smart and GeoIP settings |
| `validator.py` | Check references and routing and process native engine reports |
| `cache.py`, `storage.py` | Stage responses, replace files atomically and recover from write errors |
| `server.py` | Authenticate HTTP requests, serve on loopback and refresh public rules |
| `share.py` | Share a short-lived phone subscription with its own key, subnet checks and QR code |
| `collector.py` | Aggregate local controller events by day on each device |
| `usage/` | Merge device statistics, check existing rules and optionally request a Codex assessment |
| `usage/agent.py`, `usage/recorder.py` | Manage the Mac login recorder, check the controller process and aggregate events into a private database |
| `flclash.py`, `macos_runtime.py` | Install the login service, deploy the runtime, verify the endpoint and request import |

## An update from start to finish

1. Load private settings and public policy. Process sources by descending priority, preserving file order for ties.
2. Parse each source into proxies. Sum usage headers and take the earliest nonzero expiry. Keep display entries outside routing groups.
3. Apply filters, resolve name collisions, optionally deduplicate connections and build groups. Merge rules in order.
4. Share one base configuration across profiles. A regional build uses the same selection logic on an existing full profile.
5. Stage private files on the destination filesystem. Parse and validate each one before replacing outputs and publishing caches. Restore previous values in reverse order on write errors.

Each file in `output/` is replaced atomically. A power failure can interrupt a multi-file update. Validate after a forced exit. Protect unencrypted caches and profiles like credentials.


## Sharing boundaries

The Mac service uses loopback. The phone service shares only the HTTP handler. It runs in the foreground without changing launchd. It validates a full profile before binding and serves an immutable snapshot to GET or HEAD requests with the correct Host and key. A private session file allows QR redisplay. A lock prevents concurrent sessions. The service stops on expiry or address changes. Temporary keys expire with the session.
