# Changelog

## 0.8.2

- Route dedicated Antigravity and Gemini Code Assist endpoints through AI Services. Limit shared API overrides to the Antigravity CLI process.
- Correct a shared Google resource route without replacing the existing Google China list.
- Record categorized dial and transport errors alongside the original daily counters. Include low-frequency failures and show all affected rule sources.
- Add local-only Antigravity CLI error imports, an offline usage errors command and bounded retries when reloading the Mac recorder.

## 0.8.1

- Route Gemini through AI Services. Add exact shared Google asset and update routes and regression checks for GitHub dependencies.
- Support a private `auto_exclude_types` list for Auto Select while retaining manual, regional and ordered AI membership.
- Recognize unqualified Direct Access dial failures. Report local failure totals by rule source and flag high failure counts even when the suggested route already matches policy.

## 0.8.0

- Standardized the project, CLI, routing groups, documentation and macOS launcher on English. The full profile now uses `output/Clash.yaml`.
- Added English display aliases for non-ASCII provider names while retaining regional matching and ordered fallback.
- Added installation and migration instructions, an architecture diagram, the MIT license and private reporting guidance.
- Added GitHub Actions tests, full-index checks and a Gitleaks history scan. Extended local checks for usage exports and private settings.

## 0.7.1

- Added a Mac login recorder with automatic controller reconnection. Enable it with `usage enable --record-mac`.
- Added connection status and daily counts to `usage status`. Prioritize live events over snapshots and logs to avoid double counting.
- Copy public rule snapshots during deployment for offline assessment on the first cycle.

## 0.7.0

- Added opt-in Mac and Android statistics with daily aggregation and deduplicated imports.
- Added periodic assessments with optional Codex CLI analysis of anonymized statistics. Failed assessments preserve the last result. Suggestions never change published rules.
- Added an offline demo and commit checks for usage exports.
- Replaced the phone sharing script with a macOS launcher that opens Ghostty directly.

## 0.6.0

- Added LAN QR subscriptions for Android FlClash. Share for ten minutes by default, redisplay the code or reuse a separate phone key.
- Added a macOS shortcut to serve a validated full profile to the local subnet independently of Mac subscription refreshes.

## 0.5.1

- Replaced probes that returned 403. Kept the HTTPS 204 requirement and set the failure threshold to two.
- Added parallel `update --nodes-only` with cached public rules, one retry for transient errors and safe handling of expired authorization.
- Limited scheduled updates to public rules. Excluded upstream subscription URLs from deployed copies while keeping manual publication in sync.

## 0.5.0

- Added automatic and explicit selection of Mihomo or Concord. Record the target in the profile header and keep one subscription URL.
- Enabled Smart for Concord automatic and regional groups. Kept ordered AI fallback and separate HTTPS 204 probes.
- Added native Concord validation and blocked publication on warnings that affect behavior. Retained Mihomo previews, MRS decoding and support for older clients.
- Added support for both validators in the macOS service.

## 0.4.1

- Added macOS `flclash connect`, `status` and `disconnect` for login startup, profile sync, import and download checks.

## 0.4.0

- Adopted HTTP providers, MRS, GeoSite and GeoIP alongside priority rules and selected inline entries. Added audits, diffs, static lookups and critical domain checks.
- Enabled latency selection with tolerance for general and regional groups. Added ordered fallback for AI services.
- Moved policies, output and caches to `config/`, `output/` and `.cache/`. Retired persistent backups and rollback. Kept write failure recovery.
- Added an optional loopback subscription service, periodic refreshes and policy updates using existing nodes.

## 0.3.0

- Switched to one full profile by default. Retired the built-in Singapore profile and SG-only flags. Kept the Singapore group and custom profiles.
- Added separate AI routing with Singapore selected by default and manual region or proxy selection. The full profile still controls ad blocking through `ads`.

## 0.2.0

- Split parsing, conversion, grouping, routing, generation, validation and storage into modules. Added the `subconverter` CLI and retained the original entry point.
- Moved public policies to YAML. Kept existing private input and output paths. Disabled ad blocking in the default Singapore profile.
- Added source labels and priorities, optional deduplication, rule conflict reporting and INI health check support.
- Added offline caches, batch validation, write locks, backups and rollback. Kept the current profile on source failure.

## 0.1.0

- Introduced subscription merging, route generation, private inputs and local commit checks.
