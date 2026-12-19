# Defaults and profiles

[full.yaml](../config/full.yaml) generates `output/Clash.yaml` with private exceptions, ad blocking and traffic indicators. Set `ads: false` to remove the ad group and its rules and providers.

## Automatic selection

| Group | Method | Interval | Tolerance | While idle |
|---|---|---:|---:|---|
| Auto Select | url-test | 300 s | 80 ms | On demand |
| Six regions | url-test | 180 s | 60 ms | On demand |
| AI Stable | fallback | 120 s | n/a | Active |
| AI Services | select | Inherited | Inherited | Keeps selection |

[Groups](../config/groups.yaml) use HTTPS 204 checks with a five-second timeout and a failure threshold of three. Tolerance reduces unnecessary switches. Latency cannot guarantee throughput or session continuity.

AI Services defaults to AI Stable. Its `members_from` field expands Singapore proxies in source order. The client may retain a previous choice. You can select Singapore, Japan, the United States or an individual proxy. Empty regions are skipped. Without Singapore the stable group is omitted from AI choices. Without any of the three regions, AI Services uses REJECT. The stable group never switches countries during an outage.

## Proxies and additional profiles

Enter a URL or a mapping with `url`, `label` and `priority`. Higher priority comes first. Labels participate in matching. Duplicate connections keep their aliases by default and colliding names receive numeric suffixes. Enable deduplication in [nodes.yaml](../config/nodes.yaml).

Only full ships by default. Copy its settings to `config/profiles/<name>.yaml` and set a distinct output, region and options. The region must name a group with `region: true`. Regional builds derive from the full profile.
