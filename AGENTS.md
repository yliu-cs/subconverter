# Project maintenance

Work from the repository root. Start in `src/subconverter/cli.py`. Keep `main.py` for compatibility. Read the [preferences](docs/preferences.md), [routing order](docs/routing.md) and [maintenance guide](docs/maintenance.md) before editing.

- Keep personal input in the untracked `config/local.yaml`. Report only redacted totals. Keep subscriptions, internal domains, credentials and private service links out of Git. Test with temporary directories and synthetic subscriptions.
- Generate only `output/Clash.yaml` by default. Preserve exact direct routes, system DNS, independent AI routing and Singapore source order for AI Stable. Choose ordinary proxies by latency and tolerance.
- Edit YAML in `config/` and use the generator. Check `rules diff` and `config/checks.yaml` before policy changes. Use `uv run subconverter rules update` for rules only. Fetch real subscriptions only to refresh nodes.
- Check proxy counts, references, order and DNS before publishing. Preserve valid profiles and caches on failure. Avoid persistent backups. Start background services and refresh jobs only on request.
- Run `uv run python -m unittest discover -s tests -v`. If a full profile exists, run `uv run subconverter validate`.
- Inspect the staged file list, run `git diff --cached --check` and run `.githooks/pre-commit` before committing. Update the documentation and changelog for public changes.
