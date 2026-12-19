# Project maintenance

Work from the repository root. Start in `src/subconverter/cli.py`. Keep `main.py` for compatibility. Read the [preferences](docs/preferences.md), [routing order](docs/routing.md) and [maintenance guide](docs/maintenance.md) before editing.

- Keep personal input in the untracked `config/local.yaml`. Report only redacted totals. Keep subscriptions, internal domains, credentials and private service links out of Git. Test with temporary directories and synthetic subscriptions.
- Generate only `output/Clash.yaml` by default. Preserve exact direct routes, system DNS and separate AI routing. Keep Singapore source order in AI Stable. Use Smart for Concord and url-test for Mihomo. Preview and validate each engine before switching.
- Edit policy in `config/` and regenerate. Check `rules diff` and `config/checks.yaml` before changing routes. Use `uv run subconverter rules update` for policy changes. Only fetch real subscriptions when the user confirms the five-minute window is open. Prefer `uv run subconverter update --nodes-only` with a complete rule cache.
- Start phone sharing manually for a short session. Keep QR codes and reusable keys local. Use simulated profiles for sharing and download tests. Never print a live link.
- Check proxy counts, references, order and DNS before publishing. Preserve valid profiles and caches on failure. Avoid persistent backups. Start background services and refresh jobs only on request.
- Run `uv run python -m unittest discover -s tests -v`. If a full profile exists, run `uv run subconverter validate`.
- Inspect the staged file list, run `git diff --cached --check` and run `.githooks/pre-commit` before committing. Update the documentation and changelog for public changes.
