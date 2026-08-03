#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  bash init_local_workspace.sh SOURCE_TREE WORKSPACE

SOURCE_TREE may be:
  - the game directory for a one-time import; or
  - a local clean copy containing the original script/ and text/ files.

This command creates a self-contained local workspace. All later extraction,
editing and rebuilding commands operate on WORKSPACE only.
USAGE
}

if [[ $# -ne 2 ]]; then
  usage >&2
  exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
source_tree="$(realpath -e -- "$1")"
workspace="$(realpath -m -- "$2")"

if [[ ! -d "$source_tree/script/scenario" || ! -f "$source_tree/text/text_unicode.cat" || ! -f "$source_tree/2D/title_2d_tex.cat" ]]; then
  printf 'ERROR: source tree does not contain expected Shinovi Versus text files: %s\n' "$source_tree" >&2
  exit 1
fi

case "$workspace" in
  /|"$HOME"|"$source_tree"|"$source_tree"/*)
    printf 'ERROR: unsafe workspace path: %s\n' "$workspace" >&2
    exit 1
    ;;
esac

rm -rf -- "$workspace"
mkdir -p -- "$workspace"
python3 "$script_dir/sv_cat_tool.py" extract-tree "$source_tree" "$workspace" --overwrite
bash "$script_dir/capture_original_title_asset.sh" "$source_tree/2D/title_2d_tex.cat" "$workspace"

printf '\nLocal workspace initialized: %s\n' "$workspace"
printf 'The source tree is no longer required for normal extract/edit/rebuild work.\n'
printf 'Next: bash "%s/extract_all_text.sh" "%s"\n' "$script_dir" "$workspace"
