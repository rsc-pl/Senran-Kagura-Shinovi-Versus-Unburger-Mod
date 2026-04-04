#!/usr/bin/env bash
set -Eeuo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: bash extract_all_text.sh WORKSPACE [--force]" >&2
  exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"
force="${2:-}"
args=("$workspace")
if [[ "$force" == "--force" ]]; then args+=(--force); fi

echo "=== 1/4: Extracting scenario/TAMS JSON ==="
bash "$script_dir/extract_scenario_text.sh" "${args[@]}"

echo
echo "=== 2/4: Extracting text_unicode EN/JP JSON ==="
python3 "$script_dir/sv_text_unicode_tool.py" extract-tree "${args[@]}"

echo
echo "=== 3/4: Extracting arc_voice and tutorial EN/JP JSON ==="
python3 "$script_dir/sv_offset_utf16_tool.py" extract-tree "${args[@]}"

echo
echo "=== 4/4: Extracting JimakuData JSON ==="
python3 "$script_dir/sv_jimaku_tool.py" extract-tree "${args[@]}"

echo
echo "Editable JSON extraction complete."
echo "Scenario:     $workspace/archives/script/scenario{,_jp}/"
echo "text_unicode: $workspace/archives/text/text_unicode{,_jp}.cat.d/entries/"
echo "arc_voice:    $workspace/archives/script/arcade{,_jp}/arc_voice.cat.d/entries/0022.json"
echo "tutorial:     $workspace/archives/script/cmn/tutorial{,_jp}.cat.d/entries/{0001,0002}.json"
echo "JimakuData:   $workspace/archives/text/JimakuData.cat.d/entries/*.json"
