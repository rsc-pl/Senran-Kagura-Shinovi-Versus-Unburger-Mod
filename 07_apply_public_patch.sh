#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
TRANSLATION="$SCRIPT_DIR/translation"
PATCH_DIR="${1:-$SCRIPT_DIR/patches/current}"
bash "$TOOL_DIR/apply_patch_set.sh" "$TRANSLATION" "$PATCH_DIR"
