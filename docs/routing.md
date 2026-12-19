# Routing priority

Mihomo evaluates rules in file order.

1. Exact `direct_domains` from `local.yaml` take priority.
2. Private `rules` in `local.yaml` follow in order.
3. `custom.yaml` prioritizes public exceptions such as academic and video services.
4. Fetch and merge `sources` from `rules.yaml` in order.
5. The `final` section in `rules.yaml` handles domestic traffic before MATCH.

Exact duplicates keep the first entry. Conflicting targets are reported in their original order.

Regional profiles remove other regions and invalid members and redirect affected routes to the selected region.

## Private DNS

Both `direct_domains` and `system_dns` use system DNS and bypass fake IP and sniffing. Only `direct_domains` forces direct routing.
