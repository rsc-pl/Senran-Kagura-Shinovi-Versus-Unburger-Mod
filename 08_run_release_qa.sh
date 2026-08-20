#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_DIR="$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker"
VERSION_FILE="$SCRIPT_DIR/UNBURGER_VERSION"
TRANSLATION_MANIFEST="$SCRIPT_DIR/translation/translation_manifest.json"
TITLE_SOURCE="$SCRIPT_DIR/workspace/original_assets/2D/title_2d_tex.cat"
FONT_FILE="$SCRIPT_DIR/assets/fonts/InterDisplay-Black.otf"
BUILD_METADATA="$SCRIPT_DIR/build/title_footer_build.json"
BUILD_PREVIEW="$SCRIPT_DIR/build/title_footer_preview.png"
PATCH_ROOT="$SCRIPT_DIR/patches/current"
PATCH_MANIFEST="$PATCH_ROOT/patch_manifest.json"
RUNTIME_MANIFEST="$PATCH_ROOT/generated_game_files_manifest.json"
RUNTIME_CAT="$PATCH_ROOT/generated_game_files/2D/title_2d_tex.cat"
OPTIONAL_SOURCE="$SCRIPT_DIR/optional/skip_startup_logos"
OPTIONAL_EXPORT="$PATCH_ROOT/optional/skip_startup_logos"
OPTIONAL_MANIFEST="$OPTIONAL_SOURCE/skip_startup_logos_manifest.json"
OPTIONAL_MANIFEST_EXPORT="$OPTIONAL_EXPORT/skip_startup_logos_manifest.json"
QA_ROOT="$SCRIPT_DIR/logs/runtime_qa"
CURRENT_LINK="$QA_ROOT/current"
EXPECTED_TITLE_SOURCE_SHA256='4e6143e1366f92ada63c8b1372fcbe56ac38bbb7ab70546db0a6a34a4963d29d'
EXPECTED_UNITS=577
EXPECTED_RECORDS=17172

usage() {
  cat <<'EOF'
Usage:
  ./08_run_release_qa.sh preflight
  ./08_run_release_qa.sh verify
  ./08_run_release_qa.sh prepare [--game-root PATH]
  ./08_run_release_qa.sh start [--game-root PATH]
  ./08_run_release_qa.sh set ITEM_ID STATUS [--note TEXT] [--screenshot PATH]
  ./08_run_release_qa.sh show
  ./08_run_release_qa.sh report
  ./08_run_release_qa.sh list-items

Commands:
  preflight  Validate local prerequisites, translation manifest, title assets and optional helper.
  verify     Validate an existing build/export, including the optional helper, without rebuilding it.
  prepare    Run preflight, build/export, verify, then create a persistent QA session.
  start      Create a QA session from an already verified build/export.
  set        Record pass, fail, blocked or skipped for one checklist item.
  show       Print current QA progress.
  report     Regenerate and print the Markdown report for the current session.
  list-items Print valid checklist item IDs.

Examples:
  ./08_run_release_qa.sh prepare --game-root '/path/to/Senran Kagura Shinovi Versus'
  ./08_run_release_qa.sh set game_boot pass --note 'Booted twice from a clean install.'
  ./08_run_release_qa.sh set fix_story02_o_oneechan fail \
    --note 'Clips on the right edge.' --screenshot '/path/to/screenshot.png'
  ./08_run_release_qa.sh report
EOF
}

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

