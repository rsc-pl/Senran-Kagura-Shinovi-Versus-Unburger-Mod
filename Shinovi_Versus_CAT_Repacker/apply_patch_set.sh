#!/usr/bin/env bash
set -Eeuo pipefail
if [[ $# -ne 2 ]]; then
  echo "Usage: bash apply_patch_set.sh TRANSLATION_DIR PATCH_DIR" >&2
  exit 2
fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
python3 "$script_dir/sv_translation_tool.py" apply-patch "$(realpath -e -- "$1")" "$(realpath -e -- "$2")"
