#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  collect_jimaku_audio_metadata.sh [GAME_DIR] [OUTPUT_ZIP]

Collects only small CRI metadata/control files needed to research the mapping
between JimakuData subtitle IDs and Japanese battle-voice cues. Large AWB audio
banks are deliberately not copied.
USAGE
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

GAME_DIR="${1:-}"
if [[ -z "$GAME_DIR" ]]; then
  printf 'Game directory: '
  IFS= read -r GAME_DIR
fi
GAME_DIR="${GAME_DIR#\"}"; GAME_DIR="${GAME_DIR%\"}"
GAME_DIR="${GAME_DIR#\'}"; GAME_DIR="${GAME_DIR%\'}"
[[ "$GAME_DIR" == '~/'* ]] && GAME_DIR="$HOME/${GAME_DIR:2}"
GAME_DIR="$(cd -- "$GAME_DIR" 2>/dev/null && pwd -P)" || {
  echo "ERROR: game directory does not exist: ${GAME_DIR:-<empty>}" >&2
  exit 1
}

STAMP="$(date +%Y%m%d_%H%M%S)"
OUTPUT_ZIP="${2:-$PWD/SV_Jimaku_audio_metadata_$STAMP.zip}"
if [[ "$OUTPUT_ZIP" != /* ]]; then OUTPUT_ZIP="$PWD/$OUTPUT_ZIP"; fi
TMP="$(mktemp -d)"
trap 'rm -rf -- "$TMP"' EXIT
ROOT="$TMP/SV_Jimaku_audio_metadata"
mkdir -p "$ROOT/sound" "$ROOT/text"

files=(
  sound/psv_kaeru2.acf
  sound/snd.bin
  sound/sndfile.csv
  sound/sysvoice.cat
  sound/vstr_system.acb
  text/JimakuData.cat
)
for i in $(seq -w 0 21); do
  files+=("sound/vstr_kpl${i}.acb")
done

missing=0
for rel in "${files[@]}"; do
  src="$GAME_DIR/$rel"
  if [[ ! -f "$src" ]]; then
    echo "WARNING: missing $rel" >&2
    missing=$((missing+1))
    continue
  fi
  mkdir -p -- "$ROOT/$(dirname -- "$rel")"
  cp -- "$src" "$ROOT/$rel"
done

{
  echo -e 'SIZE\tSHA256\tFILE'
  while IFS= read -r -d '' file; do
    rel="${file#"$ROOT/"}"
    size="$(stat -c '%s' -- "$file")"
    hash="$(sha256sum -- "$file" | awk '{print $1}')"
    printf '%s\t%s\t%s\n' "$size" "$hash" "$rel"
  done < <(find "$ROOT" -type f -print0 | sort -z)
} > "$ROOT/manifest.tsv"

cat > "$ROOT/README.txt" <<EOF2
Purpose: research JimakuData ID -> Japanese voice cue mapping.
Source files copied from a user-owned Shinovi Versus installation.
Large *_streamfiles.awb audio banks are intentionally excluded.
Missing requested files: $missing
EOF2

mkdir -p -- "$(dirname -- "$OUTPUT_ZIP")"
rm -f -- "$OUTPUT_ZIP"
(
  cd -- "$TMP"
  zip -qr "$OUTPUT_ZIP" SV_Jimaku_audio_metadata
)
echo "Created: $OUTPUT_ZIP"
echo "Missing files: $missing"