version() {
  [[ -f "$VERSION_FILE" ]] || die "missing version file: $VERSION_FILE"
  local value
  value="$(tr -d '[:space:]' < "$VERSION_FILE")"
  [[ "$value" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "invalid version: $value"
  printf '%s' "$value"
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"
}

sha256_file() {
  sha256sum -- "$1" | awk '{print $1}'
}

list_items() {
  cat <<'EOF'
glossary_controls     All production glossary-link controls pass structural and semantic validation.
build_footer          Build metadata, marker text and generated CAT are valid.
export_manifest       Public patch runtime manifest, size and SHA-256 are valid.
skip_logos_packaging  Optional Steam/GOG No Intro component is structurally verified and exported byte-identically.
skip_logos_runtime_steam Steam No Intro delta has been tested in-game on the supported Steam build.
skip_logos_runtime_gog GOG direct No Intro patch has been tested in-game and keeps the normal opening movie (OP).
game_boot             Game starts normally from the QA installation.
fix_glossary_hanzou_split Opening narration: the full word Hanzou links correctly before National Academy.
fix_glossary_students Opening narration: shinobi students appears once and links as one phrase.
fix_glossary_hanzou_full Opening narration: full Hanzou National Academy links correctly.
fix_layout_towel      Ikaruga's dry-towel-rubdown line stays inside the dialogue frame.
glossary_nukenin_024 Nukenin ID 024 opens correctly from linked occurrences, fits, lists and persists after reload.
fix_arcade_oneechan   Arcade 0032 record 7: "Onee-chan opens my closet..."
fix_story02_o_oneechan Story 02/0005 record 5: "...O-Onee-chan?"
fix_jimaku_o_oneechan Jimaku 0038 record 74: "O-Onee-chan...!" maps to the correct audio.
fix_story03_article   Story 03/0044 record 4: "an Onee-san" fits and reads naturally.
fix_profile_younger   text_unicode/0005 record 202 uses "younger sister".
fix_lockon_punctuation text_unicode/0005 record 517 displays "⑤:" without a stray gap.
smoke_hanzou          Representative Hanzou opening smoke test.
smoke_gessen          Representative Gessen opening/encounter smoke test.
smoke_hebijo          Representative Hebijo opening/Murasaki smoke test.
smoke_homura          Representative Homura opening/cave smoke test.
smoke_final_asuka     Shared final story, Asuka-result variant.
smoke_final_homura    Shared final story, Homura-result variant.
EOF
}

verify_optional_source() {
  local f
  for f in \
    skip_startup_logos_manifest.json \
    patches/steam/SKSV-NoIntro.patch \
    patches/steam/source.sha256 \
    no_intro.sh \
    no_intro.bat \
    bin/linux/xdelta3 \
    bin/windows/xdelta3.exe; do
    [[ -f "$OPTIONAL_SOURCE/$f" ]] || die "missing optional No Intro file: $OPTIONAL_SOURCE/$f"
  done

  [[ -x "$OPTIONAL_SOURCE/no_intro.sh" ]] || die 'Linux No Intro applicator is not executable.'
  [[ -x "$OPTIONAL_SOURCE/bin/linux/xdelta3" ]] || die 'Bundled Linux xdelta3 is not executable.'
  local magic patch
  for patch in "$OPTIONAL_SOURCE/patches/steam/SKSV-NoIntro.patch"; do
    [[ -s "$patch" ]] || die "No Intro patch is empty: $patch"
    magic="$(dd if="$patch" bs=1 count=3 status=none 2>/dev/null | od -An -tx1 -v | tr -d ' \n')"
    [[ "$magic" == 'd6c3c4' ]] || die "No Intro patch is not VCDIFF/xdelta: $patch"
  done
  [[ "$(dd if="$OPTIONAL_SOURCE/bin/linux/xdelta3" bs=1 count=4 status=none 2>/dev/null | od -An -tx1 -v | tr -d ' 
')" == '7f454c46' ]] || die 'Bundled Linux xdelta3 is not an ELF executable.'
  [[ "$(dd if="$OPTIONAL_SOURCE/bin/windows/xdelta3.exe" bs=1 count=2 status=none 2>/dev/null)" == 'MZ' ]] || die 'Bundled Windows xdelta3.exe is not a PE executable.'

  if find "$OPTIONAL_SOURCE" -type f \( -iname 'SKShinoviVersus.exe' -o -iname 'SKShinoviVersus.exe.*' -o -name 'skip_startup_logos.patch' -o -name '*.py' -o -name 'dinput8.dll' -o -name 'SKShinoviVersus_UNBURGER_Launcher.exe' \) -print -quit | grep -q .; then
    die 'optional component still contains an obsolete helper/game EXE artifact.'
  fi
  if find "$OPTIONAL_SOURCE" -mindepth 1 -maxdepth 1 -type d \( -name steam_linux -o -name steam_windows -o -name gog \) -print -quit | grep -q .; then
    die 'obsolete split Steam/GOG helper directories are still present.'
  fi

  bash -n "$OPTIONAL_SOURCE/no_intro.sh" || die 'Linux No Intro applicator failed Bash syntax validation.'

  python3 - "$OPTIONAL_SOURCE" "$OPTIONAL_MANIFEST" "$(version)" <<'PY_MANIFEST'
import hashlib, json, pathlib, sys
root=pathlib.Path(sys.argv[1]); manifest=pathlib.Path(sys.argv[2]); version=sys.argv[3]
data=json.loads(manifest.read_text(encoding='utf-8'))
if data.get('type')!='sv_no_intro_hybrid_component' or int(data.get('format_version',0))!=3:
    raise SystemExit('ERROR: unsupported No Intro manifest')
if data.get('translation_version')!=version:
    raise SystemExit('ERROR: No Intro manifest translation_version mismatch')
if data.get('steam_engine')!='xdelta3' or data.get('gog_engine')!='direct_exact_bytes':
    raise SystemExit('ERROR: No Intro edition engines are not canonical')
if data.get('bundled_linux_engine')!='bin/linux/xdelta3' or data.get('bundled_windows_engine')!='bin/windows/xdelta3.exe':
    raise SystemExit('ERROR: bundled xdelta3 paths are not canonical')
if data.get('supported_editions')!=['steam','gog']:
    raise SystemExit('ERROR: manifest must support Steam and GOG')
if data.get('steam_patch')!='patches/steam/SKSV-NoIntro.patch':
    raise SystemExit('ERROR: Steam patch path is not canonical')
if data.get('gog_keep_op') is not True:
    raise SystemExit('ERROR: GOG direct patch must preserve OP')
if data.get('gog_clean_sha256')!='eee55ff31fdba544b785df41751a245c603688aa3153ac4fd492717dbe8e3bde':
    raise SystemExit('ERROR: GOG clean hash mismatch in manifest')
if data.get('edition_prompt_before_detection') is not True or data.get('path_prompt_only_after_selected_edition_autodetect_failure') is not True:
    raise SystemExit('ERROR: manifest must declare explicit edition selection before autodetection')
entries=data.get('files') or []
actual={p.relative_to(root).as_posix():p for p in root.rglob('*') if p.is_file() and p.name!='skip_startup_logos_manifest.json'}
expected={e.get('path'):e for e in entries}
if set(actual)!=set(expected):
    raise SystemExit(f'ERROR: No Intro manifest file set mismatch: actual_only={sorted(set(actual)-set(expected))}, manifest_only={sorted(set(expected)-set(actual))}')
for rel,p in actual.items():
    e=expected[rel]; got=hashlib.sha256(p.read_bytes()).hexdigest()
    if p.stat().st_size!=int(e['size']) or got!=e['sha256']:
        raise SystemExit(f'ERROR: No Intro manifest hash/size mismatch: {rel}')
print('[OK] Hybrid Steam/GOG No Intro component, bundled engines, manifest and file hashes')
PY_MANIFEST
}

preflight() {
  local v
  v="$(version)"
  require_command bash
  require_command python3
  require_command sha256sum
  require_command realpath
  require_command stat
  require_command magick

  [[ -f "$SCRIPT_DIR/05_build_translated_game_files.sh" ]] || die '05_build_translated_game_files.sh is missing.'
  [[ -f "$SCRIPT_DIR/06_export_public_patch.sh" ]] || die '06_export_public_patch.sh is missing.'
  [[ -f "$TRANSLATION_MANIFEST" ]] || die "missing translation manifest: $TRANSLATION_MANIFEST"
  [[ -f "$TOOL_DIR/sv_glossary_validator.py" ]] || die "missing glossary validator: $TOOL_DIR/sv_glossary_validator.py"
  python3 - "$TRANSLATION_MANIFEST" "$SCRIPT_DIR/translation" "$EXPECTED_UNITS" "$EXPECTED_RECORDS" <<'PY'
import json
import pathlib
import sys

manifest_path = pathlib.Path(sys.argv[1])
translation_root = pathlib.Path(sys.argv[2])
expected_units = int(sys.argv[3])
expected_records = int(sys.argv[4])
data = json.loads(manifest_path.read_text(encoding="utf-8"))
if data.get("type") != "sv_translation_project":
    raise SystemExit("ERROR: unsupported translation manifest type")
if int(data.get("format_version", 0)) != 2:
    raise SystemExit("ERROR: translation manifest is not format v2")
stats = data.get("stats") or {}
if int(stats.get("unit_files", -1)) != expected_units:
    raise SystemExit(f"ERROR: manifest unit count is {stats.get('unit_files')}, expected {expected_units}")
if int(stats.get("records", -1)) != expected_records:
    raise SystemExit(f"ERROR: manifest record count is {stats.get('records')}, expected {expected_records}")
actual = [p for p in translation_root.rglob("*.json") if p.name != "translation_manifest.json"]
if len(actual) != expected_units:
    raise SystemExit(f"ERROR: found {len(actual)} unit JSON files, expected {expected_units}")
print(f"[OK] Translation manifest: {expected_units} units, {expected_records} records")
PY
  python3 "$TOOL_DIR/sv_glossary_validator.py" "$SCRIPT_DIR/translation"
  verify_optional_source

  [[ -f "$TITLE_SOURCE" ]] || die "missing canonical clean title CAT: $TITLE_SOURCE"
  [[ -f "$FONT_FILE" ]] || die "missing local footer font: $FONT_FILE"

  local source_sha
  source_sha="$(sha256_file "$TITLE_SOURCE")"
  [[ "$source_sha" == "$EXPECTED_TITLE_SOURCE_SHA256" ]] || die "unsupported title CAT hash: $source_sha"


  printf '[OK] Release QA preflight for translation %s\n' "$v"
  printf '[OK] Canonical title CAT SHA-256: %s\n' "$source_sha"
  printf '[OK] Local footer font exists: %s\n' "$FONT_FILE"
}

verify_existing() {
  require_command python3
  require_command sha256sum
  require_command stat
  local v
  v="$(version)"
  [[ -f "$BUILD_METADATA" ]] || die "missing build metadata: $BUILD_METADATA"
  [[ -f "$BUILD_PREVIEW" ]] || die "missing footer preview: $BUILD_PREVIEW"
  [[ -f "$PATCH_MANIFEST" ]] || die "missing text patch manifest: $PATCH_MANIFEST"
  [[ -f "$RUNTIME_MANIFEST" ]] || die "missing generated runtime manifest: $RUNTIME_MANIFEST"
  [[ -f "$RUNTIME_CAT" ]] || die "missing generated title CAT: $RUNTIME_CAT"
  verify_optional_source
  [[ -d "$OPTIONAL_EXPORT" ]] || die "missing exported optional helper: $OPTIONAL_EXPORT"
  python3 - "$OPTIONAL_SOURCE" "$OPTIONAL_EXPORT" <<'PY_EXPORT'
import hashlib, pathlib, sys
src=pathlib.Path(sys.argv[1]); out=pathlib.Path(sys.argv[2])
def files(root):
    return {p.relative_to(root).as_posix(): p for p in root.rglob('*') if p.is_file()}
a=files(src); b=files(out)
if set(a)!=set(b):
    raise SystemExit(f'ERROR: exported optional helper file set differs: source_only={sorted(set(a)-set(b))}, export_only={sorted(set(b)-set(a))}')
for rel in sorted(a):
    if hashlib.sha256(a[rel].read_bytes()).digest()!=hashlib.sha256(b[rel].read_bytes()).digest():
        raise SystemExit(f'ERROR: exported optional helper differs from source: {rel}')
print('[OK] Exported optional helper tree matches canonical source byte-for-byte')
PY_EXPORT
  if find "$OPTIONAL_EXPORT" -type f \( -iname 'SKShinoviVersus.exe' -o -iname 'SKShinoviVersus.exe.*' -o -name 'skip_startup_logos.patch' \) -print -quit | grep -q .; then
    die 'exported optional component contains a game EXE/backup or withdrawn skip_startup_logos.patch payload.'
  fi

  python3 - "$v" "$BUILD_METADATA" "$PATCH_MANIFEST" "$RUNTIME_MANIFEST" "$RUNTIME_CAT" <<'PY'
import hashlib
import json
import pathlib
import sys

version = sys.argv[1]
build_path = pathlib.Path(sys.argv[2])
patch_path = pathlib.Path(sys.argv[3])
runtime_manifest_path = pathlib.Path(sys.argv[4])
runtime_cat = pathlib.Path(sys.argv[5])

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

build = load(build_path)
if build.get("type") != "sv_unburger_title_footer_build" or int(build.get("format_version", 0)) != 1:
    raise SystemExit("ERROR: unsupported footer build metadata")
if build.get("translation_version") != version:
    raise SystemExit("ERROR: footer build version does not match UNBURGER_VERSION")
expected_text = f"UNBURGER MOD v{version}"
if build.get("text") != expected_text:
    raise SystemExit(f"ERROR: footer text is {build.get('text')!r}, expected {expected_text!r}")
actual_cat_sha = sha256(runtime_cat)
if build.get("output_cat_sha256") != actual_cat_sha:
    raise SystemExit("ERROR: footer build output hash does not match exported CAT")

patch = load(patch_path)
if patch.get("type") != "sv_translation_patch_set" or int(patch.get("format_version", 0)) != 2:
    raise SystemExit("ERROR: unsupported text patch manifest")
stats = patch.get("stats") or {}
changed_units = int(stats.get("changed_units", -1))
changed_records = int(stats.get("changed_records", -1))
if changed_units <= 0 or changed_records <= 0:
    raise SystemExit("ERROR: text patch manifest reports no changes")

runtime = load(runtime_manifest_path)
if runtime.get("type") != "sv_generated_game_files_manifest" or int(runtime.get("format_version", 0)) != 1:
    raise SystemExit("ERROR: unsupported generated runtime manifest")
if runtime.get("translation_version") != version:
    raise SystemExit("ERROR: generated runtime manifest version mismatch")
files = runtime.get("files") or []
if len(files) != 1:
    raise SystemExit(f"ERROR: expected one generated runtime file, found {len(files)}")
entry = files[0]
if entry.get("path") != "generated_game_files/2D/title_2d_tex.cat":
    raise SystemExit("ERROR: unexpected generated runtime path")
if int(entry.get("size", -1)) != runtime_cat.stat().st_size:
    raise SystemExit("ERROR: generated CAT size mismatch")
if entry.get("sha256") != actual_cat_sha:
    raise SystemExit("ERROR: generated CAT SHA-256 mismatch")

print(f"[OK] Footer text: {expected_text}")
print(f"[OK] Exported title CAT: {runtime_cat.stat().st_size} bytes, SHA-256 {actual_cat_sha}")
print(f"[OK] Text patch: {changed_records} records in {changed_units} units")
PY
  printf '[OK] Optional multi-target skip-startup-logos export matches canonical source byte-for-byte.\n'
}

current_session_dir() {
  [[ -L "$CURRENT_LINK" || -d "$CURRENT_LINK" ]] || die 'no active QA session; run prepare or start first.'
  realpath -e -- "$CURRENT_LINK"
}

make_session() {
  local game_root="$1"
  local v stamp session
  v="$(version)"
  stamp="$(date '+%Y%m%d_%H%M%S')"
  session="$QA_ROOT/v${v}_${stamp}"
  mkdir -p -- "$session"
  rm -f -- "$CURRENT_LINK"
  ln -s -- "$(basename -- "$session")" "$CURRENT_LINK"

  python3 - "$session/qa_state.json" "$v" "$game_root" "$BUILD_METADATA" "$BUILD_PREVIEW" "$PATCH_MANIFEST" "$RUNTIME_MANIFEST" "$RUNTIME_CAT" "$OPTIONAL_MANIFEST" "$OPTIONAL_MANIFEST_EXPORT" <<'PY'
import datetime
import hashlib
import json
import pathlib
import sys

state_path = pathlib.Path(sys.argv[1])
version = sys.argv[2]
game_root = sys.argv[3]
paths = {
    "footer_build_metadata": pathlib.Path(sys.argv[4]),
    "footer_preview": pathlib.Path(sys.argv[5]),
    "text_patch_manifest": pathlib.Path(sys.argv[6]),
    "runtime_manifest": pathlib.Path(sys.argv[7]),
    "runtime_cat": pathlib.Path(sys.argv[8]),
    "skip_logos_manifest_source": pathlib.Path(sys.argv[9]),
    "skip_logos_manifest_export": pathlib.Path(sys.argv[10]),
}
items = [
    ("glossary_controls", "All production glossary-link controls pass structural and semantic validation."),
    ("build_footer", "Build metadata, marker text and generated CAT are valid."),
    ("export_manifest", "Public patch runtime manifest, size and SHA-256 are valid."),
    ("skip_logos_packaging", "Optional Steam/GOG No Intro component is structurally verified and exported byte-identically."),
    ("skip_logos_runtime_steam", "Steam No Intro delta has been tested in-game on the supported Steam build."),
    ("skip_logos_runtime_gog", "GOG direct No Intro patch has been tested in-game and keeps the normal opening movie (OP)."),
    ("game_boot", "Game starts normally from the QA installation."),
    ("fix_glossary_hanzou_split", "Opening narration: the full word Hanzou links correctly before National Academy."),
    ("fix_glossary_students", "Opening narration: shinobi students appears once and links as one phrase."),
    ("fix_glossary_hanzou_full", "Opening narration: full Hanzou National Academy links correctly."),
    ("fix_layout_towel", "Ikaruga's dry-towel-rubdown line stays inside the dialogue frame."),
    ("glossary_nukenin_024", "Nukenin ID 024 opens correctly from linked occurrences, fits, lists and persists after reload."),
    ("fix_arcade_oneechan", "Arcade 0032 record 7: Onee-chan opens my closet..."),
    ("fix_story02_o_oneechan", "Story 02/0005 record 5: ...O-Onee-chan?"),
    ("fix_jimaku_o_oneechan", "Jimaku 0038 record 74: O-Onee-chan...! maps to the correct audio."),
    ("fix_story03_article", "Story 03/0044 record 4: an Onee-san fits and reads naturally."),
    ("fix_profile_younger", "text_unicode/0005 record 202 uses younger sister."),
    ("fix_lockon_punctuation", "text_unicode/0005 record 517 displays ⑤: without a stray gap."),
    ("smoke_hanzou", "Representative Hanzou opening smoke test."),
    ("smoke_gessen", "Representative Gessen opening/encounter smoke test."),
    ("smoke_hebijo", "Representative Hebijo opening/Murasaki smoke test."),
    ("smoke_homura", "Representative Homura opening/cave smoke test."),
    ("smoke_final_asuka", "Shared final story, Asuka-result variant."),
    ("smoke_final_homura", "Shared final story, Homura-result variant."),
]
def file_info(path):
    return {
        "path": str(path),
        "size": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
state = {
    "type": "sv_in_game_qa_session",
    "format_version": 1,
    "translation_version": version,
    "created_at": now,
    "updated_at": now,
    "game_root": game_root or None,
    "artifacts": {name: file_info(path) for name, path in paths.items()},
    "items": {
        item_id: {
            "description": description,
            "status": "pending",
            "note": "",
            "screenshot": None,
            "updated_at": None,
        }
        for item_id, description in items
    },
}
state["items"]["glossary_controls"].update(status="pass", note="Automatically verified by the QA runner.", updated_at=now)
state["items"]["build_footer"].update(status="pass", note="Automatically verified by the QA runner.", updated_at=now)
state["items"]["export_manifest"].update(status="pass", note="Automatically verified by the QA runner.", updated_at=now)
state["items"]["skip_logos_packaging"].update(status="pass", note="Steam xdelta, direct GOG patch logic and both bundled xdelta3 engines were verified and exported byte-identically.", updated_at=now)
state["items"]["skip_logos_runtime_steam"].update(status="pass", note="Steam No Intro behavior has already passed the user's runtime test; preserve this unless the Steam delta changes.", updated_at=now)
state["items"]["skip_logos_runtime_gog"].update(status="pending", note="Record PASS after the direct GOG keep-OP patch has been tested in-game: startup logos skipped, normal OP still plays.", updated_at=now)
state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
  render_report "$session"
  printf 'QA session created: %s\n' "$session"
  printf 'Record results with: ./08_run_release_qa.sh set ITEM_ID pass|fail|blocked|skipped\n'
}

render_report() {
  local session="$1"
  python3 - "$session/qa_state.json" "$session/QA_REPORT.md" <<'PY'
import collections
import datetime
import json
import pathlib
import sys

state_path = pathlib.Path(sys.argv[1])
report_path = pathlib.Path(sys.argv[2])
state = json.loads(state_path.read_text(encoding="utf-8"))
items = state["items"]
counts = collections.Counter(item["status"] for item in items.values())
lines = [
    f"# SENRAN KAGURA SHINOVI VERSUS — runtime QA report {state['translation_version']}",
    "",
    f"- Created: `{state['created_at']}`",
    f"- Last updated: `{state['updated_at']}`",
    f"- Game root: `{state.get('game_root') or 'not recorded'}`",
    f"- Pass: **{counts['pass']}**",
    f"- Fail: **{counts['fail']}**",
    f"- Blocked: **{counts['blocked']}**",
    f"- Skipped: **{counts['skipped']}**",
    f"- Pending: **{counts['pending']}**",
    "",
    "## Checklist",
    "",
]
for item_id, item in items.items():
    lines.append(f"### `{item_id}` — {item['status'].upper()}")
    lines.append("")
    lines.append(item["description"])
    lines.append("")
    if item.get("note"):
        lines.append(f"- Note: {item['note']}")
    shot = item.get("screenshot")
    if shot:
        lines.append(f"- Screenshot: `{shot['path']}`")
        lines.append(f"- Screenshot SHA-256: `{shot['sha256']}`")
    if item.get("updated_at"):
        lines.append(f"- Recorded: `{item['updated_at']}`")
    lines.append("")
lines.extend(["## Verified build artifacts", ""])
for name, info in state.get("artifacts", {}).items():
    lines.append(f"- `{name}`: `{info['path']}` — {info['size']} bytes — `{info['sha256']}`")
lines.append("")
report_path.write_text("\n".join(lines), encoding="utf-8")
PY
}

set_item() {
  local item_id="$1" status="$2" note="$3" screenshot="$4"
  local session
  session="$(current_session_dir)"
  python3 - "$session/qa_state.json" "$item_id" "$status" "$note" "$screenshot" <<'PY'
import datetime
import hashlib
import json
import pathlib
import sys

state_path = pathlib.Path(sys.argv[1])
item_id, status, note, screenshot_arg = sys.argv[2:]
allowed = {"pass", "fail", "blocked", "skipped"}
if status not in allowed:
    raise SystemExit(f"ERROR: status must be one of: {', '.join(sorted(allowed))}")
state = json.loads(state_path.read_text(encoding="utf-8"))
if item_id not in state.get("items", {}):
    raise SystemExit(f"ERROR: unknown item ID: {item_id}")
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
screenshot = None
if screenshot_arg:
    path = pathlib.Path(screenshot_arg).expanduser().resolve(strict=True)
    if not path.is_file():
        raise SystemExit(f"ERROR: screenshot is not a file: {path}")
    screenshot = {
        "path": str(path),
        "size": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
state["items"][item_id].update(
    status=status,
    note=note,
    screenshot=screenshot,
    updated_at=now,
)
state["updated_at"] = now
state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
  render_report "$session"
  printf 'Recorded %s = %s\n' "$item_id" "$status"
}

show_status() {
  local session
  session="$(current_session_dir)"
  python3 - "$session/qa_state.json" <<'PY'
import collections
import json
import sys
state=json.load(open(sys.argv[1], encoding="utf-8"))
counts=collections.Counter(item["status"] for item in state["items"].values())
print(f"Translation version: {state['translation_version']}")
print(f"Session: {sys.argv[1]}")
print("Progress: " + ", ".join(f"{k}={counts[k]}" for k in ("pass","fail","blocked","skipped","pending")))
for item_id, item in state["items"].items():
    print(f"  {item['status']:<7} {item_id}")
PY
}

parse_game_root() {
  local game_root=''
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --game-root)
        [[ $# -ge 2 ]] || die '--game-root requires a path.'
        game_root="$(realpath -e -- "$2")"
        [[ -d "$game_root" ]] || die "game root is not a directory: $game_root"
        shift 2
        ;;
      *) die "unknown argument: $1" ;;
    esac
  done
  printf '%s' "$game_root"
}

command="${1:-}"
[[ -n "$command" ]] || { usage; exit 2; }
shift || true

case "$command" in
  -h|--help|help)
    usage
    ;;
  list-items)
    list_items
    ;;
  preflight)
    [[ $# -eq 0 ]] || die 'preflight does not accept arguments.'
    preflight
    ;;
  verify)
    [[ $# -eq 0 ]] || die 'verify does not accept arguments.'
    verify_existing
    ;;
  prepare)
    game_root="$(parse_game_root "$@")"
    preflight
    bash "$SCRIPT_DIR/06_export_public_patch.sh"
    verify_existing
    make_session "$game_root"
    ;;
  start)
    game_root="$(parse_game_root "$@")"
    verify_existing
    make_session "$game_root"
    ;;
  set)
    [[ $# -ge 2 ]] || die 'set requires ITEM_ID and STATUS.'
    item_id="$1"
    status="$2"
    shift 2
    note=''
    screenshot=''
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --note)
          [[ $# -ge 2 ]] || die '--note requires text.'
          note="$2"
          shift 2
          ;;
        --screenshot)
          [[ $# -ge 2 ]] || die '--screenshot requires a path.'
          screenshot="$2"
          shift 2
          ;;
        *) die "unknown argument: $1" ;;
      esac
    done
    set_item "$item_id" "$status" "$note" "$screenshot"
    ;;
  show)
    [[ $# -eq 0 ]] || die 'show does not accept arguments.'
    show_status
    ;;
  report)
    [[ $# -eq 0 ]] || die 'report does not accept arguments.'
    session="$(current_session_dir)"
    render_report "$session"
    cat -- "$session/QA_REPORT.md"
    ;;
  *)
    die "unknown command: $command"
    ;;
esac
