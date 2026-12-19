#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! uv_bin=$(command -v uv); then
    echo "Install uv as described in the README." >&2
    exit 1
fi

# Some launchers run .command files in Terminal regardless of Finder's association.
# Hand off the actual command once, without re-opening this script or quoting shell text.
set -- "$uv_bin" run --locked subconverter share --reuse
if [ "$(uname -s)" = Darwin ] && [ "${TERM_PROGRAM:-}" != ghostty ] && [ "${TERM_PROGRAM:-}" != Ghostty ]; then
    if /usr/bin/open -n -b com.mitchellh.ghostty --args "--working-directory=$PWD" -e "$@"; then
        exit 0
    fi
    echo "Ghostty unavailable. Using the current terminal." >&2
fi
exec "$@"
