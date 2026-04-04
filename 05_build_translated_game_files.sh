#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
WORKSPACE="$SCRIPT_DIR/workspace"
TRANSLATION="$SCRIPT_DIR/translation"
OUTPUT="$SCRIPT_DIR/build/rebuilt_game_tree"

bash "$TOOL_DIR/import_translation_jsons.sh" "$WORKSPACE" "$TRANSLATION"
bash "$TOOL_DIR/build_local_text_tree.sh" "$WORKSPACE" "$OUTPUT"
