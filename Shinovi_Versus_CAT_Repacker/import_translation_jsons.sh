#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  bash import_translation_jsons.sh WORKSPACE TRANSLATION_DIR [--allow-stale]

Imports only edited EN fields back into the technical workspace JSON files.
USAGE
}

if [[ $# -lt 2 || $# -gt 3 ]]; then usage >&2; exit 2; fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"
translation_dir="$(realpath -e -- "$2")"
shift 2

python3 "$script_dir/sv_translation_tool.py" import "$workspace" "$translation_dir" "$@"
