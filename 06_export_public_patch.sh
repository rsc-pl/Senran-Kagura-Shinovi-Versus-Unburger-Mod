#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
TRANSLATION="$SCRIPT_DIR/translation"
PATCH_DIR="$SCRIPT_DIR/patches/current"
BUILD_TREE="$SCRIPT_DIR/build/rebuilt_game_tree"
RUNTIME_DIR="$PATCH_DIR/generated_game_files"
OPTIONAL_SOURCE="$SCRIPT_DIR/optional/skip_startup_logos"
OPTIONAL_OUT="$PATCH_DIR/optional/skip_startup_logos"
VERSION="$(tr -d '[:space:]' < "$SCRIPT_DIR/UNBURGER_VERSION")"

# Export always regenerates the runtime tree first, so the bundled footer cannot
# lag behind UNBURGER_VERSION or the current translation state.
bash "$SCRIPT_DIR/05_build_translated_game_files.sh"
bash "$TOOL_DIR/export_patch_set.sh" "$TRANSLATION" "$PATCH_DIR" --force

rm -rf -- "$RUNTIME_DIR"
mkdir -p -- "$RUNTIME_DIR/2D"
cp -- "$BUILD_TREE/2D/title_2d_tex.cat" "$RUNTIME_DIR/2D/title_2d_tex.cat"
python3 - "$PATCH_DIR/generated_game_files_manifest.json" "$VERSION" "$RUNTIME_DIR/2D/title_2d_tex.cat" <<'PY'
import hashlib, json, pathlib, sys
manifest = pathlib.Path(sys.argv[1])
asset = pathlib.Path(sys.argv[3])
data = {
    "type": "sv_generated_game_files_manifest",
    "format_version": 1,
    "translation_version": sys.argv[2],
    "files": [
        {
            "path": "generated_game_files/2D/title_2d_tex.cat",
            "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
            "size": asset.stat().st_size,
            "generated_from": "workspace/original_assets/2D/title_2d_tex.cat",
        }
    ],
}
manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY

[[ -d "$OPTIONAL_SOURCE" ]] || { printf 'ERROR: missing optional skip-startup-logos component: %s\n' "$OPTIONAL_SOURCE" >&2; exit 1; }
rm -rf -- "$OPTIONAL_OUT"
mkdir -p -- "$(dirname -- "$OPTIONAL_OUT")"
cp -a -- "$OPTIONAL_SOURCE" "$OPTIONAL_OUT"

printf 'Public patch export complete: %s\n' "$PATCH_DIR"
printf 'Generated runtime footer included at: %s\n' "$RUNTIME_DIR/2D/title_2d_tex.cat"
printf 'Optional runtime skip-startup-logos component included at: %s\n' "$OPTIONAL_OUT"
