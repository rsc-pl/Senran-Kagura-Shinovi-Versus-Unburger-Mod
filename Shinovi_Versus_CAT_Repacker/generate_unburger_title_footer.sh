#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'EOF'
Usage:
  generate_unburger_title_footer.sh \
    --source-cat PATH \
    --output-cat PATH \
    [--version-file PATH] \
    [--preview PATH] \
    [--metadata PATH] \
    [--font-file PATH] \
    [--font-pattern PATTERN]

Generates the title footer from a verified canonical clean local CAT.
It never reads or modifies the installed game.
The default bundled font is InterDisplay-Black.otf from assets/fonts/.
EOF
}

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
SV_CAT_TOOL="$SCRIPT_DIR/sv_cat_tool.py"
SOURCE_CAT=''
OUTPUT_CAT=''
VERSION_FILE="$PROJECT_ROOT/UNBURGER_VERSION"
PREVIEW=''
METADATA=''
FONT_FILE="$PROJECT_ROOT/assets/fonts/InterDisplay-Black.otf"
FONT_PATTERN=''
TEXT_OVERRIDE=''

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-cat) SOURCE_CAT="$2"; shift 2 ;;
    --output-cat) OUTPUT_CAT="$2"; shift 2 ;;
    --version-file) VERSION_FILE="$2"; shift 2 ;;
    --preview) PREVIEW="$2"; shift 2 ;;
    --metadata) METADATA="$2"; shift 2 ;;
    --font-file) FONT_FILE="$2"; shift 2 ;;
    --font-pattern) FONT_PATTERN="$2"; shift 2 ;;
    --text) TEXT_OVERRIDE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'ERROR: unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ -n "$SOURCE_CAT" && -n "$OUTPUT_CAT" ]] || { usage >&2; exit 2; }
SOURCE_CAT="$(realpath -e -- "$SOURCE_CAT")"
OUTPUT_CAT="$(realpath -m -- "$OUTPUT_CAT")"
VERSION_FILE="$(realpath -e -- "$VERSION_FILE")"
[[ -f "$SV_CAT_TOOL" ]] || { printf 'ERROR: missing CAT tool: %s\n' "$SV_CAT_TOOL" >&2; exit 1; }
command -v python3 >/dev/null || { echo 'ERROR: python3 is required.' >&2; exit 1; }
command -v magick >/dev/null || { echo 'ERROR: ImageMagick (magick) is required.' >&2; exit 1; }

version="$(tr -d '[:space:]' < "$VERSION_FILE")"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { printf 'ERROR: invalid version in %s: %s\n' "$VERSION_FILE" "$version" >&2; exit 1; }
text="${TEXT_OVERRIDE:-UNBURGER MOD v$version}"

expected_source_sha='4e6143e1366f92ada63c8b1372fcbe56ac38bbb7ab70546db0a6a34a4963d29d'
source_sha="$(sha256sum "$SOURCE_CAT" | awk '{print $1}')"
[[ "$source_sha" == "$expected_source_sha" ]] || {
  printf 'ERROR: unsupported source title CAT.\nExpected: %s\nActual:   %s\n' "$expected_source_sha" "$source_sha" >&2
  exit 1
}

font_family=''
font_style=''
if [[ -n "$FONT_FILE" ]]; then
  FONT_FILE="$(realpath -e -- "$FONT_FILE")"
  [[ -f "$FONT_FILE" ]] || { printf 'ERROR: font file not found: %s\n' "$FONT_FILE" >&2; exit 1; }
  font_family="$(basename -- "$FONT_FILE")"
  font_style='bundled'
elif [[ -n "$FONT_PATTERN" ]]; then
  command -v fc-match >/dev/null || { echo 'ERROR: fontconfig (fc-match) is required when using --font-pattern.' >&2; exit 1; }
  font_info="$(fc-match -f '%{family}|%{style}|%{file}\n' "$FONT_PATTERN" | head -n 1)"
  IFS='|' read -r font_family font_style FONT_FILE <<< "$font_info"
  [[ -n "$FONT_FILE" && -f "$FONT_FILE" ]] || {
    printf 'ERROR: fontconfig could not resolve a readable font file for: %s\n' "$FONT_PATTERN" >&2
    exit 1
  }
else
  printf 'ERROR: no usable font source configured.\n' >&2
  exit 1
fi

workdir="$(mktemp -d)"
trap 'rm -rf -- "$workdir"' EXIT
extract_dir="$workdir/title_2d_tex.cat.d"
python3 "$SV_CAT_TOOL" extract "$SOURCE_CAT" -o "$extract_dir" --overwrite >/dev/null
entry="$extract_dir/entries/0001.bin"
[[ -f "$entry" ]] || { printf 'ERROR: expected CAT entry missing: %s\n' "$entry" >&2; exit 1; }

