# Routing and sources

Rules match from top to bottom. Choose a target group and check earlier matches before changing a rule.

1. Exact `direct_domains` in `config/local.yaml` take precedence, followed by private `rules`.
2. GEOSITE and GEOIP cover private networks. [custom.yaml](../config/custom.yaml) prioritizes AI, academic and selected video services.
3. [rules.yaml](../config/rules.yaml) loads LAN exceptions, allowlists, ads, specific services, media and proxy lists in order.
4. Domestic supplements and download exceptions precede GEOSITE cn, GEOIP CN and the only MATCH.

## Sources

- MetaCubeX supplies MRS sets for GitHub, Telegram domains and IPs, YouTube, Microsoft China and Apple China. Mihomo decodes these with `convert-ruleset` for auditing. Without Mihomo the generator uses text equivalents.
- The ACL4SSR ProxyGFWlist variants overlap but provide complementary coverage. Keep the extra conditions from the original Apple and Microsoft lists. GeoIP covers most domestic IP ranges.
- ChinaMedia, ProxyMedia and Download contain mixed rules. The generator skips URL-REGEX, SUB-RULE and USER-AGENT, inlines supported rules, removes exact duplicates and preserves the first match on conflict.
- Remote sets refresh on their configured `interval`, daily by default. Client downloads may be newer than the audited snapshot. Check provider availability on first import. The client updates geodata separately.

## Critical domains

AI routing covers chatgpt.com, openai.com, oaistatic.com, oaiusercontent.com, oaistatsig.com and their subdomains, plus the exact host cdn.openaimerge.com. Shared third-party services follow ordinary routing. Exact internal domains use system DNS and bypass fake IP and sniffing. `system_dns` changes only resolution and sniffing.

[checks.yaml](../config/checks.yaml) records the expected first match for critical domains. Private overrides are reported separately. Test matching and neighboring domains when adding public rules. Keep private domains out of this file.

`route` matches explicit domains, keywords, wildcards, CIDRs and private IPs against the published snapshot offline. Live DNS, processes and geodata can change the result, especially for MATCH. Diffs expand cached sets and count each GeoSite or GeoIP as one condition. Competing targets can be intentional.

See [Mihomo providers](https://wiki.metacubex.one/config/rule-providers/), [routing rules](https://wiki.metacubex.one/config/rules/), [MetaCubeX](https://github.com/MetaCubeX/meta-rules-dat) and [ACL4SSR](https://github.com/ACL4SSR/ACL4SSR).
