#!/usr/bin/env bash
set -Eeuo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="${SV_PROJECT_ROOT:-$(cd -- "$script_dir/.." && pwd -P)}"
legacy="$script_dir/SV_translation"

if [[ ! -d "$legacy" ]]; then
  echo "No legacy layout found: $legacy"
  exit 0
fi

move_one() {
  local source="$1" target="$2"
  [[ -e "$source" ]] || return 0
  if [[ -e "$target" ]]; then
    echo "ERROR: target already exists; refusing to overwrite: $target" >&2
    exit 1
  fi
  mkdir -p -- "$(dirname -- "$target")"
  mv -- "$source" "$target"
  echo "Moved: $source -> $target"
}

move_one "$legacy/workspace" "$project_root/workspace"
move_one "$legacy/translation" "$project_root/translation"
move_one "$legacy/rebuilt_game_tree" "$project_root/build/rebuilt_game_tree"
move_one "$legacy/build" "$project_root/build/legacy_build"

rmdir --ignore-fail-on-non-empty "$legacy" 2>/dev/null || true
echo "Legacy layout migration complete. Project root: $project_root"
