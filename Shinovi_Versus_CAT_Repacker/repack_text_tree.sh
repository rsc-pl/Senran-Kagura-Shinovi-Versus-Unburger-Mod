#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'USAGE'
Usage:
  bash repack_text_tree.sh WORKSPACE OUTPUT_TREE

Example:
  bash repack_text_tree.sh \
    ./sv_text_workspace \
    ./sv_repacked_game_tree
USAGE
}

if [[ $# -ne 2 ]]; then
    usage >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$1"
output_tree="$2"

if [[ ! -f "$workspace/tree_manifest.json" ]]; then
    printf 'ERROR: workspace does not contain tree_manifest.json: %s\n' "$workspace" >&2
    exit 1
fi

python3 "$script_dir/sv_cat_tool.py" \
    pack-tree "$workspace" "$output_tree" --force
