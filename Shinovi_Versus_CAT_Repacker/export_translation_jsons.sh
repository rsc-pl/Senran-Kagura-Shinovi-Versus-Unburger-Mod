#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  bash export_translation_jsons.sh WORKSPACE OUTPUT_DIR [--force]

Creates paired JP / original EN / editable EN translation JSON files.
USAGE
}

if [[ $# -lt 2 || $# -gt 3 ]]; then usage >&2; exit 2; fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"
output="$(realpath -m -- "$2")"
shift 2

python3 "$script_dir/sv_translation_tool.py" export "$workspace" "$output" "$@"
