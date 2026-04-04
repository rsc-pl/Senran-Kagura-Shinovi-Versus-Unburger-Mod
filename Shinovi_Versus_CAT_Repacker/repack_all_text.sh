#!/usr/bin/env bash
set -Eeuo pipefail
if [[ $# -ne 1 ]]; then
  echo "Usage: bash repack_all_text.sh WORKSPACE" >&2
  exit 2
fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
workspace="$(realpath -e -- "$1")"

echo "=== 1/4: Rebuilding scenario/TAMS payloads ==="
bash "$script_dir/repack_scenario_text.sh" "$workspace"

echo
echo "=== 2/4: Rebuilding text_unicode sections ==="
python3 "$script_dir/sv_text_unicode_tool.py" pack-tree "$workspace"

echo
echo "=== 3/4: Rebuilding arc_voice and tutorial sections ==="
python3 "$script_dir/sv_offset_utf16_tool.py" pack-tree "$workspace"

echo
echo "=== 4/4: Rebuilding JimakuData sections ==="
python3 "$script_dir/sv_jimaku_tool.py" pack-tree "$workspace"
