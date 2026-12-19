# Defaults and profiles

The default full profile writes `config/Clash.yaml` and keeps ad blocking, usage indicators and private exceptions.

AI Services is an independent select group. It lists available Singapore, Japan and United States regions in order, followed by their proxies.

Membership is determined at generation time. Health checks operate within regions. Empty regions are skipped and no eligible AI proxy results in REJECT.

Automatic and regional groups use fallback in source order every 120 seconds with lazy checks disabled. Switch to url-test with tolerance or load-balance per group as needed.

Keep connection aliases by default. Enable connection deduplication in `nodes.yaml`.

## Adding a region

Copy `configs/profiles/full.yaml` to a new profile. Choose a unique output, a defined region and the desired switches.

Regional builds can retain only usage and ad rules present in the source. Rebuild full or all profiles after changing subscriptions, groups or rules.
