# Project maintenance

- Run from the project root. Use `main.py` and manage public policies in `rules.ini`.
- Store private subscriptions and routing in the untracked `configs/local.yaml`. Keep them out of commits.
- Stage and validate generated files before replacing current output under `config/`.
- Compare customized Singapore profiles before replacement. By default `--sg-only` retains ad blocking and related rules.
- Run `uv run python -m unittest discover -s tests -v` with synthetic data. Avoid fetching real subscriptions.
- Inspect staged files and run `.githooks/pre-commit` before committing. See the README for setup.
