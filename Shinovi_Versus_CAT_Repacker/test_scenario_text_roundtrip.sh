#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'USAGE'
Usage:
  bash test_scenario_text_roundtrip.sh GAME_ROOT [TEST_ROOT]
  bash test_scenario_text_roundtrip.sh --workspace WORKSPACE

Recommended (creates everything from scratch):
  bash test_scenario_text_roundtrip.sh \
    "/path/to/Senran Kagura Shinovi Versus" \
    ./sv_roundtrip_test

Existing-workspace mode:
  bash test_scenario_text_roundtrip.sh --workspace ./sv_roundtrip_test/workspace

GAME_ROOT mode performs the complete safe test outside the game directory:
  1. creates TEST_ROOT/workspace;
  2. extracts the supported CAT tree;
  3. scans and extracts all scenario TAMS text;
  4. rebuilds every TAMS payload;
  5. rebuilds the outer CAT tree;
  6. verifies every rebuilt file byte-for-byte against the game.

If TEST_ROOT is omitted, ./sv_roundtrip_test is used.
USAGE
}

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

run_tams_test() {
    local workspace="$1"

    if [[ ! -d "$workspace/archives" || ! -f "$workspace/tree_manifest.json" ]]; then
        printf 'ERROR: not an initialized CAT workspace: %s\n' "$workspace" >&2
        printf 'Run this script with GAME_ROOT, or initialize it with extract_text_tree.sh.\n' >&2
        exit 1
    fi

    printf '\n=== TAMS 1/3: Scanning all scenario payloads ===\n'
    python3 "$script_dir/sv_tams_tool.py" scan-tree "$workspace"

    printf '\n=== TAMS 2/3: Extracting editable JSON ===\n'
    bash "$script_dir/extract_scenario_text.sh" "$workspace" --force

    printf '\n=== TAMS diagnostics: Checking for still-unknown string regions ===\n'
    bash "$script_dir/collect_special_tams.sh" "$workspace"

    printf '\n=== TAMS 3/3: Rebuilding payloads and checking byte identity ===\n'
    bash "$script_dir/repack_scenario_text.sh" "$workspace"

    python3 - "$workspace/TAMS_PACK_REPORT.json" <<'PY'
import json
import sys

path = sys.argv[1]
report = json.load(open(path, encoding='utf-8'))
print(f"TAMS payloads: {report['payload_count']}")
print(f"All TAMS byte-identical: {'YES' if report['all_byte_identical'] else 'NO'}")
if not report['all_byte_identical']:
    for item in report['payloads']:
        if not item['byte_identical_to_template']:
            print('FAIL:', item['payload'])
    raise SystemExit(2)
print('TAMS ROUND-TRIP PASSED')
PY
}

# Explicit reuse mode.
if [[ ${1:-} == "--workspace" ]]; then
    if [[ $# -ne 2 ]]; then
        usage >&2
        exit 2
    fi
    workspace="$(realpath -m -- "$2")"
    run_tams_test "$workspace"
    exit 0
fi

if [[ $# -lt 1 || $# -gt 2 ]]; then
    usage >&2
    exit 2
fi

game_root="$(realpath -e -- "$1")"
test_root="$(realpath -m -- "${2:-./sv_roundtrip_test}")"
workspace="$test_root/workspace"
rebuilt="$test_root/rebuilt_game_tree"
full_report="$test_root/SV_FULL_ROUNDTRIP_REPORT.json"

if [[ ! -d "$game_root/script/scenario" || ! -f "$game_root/text/text_unicode.cat" ]]; then
    printf 'ERROR: this does not look like the Shinovi Versus game root: %s\n' "$game_root" >&2
    exit 1
fi

case "$test_root" in
    /|"$HOME"|"$game_root"|"$game_root"/*)
        printf 'ERROR: unsafe TEST_ROOT: %s\n' "$test_root" >&2
        printf 'TEST_ROOT must be a disposable directory outside the game directory and HOME root.\n' >&2
        exit 1
        ;;
esac

printf 'Game root: %s\n' "$game_root"
printf 'Test root: %s\n' "$test_root"
printf 'The game directory will not be modified.\n'

rm -rf -- "$test_root"
mkdir -p -- "$test_root"

printf '\n=== 1/4: Creating CAT workspace from the game ===\n'
bash "$script_dir/extract_text_tree.sh" "$game_root" "$workspace"

printf '\n=== 2/4: Testing internal scenario/TAMS codec ===\n'
run_tams_test "$workspace"

printf '\n=== 3/4: Rebuilding the complete outer text tree ===\n'
bash "$script_dir/repack_text_tree.sh" "$workspace" "$rebuilt"

printf '\n=== 4/4: Verifying the rebuilt tree against the game ===\n'
bash "$script_dir/verify_text_tree.sh" "$game_root" "$workspace" "$rebuilt" "$full_report"

printf '\nFULL SCENARIO/TAMS ROUND-TRIP TEST PASSED\n'
printf 'Workspace: %s\n' "$workspace"
printf 'Rebuilt tree: %s\n' "$rebuilt"
printf 'TAMS report: %s\n' "$workspace/TAMS_PACK_REPORT.json"
printf 'Layout report: %s\n' "$workspace/TAMS_LAYOUT_SCAN_REPORT.json"
printf 'Full report: %s\n' "$full_report"
