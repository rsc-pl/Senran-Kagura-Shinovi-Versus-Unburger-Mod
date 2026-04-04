#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: bash extract_scenario_text.sh WORKSPACE [--force]" >&2
  exit 2
fi
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ARGS=(extract-tree "$1")
if [[ ${2:-} == "--force" ]]; then ARGS+=(--force); fi
python3 "$SCRIPT_DIR/sv_tams_tool.py" "${ARGS[@]}"
