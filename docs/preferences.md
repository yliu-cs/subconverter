# Defaults and profiles

[full.yaml](../config/full.yaml) generates `output/Clash.yaml` with private exceptions, ad blocking and traffic indicators. Set `ads: false` to remove the ad group and its rules and providers.

## Automatic selection

| Group | Method | Interval | Tolerance | While idle |
|---|---|---:|---:|---|
| Auto Select | Smart or url-test | 300 s | 80 ms | On demand |
| Six regions | Smart or url-test | 180 s | 60 ms | On demand |
| AI Stable | fallback | 120 s | n/a | Active |
| AI Services | select | Inherited | Inherited | Keeps selection |

[Group settings](../config/groups.yaml) use www.google.com for general probes and clients3.google.com for AI. Both require HTTPS 204 within five seconds and allow two consecutive failures. A 403 fails the check. Tolerance reduces switching. Probe latency cannot guarantee throughput, account availability or uninterrupted sessions.

AI Services defaults to AI Stable. Its `members_from` field expands Singapore proxies in source order. The client may retain a previous choice. You can select Singapore, Japan, the United States or an individual proxy. Empty regions are skipped. Without Singapore the stable group is omitted from AI choices. Without any of the three regions, AI Services uses REJECT. The stable group never switches countries during an outage.

Concord converts seven url-test groups to Smart by default. Smart uses latency and recent performance for new connections and may retain a route for a site. See [Smart groups](https://github.com/concord-net/concord/blob/main/docs/usage.md#smart-groups). Mihomo uses url-test. Both retain manual selection and ordered AI fallback. Choosing a specific proxy may override automatic selection.

## Proxies and additional profiles

Enter a URL or a mapping with `url`, `label` and `priority`. Higher priority comes first. Labels participate in matching. Duplicate connections keep their aliases by default and colliding names receive numeric suffixes. Enable deduplication in [nodes.yaml](../config/nodes.yaml).

Only full ships by default. Copy its settings to `config/profiles/<name>.yaml` and set a distinct output, region and options. The region must name a group with `region: true`. Regional builds derive from the full profile.

For a repeatable problem isolated to one proxy type, set `auto_exclude_types` in private `config/local.yaml`. For example, `auto_exclude_types: [ss]` leaves Shadowsocks available in Manual Select, the regional groups and AI Stable while excluding it from Auto Select. The default is an empty list. Rebuild with `uv run subconverter rules update --offline` after changing the list. A build fails if the filter would empty Auto Select. Recheck the affected routes after provider or network changes before clearing the filter.

## Proxy names

The built-in public policy matches incoming provider names before replacing non-ASCII labels with English aliases. Aliases use a matched region, a country code from a flag or Global, followed by protocol and sequence number. Existing ASCII names keep their spelling. A source reorder can change numbered aliases. Check manually pinned routes after a refresh. Connection parameters, credentials and DNS names are never translated.
