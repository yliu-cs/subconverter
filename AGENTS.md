# Project maintenance

Run from the project root. The CLI lives in `src/subconverter/cli.py`. Keep `main.py` for compatibility. Read [preferences](docs/preferences.md), [routing](docs/routing.md) and [maintenance](docs/maintenance.md) before editing.

- Keep private input in untracked `configs/local.yaml`. Show only redacted totals. Keep internal domains, credentials and subscriptions out of Git. Test with synthetic data in temporary directories.
- Generate only `config/Clash.yaml`. Preserve AI Services, Singapore, exact direct routing, system DNS and health check order. The dedicated SG file is retired.
- Edit YAML in `configs/` and regenerate files under `config/`. Compare proxy counts, group references, routing order and DNS. Preserve valid output and caches if a source fails.
- Run `uv run python -m unittest discover -s tests -v` and validate existing profiles with `uv run subconverter validate`.
- Review the staged files, run `git diff --cached --check` and `.githooks/pre-commit` and follow the README for hook setup. Keep docs and the changelog current.
