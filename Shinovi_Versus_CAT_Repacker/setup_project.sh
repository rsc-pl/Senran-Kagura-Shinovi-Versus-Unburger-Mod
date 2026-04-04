#!/usr/bin/env bash
set -Eeuo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="${SV_PROJECT_ROOT:-$(cd -- "$script_dir/.." && pwd -P)}"
workspace="$project_root/workspace"
translation="$project_root/translation"

echo 'SENRAN KAGURA SHINOVI VERSUS - local project setup'
echo
echo "Project root: $project_root"
echo
read -r -p 'Path to the game directory or a clean local source tree: ' source_tree
source_tree="${source_tree#\"}"; source_tree="${source_tree%\"}"
source_tree="${source_tree#\'}"; source_tree="${source_tree%\'}"
if [[ "$source_tree" == '~/'* ]]; then source_tree="$HOME/${source_tree:2}"; fi
if [[ ! -d "$source_tree" ]]; then echo "ERROR: directory does not exist: $source_tree" >&2; exit 1; fi
if [[ -e "$workspace" ]]; then
  read -r -p "Workspace exists at $workspace. Replace it? [y/N]: " reply
  case "$reply" in y|Y|yes|YES|Yes) ;; *) echo 'Cancelled.'; exit 0;; esac
fi
bash "$script_dir/init_local_workspace.sh" "$source_tree" "$workspace"
bash "$script_dir/extract_all_text.sh" "$workspace"
if [[ ! -f "$translation/translation_manifest.json" ]]; then
  bash "$script_dir/export_translation_jsons.sh" "$workspace" "$translation"
else
  echo
  echo "Existing translation project was preserved: $translation"
fi
echo
echo "Project ready: $project_root"
echo "Editable translation: $translation"
