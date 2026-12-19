# Routing priority

Mihomo evaluates rules in file order.

1. Exact `direct_domains` from `local.yaml` take priority.
2. Private `rules` in `local.yaml` follow in order.
3. `custom.yaml` prioritizes AI domains, then academic and video services.
4. Fetch and merge `sources` from `rules.yaml` in order.
5. The `final` section in `rules.yaml` handles domestic traffic before MATCH.

Exact duplicates keep the first entry. Conflicting targets are reported in their original order.

Regional profiles remove other regions and invalid members and redirect affected routes to the selected region.

## AI Services

AI Services covers chatgpt.com, openai.com, oaistatic.com, oaiusercontent.com, oaistatsig.com and related subdomains. Shared third-party domains keep their normal routes.

Edit AI regions in `groups.yaml`. Enable `expand_regions` to list available regions and their individual proxies.

## Private DNS

Both `direct_domains` and `system_dns` use system DNS and bypass fake IP and sniffing. Only `direct_domains` forces direct routing.
