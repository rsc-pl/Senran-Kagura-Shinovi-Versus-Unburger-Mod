#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  bash collect_special_tams.sh WORKSPACE [OUTPUT_ZIP]

Collects scenario TAMS payloads that contain nonzero opaque data after the
first UTF-16LE terminator of a referenced string. The resulting ZIP is a small
diagnostic bundle; it does not contain the full game tree.
USAGE
}

if [[ $# -lt 1 || $# -gt 2 ]]; then
  usage >&2
  exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"
output="$(realpath -m -- "${2:-$workspace/TAMS_SPECIAL_STRING_REGIONS.zip}")"

if [[ ! -d "$workspace/archives" ]]; then
  printf 'ERROR: not an initialized workspace: %s\n' "$workspace" >&2
  exit 1
fi

python3 "$script_dir/sv_tams_tool.py" collect-special "$workspace" "$output"
