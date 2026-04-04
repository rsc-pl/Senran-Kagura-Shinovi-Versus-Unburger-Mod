#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
WORKSPACE="$SCRIPT_DIR/workspace"
TRANSLATION="$SCRIPT_DIR/translation"
LOG_DIR="$SCRIPT_DIR/logs"
LOCAL_DIR="$SCRIPT_DIR/.local"

force=0
refresh_translation=0
for arg in "$@"; do
  case "$arg" in
    --force) force=1 ;;
    --refresh-translation) refresh_translation=1 ;;
    -h|--help)
      cat <<'HELP'
Create or refresh translator-facing JSON files.

Usage:
  ./02_create_translation_files.sh [--force] [--refresh-translation]

Options:
  --force                Re-extract technical JSON from local binary templates.
  --refresh-translation  Regenerate the complete translation/ tree with the
                         current JSON schema. Existing edited EN fields and
                         generated Jimaku ASR metadata are carried over when
                         their record identities still match.
HELP
      exit 0
      ;;
    *) echo "ERROR: unknown option: $arg" >&2; exit 2 ;;
  esac
done

workspace_ready=1
for required in \
  "$WORKSPACE/tree_manifest.json" \
  "$WORKSPACE/tams_text_manifest.json" \
  "$WORKSPACE/text_unicode_manifest.json" \
  "$WORKSPACE/offset_utf16_manifest.json" \
  "$WORKSPACE/jimaku_manifest.json"; do
  [[ -e "$required" ]] || workspace_ready=0
done

if (( force )) || (( ! workspace_ready )); then
  extract_args=("$WORKSPACE")
  (( force )) && extract_args+=(--force)
  bash "$TOOL_DIR/extract_all_text.sh" "${extract_args[@]}"
else
  echo "Existing extracted workspace is complete; reusing it."
  echo "Use --force only when the local binary templates must be re-extracted."
fi

if [[ ! -f "$TRANSLATION/translation_manifest.json" ]]; then
  rm -f -- "$TRANSLATION/.gitkeep"
  if [[ -d "$TRANSLATION" ]]; then
    bash "$TOOL_DIR/export_translation_jsons.sh" "$WORKSPACE" "$TRANSLATION" --force
  else
    bash "$TOOL_DIR/export_translation_jsons.sh" "$WORKSPACE" "$TRANSLATION"
  fi
elif (( refresh_translation )); then
  mkdir -p -- "$LOCAL_DIR" "$LOG_DIR"
  refresh_root="$(mktemp -d "$LOCAL_DIR/translation-refresh.XXXXXX")"
  fresh="$refresh_root/translation"
  previous="$refresh_root/previous-translation"
  cleanup() {
    if [[ -d "$previous" && ! -d "$TRANSLATION" ]]; then
      mv -- "$previous" "$TRANSLATION"
    fi
    rm -rf -- "$refresh_root"
  }
  trap cleanup EXIT

  bash "$TOOL_DIR/export_translation_jsons.sh" "$WORKSPACE" "$fresh"
  python3 "$TOOL_DIR/sv_translation_tool.py" carry-over \
    "$TRANSLATION" "$fresh" \
    --report "$LOG_DIR/TRANSLATION_REFRESH_REPORT.json"

  mv -- "$TRANSLATION" "$previous"
  mv -- "$fresh" "$TRANSLATION"
  rm -rf -- "$previous"
  trap - EXIT
  rm -rf -- "$refresh_root"
  echo
  echo "Translation project regenerated with the current schema:"
  echo "  $TRANSLATION"
  echo "Carry-over report:"
  echo "  $LOG_DIR/TRANSLATION_REFRESH_REPORT.json"
else
  echo
  echo "Translation project already exists and was not overwritten:"
  echo "  $TRANSLATION"
  echo "Use --refresh-translation to regenerate it while preserving compatible"
  echo "edited EN fields and Jimaku ASR metadata."
fi