footer_size=262272
footer_original_sha='002a4191bc2c7b5793d1520062be65f6f5022087ed986d460154bab7aba7bc6b'
footer_offset="$(python3 - "$entry" "$footer_size" "$footer_original_sha" <<'PY'
import hashlib, pathlib, sys
path = pathlib.Path(sys.argv[1])
size = int(sys.argv[2])
target = sys.argv[3]
data = path.read_bytes()
pos = 0
matches = []
while True:
    pos = data.find(b'DDS ', pos)
    if pos < 0:
        break
    block = data[pos:pos + size]
    if len(block) == size and hashlib.sha256(block).hexdigest() == target:
        matches.append(pos)
    pos += 4
if len(matches) != 1:
    raise SystemExit(f'expected exactly one footer DDS match, found {len(matches)}')
print(matches[0])
PY
)"

outer="$workdir/outer_glow.png"
main="$workdir/main_text.png"
combined="$workdir/footer.png"
dds="$workdir/footer.dds"

# Heavy bundled font with stronger outline/glow for clear legibility.
magick -size 2048x128 xc:none \
  -font "$FONT_FILE" -pointsize 42 \
  -gravity northeast -fill none \
  -stroke 'rgba(255,255,255,0.98)' -strokewidth 7 \
  -annotate +28+40 "$text" \
  -blur 0x2.4 "$outer"
magick -size 2048x128 xc:none \
  -font "$FONT_FILE" -pointsize 42 \
  -gravity northeast -fill '#171212' \
  -stroke 'rgba(255,255,255,1.0)' -strokewidth 3 \
  -annotate +28+40 "$text" "$main"
magick -size 2048x128 xc:none "$outer" -compose over -composite "$main" -compose over -composite "$combined"
magick "$combined" -define dds:compression=dxt5 -define dds:mipmaps=0 "$dds"
[[ "$(wc -c < "$dds")" -eq "$footer_size" ]] || {
  printf 'ERROR: generated footer DDS has the wrong size: %s\n' "$(wc -c < "$dds")" >&2
  exit 1
}

python3 - "$entry" "$dds" "$footer_offset" <<'PY'
import pathlib, sys
entry = pathlib.Path(sys.argv[1])
dds = pathlib.Path(sys.argv[2]).read_bytes()
offset = int(sys.argv[3])
data = bytearray(entry.read_bytes())
data[offset:offset + len(dds)] = dds
entry.write_bytes(data)
PY
mkdir -p -- "$(dirname -- "$OUTPUT_CAT")"
python3 "$SV_CAT_TOOL" pack "$extract_dir" -o "$OUTPUT_CAT" --force >/dev/null
output_sha="$(sha256sum "$OUTPUT_CAT" | awk '{print $1}')"

if [[ -n "$PREVIEW" ]]; then
  PREVIEW="$(realpath -m -- "$PREVIEW")"
  mkdir -p -- "$(dirname -- "$PREVIEW")"
  magick "$combined" -background '#cfcfcf' -alpha background -alpha remove "$PREVIEW"
fi

if [[ -n "$METADATA" ]]; then
  METADATA="$(realpath -m -- "$METADATA")"
  mkdir -p -- "$(dirname -- "$METADATA")"
  font_report_path="$FONT_FILE"
  if [[ "$FONT_FILE" == "$PROJECT_ROOT/"* ]]; then
    font_report_path="${FONT_FILE#"$PROJECT_ROOT/"}"
  fi
  python3 - "$METADATA" "$version" "$text" "$FONT_PATTERN" "$font_family" "$font_style" "$font_report_path" "$source_sha" "$output_sha" "$footer_offset" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = {
    "type": "sv_unburger_title_footer_build",
    "format_version": 1,
    "translation_version": sys.argv[2],
    "text": sys.argv[3],
    "font_pattern": sys.argv[4],
    "resolved_font_family": sys.argv[5],
    "resolved_font_style": sys.argv[6],
    "resolved_font_file": sys.argv[7],
    "source_cat_sha256": sys.argv[8],
    "output_cat_sha256": sys.argv[9],
    "footer_dds_offset_in_entry_0001": int(sys.argv[10]),
}
path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
fi

printf 'Generated UNBURGER title footer\n'
printf '  version: %s\n' "$version"
printf '  text:    %s\n' "$text"
printf '  font:    %s %s (%s)\n' "$font_family" "$font_style" "$FONT_FILE"
printf '  output:  %s\n' "$OUTPUT_CAT"
printf '  sha256:  %s\n' "$output_sha"
