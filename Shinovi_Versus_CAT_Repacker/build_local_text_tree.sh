#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  bash build_local_text_tree.sh WORKSPACE OUTPUT_TREE

Uses only local workspace files. It never reads or modifies the game directory.
Rebuilds editable scenario/TAMS, text_unicode, arc_voice, tutorial and JimakuData JSON,
then all CATs. Other recognized archives remain lossless pass-through until
their JSON codecs are added.
USAGE
}

if [[ $# -ne 2 ]]; then usage >&2; exit 2; fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"
output_tree="$(realpath -m -- "$2")"

if [[ ! -f "$workspace/tree_manifest.json" || ! -d "$workspace/archives" ]]; then
  printf 'ERROR: not an initialized local workspace: %s\n' "$workspace" >&2
  exit 1
fi
if [[ ! -f "$workspace/tams_text_manifest.json" || ! -f "$workspace/text_unicode_manifest.json" || ! -f "$workspace/offset_utf16_manifest.json" || ! -f "$workspace/jimaku_manifest.json" ]]; then
  printf 'ERROR: editable JSON manifests missing. Run extract_all_text.sh first.\n' >&2
  exit 1
fi
case "$output_tree" in
  /|"$HOME"|"$workspace"|"$workspace"/*)
    printf 'ERROR: unsafe output path: %s\n' "$output_tree" >&2; exit 1 ;;
esac

echo '=== 1/2: Rebuilding editable local text payloads ==='
bash "$script_dir/repack_all_text.sh" "$workspace"

echo
echo '=== 2/2: Rebuilding local CAT tree ==='
rm -rf -- "$output_tree"
bash "$script_dir/repack_text_tree.sh" "$workspace" "$output_tree"

echo
echo "Local build complete: $output_tree"
echo 'No game-directory access was used.'
