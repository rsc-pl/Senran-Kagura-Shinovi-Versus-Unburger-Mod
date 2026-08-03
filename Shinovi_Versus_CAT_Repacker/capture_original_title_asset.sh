#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  cat <<'EOF'
Usage:
  capture_original_title_asset.sh CLEAN_TITLE_CAT WORKSPACE

Copies one verified clean `2D/title_2d_tex.cat` into the local workspace.
Later builds use only this canonical local copy and never read the installed game.
EOF
}

[[ $# -eq 2 ]] || { usage >&2; exit 2; }
source_cat="$(realpath -e -- "$1")"
workspace="$(realpath -e -- "$2")"
expected_sha='4e6143e1366f92ada63c8b1372fcbe56ac38bbb7ab70546db0a6a34a4963d29d'
actual_sha="$(sha256sum "$source_cat" | awk '{print $1}')"
[[ "$actual_sha" == "$expected_sha" ]] || {
  printf 'ERROR: title_2d_tex.cat is not the supported clean Steam/GOG asset.\n' >&2
  printf 'Expected: %s\nActual:   %s\n' "$expected_sha" "$actual_sha" >&2
  exit 1
}

dst="$workspace/original_assets/2D/title_2d_tex.cat"
mkdir -p -- "$(dirname -- "$dst")"
if [[ -f "$dst" ]]; then
  existing_sha="$(sha256sum "$dst" | awk '{print $1}')"
  if [[ "$existing_sha" == "$expected_sha" ]]; then
    printf 'Canonical title asset already present: %s\n' "$dst"
    exit 0
  fi
  printf 'ERROR: canonical workspace title asset exists with an unexpected hash: %s\n' "$dst" >&2
  exit 1
fi

tmp="$dst.tmp.$$"
cp -- "$source_cat" "$tmp"
[[ "$(sha256sum "$tmp" | awk '{print $1}')" == "$expected_sha" ]] || {
  rm -f -- "$tmp"
  echo 'ERROR: copied title asset failed verification.' >&2
  exit 1
}
mv -f -- "$tmp" "$dst"
python3 - "$workspace/original_assets/manifest.json" "$expected_sha" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
data = {
    "type": "sv_original_assets_manifest",
    "format_version": 1,
    "assets": [
        {
            "path": "2D/title_2d_tex.cat",
            "sha256": sys.argv[2],
            "size": 13034944,
            "purpose": "canonical clean source for generated UNBURGER title footer",
        }
    ],
}
path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
printf 'Captured canonical clean title asset: %s\n' "$dst"
