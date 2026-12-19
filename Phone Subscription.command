#!/bin/sh
# Finder can open this launcher without a login shell's PATH.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo "Install uv as described in the README." >&2
    exit 1
fi
exec uv run --locked subconverter share --reuse
