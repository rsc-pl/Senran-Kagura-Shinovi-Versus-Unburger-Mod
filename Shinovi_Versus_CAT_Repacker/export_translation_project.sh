#!/usr/bin/env bash
set -Eeuo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="${SV_PROJECT_ROOT:-$(cd -- "$script_dir/.." && pwd -P)}"
workspace="$project_root/workspace"
output="$project_root/translation"
if [[ ! -d "$workspace" ]]; then
  printf 'ERROR: local workspace does not exist: %s\nRun setup_project.sh first.\n' "$workspace" >&2
  exit 1
fi
bash "$script_dir/export_translation_jsons.sh" "$workspace" "$output" "$@"
