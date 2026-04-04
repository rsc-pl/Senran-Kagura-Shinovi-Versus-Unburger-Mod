#!/usr/bin/env bash
set -Eeuo pipefail
if [[ $# -lt 2 || $# -gt 3 ]]; then
  echo "Usage: bash export_patch_set.sh TRANSLATION_DIR PATCH_OUTPUT [--force]" >&2
  exit 2
fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
translation="$(realpath -e -- "$1")"
output="$(realpath -m -- "$2")"
shift 2
python3 "$script_dir/sv_translation_tool.py" export-patch "$translation" "$output" "$@"
