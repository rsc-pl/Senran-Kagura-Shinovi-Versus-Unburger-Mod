#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
WORKSPACE="$SCRIPT_DIR/workspace"
TRANSLATION="$SCRIPT_DIR/translation"
OUTPUT="$SCRIPT_DIR/build/rebuilt_game_tree"
ORIGINAL_TITLE="$WORKSPACE/original_assets/2D/title_2d_tex.cat"
VERSION_FILE="$SCRIPT_DIR/UNBURGER_VERSION"
PREVIEW="$SCRIPT_DIR/build/title_footer_preview.png"
METADATA="$SCRIPT_DIR/build/title_footer_build.json"

[[ -f "$ORIGINAL_TITLE" ]] || {
  printf 'ERROR: canonical clean title asset is missing: %s\n' "$ORIGINAL_TITLE" >&2
  printf 'Re-run 01_unpack_game_files.sh from a clean source tree, or import one verified original with:\n' >&2
  printf '  bash "%s/capture_original_title_asset.sh" CLEAN_TITLE_CAT "%s"\n' "$TOOL_DIR" "$WORKSPACE" >&2
  exit 1
}

printf '%s\n' '[1/3] Validating glossary-link controls.'
python3 "$TOOL_DIR/sv_glossary_validator.py" "$TRANSLATION"

printf '\n%s\n' '[2/3] Rebuilding translated text archives from local workspace.'
printf '%s\n' '[INFO] --allow-stale is intentional: repeated builds leave previously imported EN in workspace.'
bash "$TOOL_DIR/import_translation_jsons.sh" \
  "$WORKSPACE" "$TRANSLATION" --allow-stale
bash "$TOOL_DIR/build_local_text_tree.sh" \
  "$WORKSPACE" "$OUTPUT"

printf '\n%s\n' '[3/3] Generating versioned UNBURGER title footer from canonical local original.'
bash "$TOOL_DIR/generate_unburger_title_footer.sh" \
  --source-cat "$ORIGINAL_TITLE" \
  --output-cat "$OUTPUT/2D/title_2d_tex.cat" \
  --version-file "$VERSION_FILE" \
  --preview "$PREVIEW" \
  --metadata "$METADATA"

printf '\nBuild complete: %s\n' "$OUTPUT"
printf 'The installed game directory was not read or modified.\n'
