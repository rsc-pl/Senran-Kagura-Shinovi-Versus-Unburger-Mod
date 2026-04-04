#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'USAGE'
Usage:
  bash test_roundtrip_tree.sh GAME_ROOT TEST_ROOT

Example:
  bash test_roundtrip_tree.sh \
    "/path/to/Senran Kagura Shinovi Versus" \
    ./sv_roundtrip_test

The test runs entirely outside the game directory:
  1. extracts supported text CATs into TEST_ROOT/workspace
  2. rebuilds them into TEST_ROOT/rebuilt_game_tree
  3. compares every rebuilt file with the original byte-for-byte
USAGE
}

if [[ $# -ne 2 ]]; then
    usage >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
game_root="$(realpath -e -- "$1")"
test_root="$2"
workspace="$test_root/workspace"
rebuilt="$test_root/rebuilt_game_tree"
report="$test_root/SV_FULL_ROUNDTRIP_REPORT.json"

if [[ "$test_root" == "$game_root" || "$test_root" == "$game_root"/* ]]; then
    printf 'ERROR: TEST_ROOT must be outside the game directory.\n' >&2
    exit 1
fi

rm -rf -- "$test_root"
mkdir -p -- "$test_root"

printf '\n=== 1/3 Extracting text archives ===\n'
bash "$script_dir/extract_text_tree.sh" "$game_root" "$workspace"

printf '\n=== 2/3 Repacking text archives ===\n'
bash "$script_dir/repack_text_tree.sh" "$workspace" "$rebuilt"

printf '\n=== 3/3 Verifying byte identity ===\n'
bash "$script_dir/verify_text_tree.sh" "$game_root" "$workspace" "$rebuilt" "$report"

printf '\nROUND-TRIP TEST PASSED\n'
printf 'Workspace: %s\n' "$workspace"
printf 'Rebuilt tree: %s\n' "$rebuilt"
printf 'Report: %s\n' "$report"
