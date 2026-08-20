#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
VERSION="$(tr -d '[:space:]' < "$SCRIPT_DIR/UNBURGER_VERSION")"
BUILD_TREE="$SCRIPT_DIR/build/rebuilt_game_tree"
TRANSLATION="$SCRIPT_DIR/translation"
OPTIONAL_SOURCE="$SCRIPT_DIR/optional/skip_startup_logos"
OPTIONAL_EXPORTED="$SCRIPT_DIR/patches/current/optional/skip_startup_logos"
DIST="$SCRIPT_DIR/dist"
RELEASE_NAME="SENRAN KAGURA SHINOVI VERSUS UNBURGER MOD $VERSION"
ZIP_PATH="$DIST/$RELEASE_NAME.zip"
STAGE="$DIST/.release-stage-$VERSION"
ROOT="$STAGE/$RELEASE_NAME"
PATCH="$ROOT/Patch"
OPTIONAL_STAGE="$ROOT/Optional/No Intro"

usage() {
  cat <<'USAGE'
Usage:
  ./09_build_release_zip.sh

Builds/exports the current translation and creates the end-user ZIP under dist/.
The runtime startup-logo skip is included only as an optional helper folder and is never applied automatically.
USAGE
}

[[ "${1:-}" != '-h' && "${1:-}" != '--help' && "${1:-}" != 'help' ]] || { usage; exit 0; }
[[ $# -eq 0 ]] || { usage >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo 'ERROR: python3 is required.' >&2; exit 1; }
command -v sha256sum >/dev/null 2>&1 || { echo 'ERROR: sha256sum is required.' >&2; exit 1; }

# Validate and fingerprint the self-contained No Intro component before export.
[[ -f "$OPTIONAL_SOURCE/patches/steam/SKSV-NoIntro.patch" ]] || { echo "ERROR: Steam No Intro delta missing. Put it here: $OPTIONAL_SOURCE/patches/steam/SKSV-NoIntro.patch" >&2; exit 1; }
for f in \
  patches/steam/SKSV-NoIntro.patch \
  patches/steam/source.sha256 \
  no_intro.sh \
  no_intro.bat \
  bin/linux/xdelta3 \
  bin/windows/xdelta3.exe; do
  [[ -f "$OPTIONAL_SOURCE/$f" ]] || { echo "ERROR: missing No Intro file: $OPTIONAL_SOURCE/$f" >&2; exit 1; }
done
for patch in "$OPTIONAL_SOURCE/patches/steam/SKSV-NoIntro.patch"; do
  [[ -s "$patch" ]] || { echo "ERROR: No Intro patch is empty: $patch" >&2; exit 1; }
  magic="$(dd if="$patch" bs=1 count=3 status=none 2>/dev/null | od -An -tx1 -v | tr -d ' \n')"
  [[ "$magic" == 'd6c3c4' ]] || { echo "ERROR: not a VCDIFF/xdelta patch: $patch" >&2; exit 1; }
done
[[ -x "$OPTIONAL_SOURCE/bin/linux/xdelta3" ]] || { echo 'ERROR: bundled Linux xdelta3 is not executable.' >&2; exit 1; }
[[ "$(dd if="$OPTIONAL_SOURCE/bin/linux/xdelta3" bs=1 count=4 status=none 2>/dev/null | od -An -tx1 -v | tr -d ' \n')" == '7f454c46' ]] || { echo 'ERROR: Linux xdelta3 is not ELF.' >&2; exit 1; }
[[ "$(dd if="$OPTIONAL_SOURCE/bin/windows/xdelta3.exe" bs=1 count=2 status=none 2>/dev/null)" == 'MZ' ]] || { echo 'ERROR: Windows xdelta3.exe is not PE/MZ.' >&2; exit 1; }
if find "$OPTIONAL_SOURCE" -type f \( -iname 'SKShinoviVersus.exe' -o -iname 'SKShinoviVersus.exe.*' -o -name 'skip_startup_logos.patch' -o -name '*.py' -o -name '*.ps1' -o -name 'dinput8.dll' -o -name 'SKShinoviVersus_UNBURGER_Launcher.exe' \) -print -quit | grep -q .; then
  echo 'ERROR: obsolete/unsafe Skip Startup Logos artifact remains in optional source.' >&2; exit 1
fi
bash -n "$OPTIONAL_SOURCE/no_intro.sh"
chmod +x "$OPTIONAL_SOURCE/no_intro.sh" "$OPTIONAL_SOURCE/bin/linux/xdelta3"
python3 - "$OPTIONAL_SOURCE" "$VERSION" <<'PY_NI_MANIFEST'
import hashlib,json,pathlib,sys
root=pathlib.Path(sys.argv[1]); version=sys.argv[2]
files=[]
for p in sorted(root.rglob('*')):
    if p.is_file() and p.name!='skip_startup_logos_manifest.json':
        b=p.read_bytes(); files.append({'path':p.relative_to(root).as_posix(),'sha256':hashlib.sha256(b).hexdigest(),'size':len(b)})
data={
 'type':'sv_no_intro_hybrid_component','format_version':3,'translation_version':version,
 'supported_editions':['steam','gog'],
 'steam_engine':'xdelta3','steam_patch':'patches/steam/SKSV-NoIntro.patch',
 'gog_engine':'direct_exact_bytes','gog_keep_op':True,
 'gog_clean_sha256':'eee55ff31fdba544b785df41751a245c603688aa3153ac4fd492717dbe8e3bde',
 'gog_legacy_qa6_sha256':'37f6a4eaeebf590a25abfd075b42a0479db4126177a77c931beeb8018a6189c0',
 'bundled_linux_engine':'bin/linux/xdelta3','bundled_windows_engine':'bin/windows/xdelta3.exe',
 'edition_prompt_before_detection':True,
 'path_prompt_only_after_selected_edition_autodetect_failure':True,
 'backup_suffix':'.UNBURGER_NOINTRO_ORIGINAL','files':files,
}
(root/'skip_startup_logos_manifest.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
print(f'[OK] Refreshed hybrid Steam/GOG No Intro manifest: {len(files)} files')
PY_NI_MANIFEST

# 06 rebuilds first, exports the public diff set, generates the title footer and
# verifies/copies the optional component into patches/current.
bash "$SCRIPT_DIR/06_export_public_patch.sh"

[[ -d "$BUILD_TREE" ]] || { echo "ERROR: missing build tree: $BUILD_TREE" >&2; exit 1; }
[[ -d "$OPTIONAL_SOURCE" ]] || { echo "ERROR: missing optional component source: $OPTIONAL_SOURCE" >&2; exit 1; }
[[ -d "$OPTIONAL_EXPORTED" ]] || { echo "ERROR: public export did not contain the optional component: $OPTIONAL_EXPORTED" >&2; exit 1; }
python3 - "$OPTIONAL_SOURCE" "$OPTIONAL_EXPORTED" <<'PY_OPTIONAL_COMPARE'
import hashlib, pathlib, sys
src=pathlib.Path(sys.argv[1]); exp=pathlib.Path(sys.argv[2])
def tree(root):
    return {p.relative_to(root).as_posix(): p for p in root.rglob('*') if p.is_file()}
a=tree(src); b=tree(exp)
if set(a)!=set(b):
    raise SystemExit(f'ERROR: exported optional component file set differs: source_only={sorted(set(a)-set(b))}, export_only={sorted(set(b)-set(a))}')
for rel in sorted(a):
    if hashlib.sha256(a[rel].read_bytes()).digest()!=hashlib.sha256(b[rel].read_bytes()).digest():
        raise SystemExit(f'ERROR: exported optional component differs from source: {rel}')
print('[OK] Optional component source/export trees match byte-for-byte')
PY_OPTIONAL_COMPARE

rm -rf -- "$STAGE"
mkdir -p -- "$PATCH" "$DIST"

# Copy only game files that the English translation actually owns. Scenario CAT
# names come from the canonical translator-facing JSON instead of a hardcoded list.
python3 - "$TRANSLATION" "$BUILD_TREE" "$PATCH" <<'PY'
import json, pathlib, shutil, sys
translation = pathlib.Path(sys.argv[1])
build = pathlib.Path(sys.argv[2])
out = pathlib.Path(sys.argv[3])

archives = set()
for path in (translation / 'scenario').rglob('*.json'):
    data = json.loads(path.read_text(encoding='utf-8'))
    archive = (data.get('source') or {}).get('archive')
    if not archive or '/' in archive or '\\' in archive or not archive.endswith('.cat'):
        raise SystemExit(f'ERROR: invalid scenario archive metadata in {path}: {archive!r}')
    archives.add(archive)

files = [pathlib.Path('script/scenario') / name for name in sorted(archives)]
files += [
    pathlib.Path('script/arcade/arc_voice.cat'),
    pathlib.Path('script/cmn/tutorial.cat'),
    pathlib.Path('text/text_unicode.cat'),
    pathlib.Path('text/JimakuData.cat'),
    pathlib.Path('2D/title_2d_tex.cat'),
]

missing = []
for rel in files:
    src = build / rel
    if not src.is_file():
        missing.append(str(rel))
        continue
    dst = out / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
if missing:
    raise SystemExit('ERROR: release build tree is missing:\n  ' + '\n  '.join(missing))
print(f'[OK] Release game payload: {len(files)} files ({len(archives)} scenario CATs)')
PY

mkdir -p -- "$OPTIONAL_STAGE"
cp -a -- "$OPTIONAL_EXPORTED"/. "$OPTIONAL_STAGE"/

cat > "$ROOT/README.txt" <<EOF2
SENRAN KAGURA SHINOVI VERSUS — UNBURGER MOD $VERSION

INSTALLING THE MOD
==================

1. Close the game.

2. Open the folder named:

     Patch

3. Copy EVERYTHING INSIDE the Patch folder directly into the main
   SENRAN KAGURA SHINOVI VERSUS game folder.

   IMPORTANT: do NOT copy the Patch folder itself. Open Patch first, select
   everything inside it, and copy those files/folders into the game folder.

4. If your file manager asks whether to merge folders or replace files, allow it.

Typical game folders:

  Steam / Windows:
    C:\Program Files (x86)\Steam\steamapps\common\Senran Kagura Shinovi Versus\

  Steam / Linux:
    ~/.local/share/Steam/steamapps/common/Senran Kagura Shinovi Versus/

  GOG / Windows:
    C:\GOG Games\Senran Kagura Shinovi Versus\

If your game is installed somewhere else, use that folder instead.


OPTIONAL — SKIP STARTUP LOGOS / NO INTRO
========================================

No Intro is separate from the normal Patch folder. You do not copy it into the game.

Open:

  Optional/No Intro/

The No Intro tool supports both the Steam and GOG versions.

The Steam version uses the bundled xdelta patch.
The GOG version is patched directly by the tool; no separate GOG delta is required.
The GOG patch skips the startup logos but keeps the normal opening movie (OP).

Windows
-------

Double-click:

  no_intro.bat

Then:
  1. choose Steam or GOG;
  2. choose Apply No Intro, Check Status, or Restore;
  3. the tool searches the usual folders for that version;
  4. if it cannot find the game, paste the main game folder when asked.

Linux
-----

Open a terminal in Optional/No Intro and run:

  bash no_intro.sh

Choose Steam or GOG first, then choose the action from the menu. The tool searches the
usual Steam/GOG locations first and asks for the game folder only if it cannot find it.

The tool creates this backup next to the game EXE before changing anything:

  SKShinoviVersus.exe.UNBURGER_NOINTRO_ORIGINAL

Choose Restore in the same tool if you want the original EXE back.

No Intro is completely optional. The normal translation patch does not modify the EXE.
EOF2

# Public release must never contain an executable or a local machine backup.
if find "$ROOT" -type f \( -iname 'SKShinoviVersus.exe' -o -iname 'SKShinoviVersus.exe.*' \) -print -quit | grep -q .; then
  echo 'ERROR: release staging unexpectedly contains the game EXE or an EXE backup.' >&2
  exit 1
fi

# Catch machine-specific path leaks in text/helper files without encoding a local username.
python3 - "$ROOT" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
text_ext = {'.txt','.sh','.bat','.json','.md'}
patterns = [re.compile(r'/home/[^/\\\s]+/'), re.compile(r'(?i)[A-Z]:\\Users\\[^\\\s]+\\')]
hits=[]
for p in root.rglob('*'):
    if not p.is_file() or p.suffix.lower() not in text_ext:
        continue
    try: text=p.read_text(encoding='utf-8')
    except UnicodeDecodeError: continue
    if any(rx.search(text) for rx in patterns): hits.append(str(p.relative_to(root)))
if hits:
    raise SystemExit('ERROR: machine-specific path pattern found in release text: ' + ', '.join(hits))
print('[OK] Release text path-privacy scan')
PY

(
  cd "$ROOT"
  find . -type f ! -name checksums.txt -print0 | sort -z | xargs -0 sha256sum > checksums.txt
)

rm -f -- "$ZIP_PATH"
python3 - "$STAGE" "$RELEASE_NAME" "$ZIP_PATH" <<'PY'
import pathlib, sys, zipfile
stage=pathlib.Path(sys.argv[1]); name=sys.argv[2]; out=pathlib.Path(sys.argv[3])
root=stage/name
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    for p in sorted(root.rglob('*')):
        if p.is_file(): z.write(p, p.relative_to(stage))
print(f'[OK] Release ZIP: {out}')
PY

# Self-check the archive: required optional files present, no EXE payload.
python3 - "$ZIP_PATH" "$RELEASE_NAME" <<'PY'
import sys, zipfile
zpath, root = sys.argv[1], sys.argv[2]
required={
 f'{root}/Optional/No Intro/skip_startup_logos_manifest.json',
 f'{root}/Optional/No Intro/patches/steam/SKSV-NoIntro.patch',
 f'{root}/Optional/No Intro/patches/steam/source.sha256',
 f'{root}/Optional/No Intro/no_intro.sh',
 f'{root}/Optional/No Intro/no_intro.bat',
 f'{root}/Optional/No Intro/bin/linux/xdelta3',
 f'{root}/Optional/No Intro/bin/windows/xdelta3.exe',
}
with zipfile.ZipFile(zpath) as z:
    names=set(z.namelist())
missing=sorted(required-names)
if missing: raise SystemExit('ERROR: release ZIP missing: '+', '.join(missing))
if any(n.lower().endswith('skshinoviversus.exe') or 'skshinoviversus.exe.unburger_original' in n.lower() for n in names):
    raise SystemExit('ERROR: release ZIP contains an EXE/backup')
if any(n.lower().endswith('/skip_startup_logos.patch') for n in names):
    raise SystemExit('ERROR: release ZIP contains obsolete failed static EXE patch payload')
print('[OK] Release ZIP hybrid Steam/GOG No Intro component check')
PY

printf 'PASS: %s\n' "$ZIP_PATH"
printf 'SHA-256: %s\n' "$(sha256sum "$ZIP_PATH" | awk '{print $1}')"
rm -rf -- "$STAGE"
