#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'USAGE'
Usage:
  bash extract_text_tree.sh GAME_ROOT WORKSPACE

Example:
  bash extract_text_tree.sh \
    "/path/to/Senran Kagura Shinovi Versus" \
    ./sv_text_workspace
USAGE
}

if [[ $# -ne 2 ]]; then
    usage >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
game_root="$1"
workspace="$2"

if [[ ! -d "$game_root" ]]; then
    printf 'ERROR: game directory not found: %s\n' "$game_root" >&2
    exit 1
fi

python3 "$script_dir/sv_cat_tool.py" \
    extract-tree "$game_root" "$workspace" --overwrite
