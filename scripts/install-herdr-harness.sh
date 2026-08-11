#!/usr/bin/env zsh
# Install the Herdr transport package into the checkout environment.

set -euo pipefail

REPO_DIR="${0:A:h:h}"
candidates=(
    "$REPO_DIR/../agent-toolkit/skills/herdr-harness"
    "$HOME/Work/agent-toolkit/skills/herdr-harness"
)

source_dir=""
for candidate in "${candidates[@]}"; do
    if [[ -f "$candidate/pyproject.toml" ]]; then
        source_dir="${candidate:A}"
        break
    fi
done

if [[ -z "$source_dir" ]]; then
    print -u2 -r -- "[ERROR] herdr-harness source not found."
    print -u2 -r -- "        Checked: ${(j:, :)candidates}"
    print -u2 -r -- "        Fix: git clone git@github.com:krazyuniks/agent-toolkit.git ~/Work/agent-toolkit"
    exit 1
fi

cd "$REPO_DIR"
uv pip install --quiet -e "$source_dir"
if ! uv run --no-sync python -c "import herdr_harness" 2>/dev/null; then
    print -u2 -r -- "[ERROR] herdr_harness failed to import after install from $source_dir"
    exit 1
fi
print -r -- "[OK] herdr_harness installed (editable) from $source_dir"
