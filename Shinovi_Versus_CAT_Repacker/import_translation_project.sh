#!/usr/bin/env bash
set -Eeuo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="${SV_PROJECT_ROOT:-$(cd -- "$script_dir/.." && pwd -P)}"
workspace="$project_root/workspace"
translation="$project_root/translation"
if [[ ! -d "$workspace" ]]; then printf 'ERROR: local workspace does not exist: %s\n' "$workspace" >&2; exit 1; fi
if [[ ! -f "$translation/translation_manifest.json" ]]; then
  printf 'ERROR: translation project does not exist: %s\nRun export_translation_project.sh first.\n' "$translation" >&2
  exit 1
fi
bash "$script_dir/import_translation_jsons.sh" "$workspace" "$translation" "$@"
