#!/usr/bin/env bash
set -Eeuo pipefail
TOOL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$TOOL_DIR/.." && pwd -P)"
legacy=(
  unpack_cats.sh
  extract_jsons.sh
  init_jimaku_asr.sh
  run_jimaku_asr.sh
  collect_jimaku_audio.sh
  rebuild_cats.sh
  export_public_patch.sh
  apply_public_patch.sh
)
for name in "${legacy[@]}"; do
  rm -f -- "$PROJECT_ROOT/$name"
done

# Keep the root readable after upgrades. Release notes and diagnostic metadata
# remain available locally, but are moved under ignored local-only folders.
mkdir -p -- "$PROJECT_ROOT/docs/release_notes" "$PROJECT_ROOT/logs/diagnostics"
shopt -s nullglob
for note in "$PROJECT_ROOT"/RELEASE_NOTES_*.md; do
  mv -f -- "$note" "$PROJECT_ROOT/docs/release_notes/"
done
for archive in "$PROJECT_ROOT"/SV_Jimaku_audio_metadata_*.zip; do
  mv -f -- "$archive" "$PROJECT_ROOT/logs/diagnostics/"
done
shopt -u nullglob

chmod +x "$PROJECT_ROOT"/START_HERE.sh "$PROJECT_ROOT"/[0-9][0-9]_*.sh
printf 'Root workflow shortcuts updated. Run:\n  %s/START_HERE.sh\n' "$PROJECT_ROOT"
