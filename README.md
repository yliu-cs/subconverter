# SubConverter

Combine subscriptions and apply ACL4SSR policies from `rules.ini` to build Mihomo profiles.

## First use

Install dependencies and enable local commit checks at the repository root.

```sh
uv sync --locked
git config --local core.hooksPath .githooks
(umask 077 && cp -n configs/local.example.yaml configs/local.yaml)
```

Edit `configs/local.yaml` to set private subscriptions, domain exceptions and policies.

| Private setting | Purpose |
| --- | --- |
| `subscriptions` | Subscription URLs. Explicit command-line sources take precedence |
| `direct_domains` | Exact direct routes with system DNS and sniffing exceptions |
| `system_dns` | Override resolution and sniffing while retaining normal routing |
| `rules` | Full routing rules after exact direct routes and before public policies |

## Building profiles

```sh
uv run python main.py -o Clash.yaml
uv run python main.py --sg-only -o Clash_SG.yaml
```

Bare filenames resolve under `config/`. Full generation fetches subscriptions and remote rules. Individual sources can fail with a warning. Check subscription and proxy counts. The generator stops if no proxies remain.

Singapore mode extracts Singapore proxies from the local full profile, retains common policy groups and redirects routes to the selected region.

## Tests and commits

```sh
uv run python -m unittest discover -s tests -v
git diff --cached --stat
```

Commit only code, public rules, credential-free examples and tests. Avoid exposing real links in shell history or logs.
