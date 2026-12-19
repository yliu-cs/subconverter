# Defaults and profiles

| Profile | Full | Singapore |
|---|---|---|
| Output | `config/Clash.yaml` | `config/Clash_SG.yaml` |
| Proxies | All filtered proxies | Singapore members from full |
| Ad blocking | Enabled | Group and matching rules removed |
| Usage | When reported | Hidden |
| Internal exceptions | Private settings | Inherited from full |

Automatic and regional groups use fallback in source order every 120 seconds with lazy checks disabled. Switch to url-test with tolerance or load-balance per group as needed.

Keep connection aliases by default. Enable connection deduplication in `nodes.yaml`.

## Adding a region

Copy `configs/profiles/singapore.yaml` to a new file. The filename stem becomes the profile name. Assign a unique output and a defined regional group.

Regional builds can retain only usage and ad rules present in the source. Rebuild full or all profiles after changing subscriptions, groups or rules.
