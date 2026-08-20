#!/usr/bin/env bash
set -Eeuo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
EXE_NAME="SKShinoviVersus.exe"
BACKUP_SUFFIX=".UNBURGER_NOINTRO_ORIGINAL"
XDELTA="$HERE/bin/linux/xdelta3"
STEAM_PATCH="$HERE/patches/steam/SKSV-NoIntro.patch"
STEAM_SOURCE_SHA_FILE="$HERE/patches/steam/source.sha256"
STEAM_OUTPUT_SHA_FILE="$HERE/patches/steam/output.sha256"
STEAM_GAME_REL="steamapps/common/Senran Kagura Shinovi Versus"

STEAM_CLEAN_SHA="ac2750fb305b832dd29036878cc3ee7ede962586211037e8583d180d75166435"
GOG_CLEAN_SHA="eee55ff31fdba544b785df41751a245c603688aa3153ac4fd492717dbe8e3bde"
GOG_LEGACY_QA6_SHA="37f6a4eaeebf590a25abfd075b42a0479db4126177a77c931beeb8018a6189c0"
GOG_EARLY_OFF=$((0x184C10))
GOG_FINAL_OFF=$((0x1842DE))
GOG_EARLY_ORIG="e8bbfff0ff6a05e804edececff83c40433c0c3cccccccccccccccccccccccccc"
GOG_EARLY_PATCH="e8bbfff0ff6a006a02e812edecff6a0ae8fbececff83c40c33c0c3cccccccccc"
GOG_FINAL_KEEP_OP="6a0b"
GOG_FINAL_LEGACY_SKIP_OP="6a0c"

usage() {
  cat <<'TXT'
Usage:
  bash no_intro.sh
  bash no_intro.sh apply   ["/path/to/Senran Kagura Shinovi Versus"]
  bash no_intro.sh status  ["/path/to/Senran Kagura Shinovi Versus"]
  bash no_intro.sh restore ["/path/to/Senran Kagura Shinovi Versus"]

The interactive mode asks Steam or GOG first, then the action.
It searches only for the selected edition. If the selected installation cannot be
found automatically, it asks for the main game folder.
TXT
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
sha() { sha256sum -- "$1" | awk '{print $1}'; }

choose_edition() {
  local answer
  printf '\nWhich version of the game do you have?\n' >&2
  printf '  1) Steam\n' >&2
  printf '  2) GOG\n' >&2
  while true; do
    read -r -p 'Choose 1 or 2: ' answer
    case "$answer" in
      1|steam|Steam|STEAM) printf 'steam\n'; return 0 ;;
      2|gog|GOG|Gog) printf 'gog\n'; return 0 ;;
      *) printf 'Please enter 1 for Steam or 2 for GOG.\n' >&2 ;;
    esac
  done
}

choose_action() {
  local answer
  printf '\nWhat do you want to do?\n' >&2
  printf '  1) Apply No Intro\n' >&2
  printf '  2) Check status\n' >&2
  printf '  3) Restore original EXE\n' >&2
  while true; do
    read -r -p 'Choose 1, 2 or 3: ' answer
    case "$answer" in
      1) printf 'apply\n'; return 0 ;;
      2) printf 'status\n'; return 0 ;;
      3) printf 'restore\n'; return 0 ;;
      *) printf 'Please enter 1, 2 or 3.\n' >&2 ;;
    esac
  done
}

add_candidate() {
  local p="${1%/}"
  [[ -n "$p" && -f "$p/$EXE_NAME" ]] || return 0
  local x
  for x in "${CANDIDATES[@]:-}"; do [[ "$x" == "$p" ]] && return 0; done
  CANDIDATES+=("$p")
}

parse_libraryfolders() {
  local vdf="$1" line path
  [[ -f "$vdf" ]] || return 0
  while IFS= read -r line; do
    [[ "$line" =~ \"path\"[[:space:]]+\"([^\"]+)\" ]] || continue
    path="${BASH_REMATCH[1]}"
    path="${path//\\\\/\\}"
    add_candidate "$path/$STEAM_GAME_REL"
  done < "$vdf"
}

autodetect_steam() {
  CANDIDATES=()
  local roots=(
    "$HOME/.local/share/Steam"
    "$HOME/.steam/steam"
    "$HOME/.steam/root"
    "$HOME/.var/app/com.valvesoftware.Steam/data/Steam"
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"
  )
  local r lib
  for r in "${roots[@]}"; do
    [[ -d "$r" ]] || continue
    add_candidate "$r/$STEAM_GAME_REL"
    parse_libraryfolders "$r/steamapps/libraryfolders.vdf"
  done
  shopt -s nullglob
  for lib in \
    "$HOME"/SteamLibrary \
    /mnt/*/SteamLibrary \
    /media/"${USER:-user}"/*/SteamLibrary \
    /run/media/"${USER:-user}"/*/SteamLibrary; do
    [[ -d "$lib" ]] && add_candidate "$lib/$STEAM_GAME_REL"
  done
  shopt -u nullglob
  ((${#CANDIDATES[@]})) || return 1
  printf '%s\n' "${CANDIDATES[0]}"
}

autodetect_gog() {
  CANDIDATES=()
  local names=("Senran Kagura Shinovi Versus" "SENRAN KAGURA SHINOVI VERSUS")
  local n base
  for n in "${names[@]}"; do
    add_candidate "$HOME/GOG Games/$n"
    add_candidate "$HOME/Games/$n"
    add_candidate "$HOME/Games/GOG/$n"
    add_candidate "$HOME/Games/Heroic/$n"
  done
  shopt -s nullglob
  for base in /mnt/* /media/"${USER:-user}"/* /run/media/"${USER:-user}"/*; do
    [[ -d "$base" ]] || continue
    for n in "${names[@]}"; do
      add_candidate "$base/GOG Games/$n"
      add_candidate "$base/Games/$n"
      add_candidate "$base/Games/GOG/$n"
      add_candidate "$base/Games/Heroic/$n"
    done
  done
  shopt -u nullglob
  ((${#CANDIDATES[@]})) || return 1
  printf '%s\n' "${CANDIDATES[0]}"
}

resolve_game_root() {
  local edition="$1" supplied="${2:-}" found=""
  if [[ -n "$supplied" ]]; then
    supplied="${supplied%/}"
    [[ -f "$supplied/$EXE_NAME" ]] || die "$EXE_NAME not found in: $supplied"
    printf '%s\n' "$supplied"
    return 0
  fi

  if [[ "$edition" == steam ]]; then
    found="$(autodetect_steam || true)"
  else
    found="$(autodetect_gog || true)"
  fi
  if [[ -n "$found" ]]; then
    printf 'Found %s version: %s\n' "${edition^^}" "$found" >&2
    printf '%s\n' "$found"
    return 0
  fi

  [[ -t 0 ]] || die "The selected $edition installation was not found automatically and no game folder was supplied."
  printf '\nThe %s version was not found automatically.\n' "${edition^^}" >&2
  read -r -p 'Paste the main SENRAN KAGURA SHINOVI VERSUS game folder here: ' found
  found="${found%/}"
  [[ -f "$found/$EXE_NAME" ]] || die "$EXE_NAME not found in: $found"
  printf '%s\n' "$found"
}

read_expected_sha() {
  local sidecar="$1"
  [[ -f "$sidecar" ]] || return 1
  local v
  v="$(tr -d '[:space:]' < "$sidecar")"
  [[ "$v" =~ ^[0-9a-fA-F]{64}$ ]] || die "invalid SHA-256 sidecar: $sidecar"
  printf '%s\n' "${v,,}"
}

verify_sha() {
  local file="$1" expected="$2" label="$3" actual
  actual="$(sha "$file")"
  [[ "${actual,,}" == "${expected,,}" ]] || die "$label SHA-256 mismatch. Expected ${expected,,}, got ${actual,,}."
}

verify_steam_source() {
  local file="$1" expected
  expected="$(read_expected_sha "$STEAM_SOURCE_SHA_FILE")" || expected="$STEAM_CLEAN_SHA"
  verify_sha "$file" "$expected" 'Steam source EXE'
}

verify_steam_output_if_present() {
  local file="$1" expected
  [[ -f "$STEAM_OUTPUT_SHA_FILE" ]] || return 0
  expected="$(read_expected_sha "$STEAM_OUTPUT_SHA_FILE")" || return 0
  verify_sha "$file" "$expected" 'Steam patched EXE'
}

hex_at() {
  local file="$1" off="$2" count="$3"
  dd if="$file" bs=1 skip="$off" count="$count" status=none 2>/dev/null | od -An -tx1 -v | tr -d ' \n'
}

write_hex_at() {
  local file="$1" off="$2" hex="$3"
  local escaped="" i
  [[ $((${#hex}%2)) -eq 0 ]] || die 'internal hex payload length error'
  for ((i=0; i<${#hex}; i+=2)); do escaped+="\\x${hex:i:2}"; done
  printf '%b' "$escaped" | dd of="$file" bs=1 seek="$off" conv=notrunc status=none
}

gog_bytes_state() {
  local file="$1" early final
  early="$(hex_at "$file" "$GOG_EARLY_OFF" 32)"
  final="$(hex_at "$file" "$GOG_FINAL_OFF" 2)"
  if [[ "$early" == "$GOG_EARLY_ORIG" && "$final" == "$GOG_FINAL_KEEP_OP" ]]; then printf 'clean-bytes\n'; return 0; fi
  if [[ "$early" == "$GOG_EARLY_PATCH" && "$final" == "$GOG_FINAL_KEEP_OP" ]]; then printf 'patched-keep-op\n'; return 0; fi
  if [[ "$early" == "$GOG_EARLY_PATCH" && "$final" == "$GOG_FINAL_LEGACY_SKIP_OP" ]]; then printf 'legacy-qa6\n'; return 0; fi
  printf 'unknown\n'
}

gog_make_clean_backup() {
  local exe="$1" backup="$2" current_hash="$3" tmp="$4"
  if [[ -f "$backup" ]]; then
    verify_sha "$backup" "$GOG_CLEAN_SHA" 'GOG backup/source EXE'
    return 0
  fi
  if [[ "$current_hash" == "$GOG_CLEAN_SHA" ]]; then
    cp -p -- "$exe" "$backup"
    verify_sha "$backup" "$GOG_CLEAN_SHA" 'GOG backup/source EXE'
    return 0
  fi
  if [[ "$current_hash" == "$GOG_LEGACY_QA6_SHA" ]]; then
    cp -p -- "$exe" "$tmp"
    [[ "$(gog_bytes_state "$tmp")" == legacy-qa6 ]] || die 'legacy GOG QA6 byte context mismatch'
    write_hex_at "$tmp" "$GOG_EARLY_OFF" "$GOG_EARLY_ORIG"
    write_hex_at "$tmp" "$GOG_FINAL_OFF" "$GOG_FINAL_KEEP_OP"
    verify_sha "$tmp" "$GOG_CLEAN_SHA" 'reconstructed clean GOG EXE'
    mv -- "$tmp" "$backup"
    return 0
  fi
  die 'unsupported/modified GOG EXE; refusing to create a clean backup'
}

steam_status() {
  local exe_hash source_hash state='UNKNOWN / MODIFIED' backup_state='none' expected_output='' status_tmp
  exe_hash="$(sha "$EXE")"
  source_hash="$(read_expected_sha "$STEAM_SOURCE_SHA_FILE" 2>/dev/null || printf '%s\n' "$STEAM_CLEAN_SHA")"

  if [[ -f "$BACKUP" ]]; then
    if [[ "$(sha "$BACKUP")" == "$source_hash" ]]; then backup_state='verified clean'; else backup_state='INVALID'; fi
  fi

  if [[ "$exe_hash" == "$source_hash" ]]; then
    state='CLEAN — No Intro is NOT installed'
  elif expected_output="$(read_expected_sha "$STEAM_OUTPUT_SHA_FILE" 2>/dev/null || true)"; [[ -n "$expected_output" && "$exe_hash" == "$expected_output" ]]; then
    state='PATCHED — No Intro is installed'
  elif [[ "$backup_state" == 'verified clean' && -s "$STEAM_PATCH" && -f "$XDELTA" ]]; then
    chmod +x "$XDELTA" 2>/dev/null || true
    if [[ -x "$XDELTA" ]]; then
      status_tmp="${TMP}.STATUS"
      rm -f -- "$status_tmp"
      if "$XDELTA" -d -s "$BACKUP" "$STEAM_PATCH" "$status_tmp" >/dev/null 2>&1 && [[ -s "$status_tmp" ]]; then
        if [[ "$(sha "$status_tmp")" == "$exe_hash" ]]; then state='PATCHED — No Intro is installed'; fi
      fi
      rm -f -- "$status_tmp"
    fi
  fi

  printf '\n========================================\n'
  printf 'No Intro state: %s\n' "$state"
  printf '========================================\n'
  printf 'Edition: STEAM\nGame folder: %s\nEXE SHA-256: %s\n' "$ROOT" "$exe_hash"
  if [[ -f "$STEAM_PATCH" ]]; then printf 'Steam delta SHA-256: %s\n' "$(sha "$STEAM_PATCH")"; else printf 'Steam delta: MISSING\n'; fi
  printf 'Backup: %s\n' "$backup_state"
  [[ -f "$BACKUP" ]] && printf 'Backup SHA-256: %s\n' "$(sha "$BACKUP")"
}
steam_apply() {
  [[ -f "$XDELTA" ]] || die "bundled Linux xdelta3 is missing: $XDELTA"
  chmod +x "$XDELTA" 2>/dev/null || true
  [[ -x "$XDELTA" ]] || die "bundled Linux xdelta3 is not executable: $XDELTA"
  [[ -s "$STEAM_PATCH" ]] || die "Steam No Intro delta is missing or empty: $STEAM_PATCH"
  [[ "$(dd if="$STEAM_PATCH" bs=1 count=3 status=none 2>/dev/null | od -An -tx1 -v | tr -d ' \n')" == d6c3c4 ]] || die 'Steam No Intro patch is not a VCDIFF/xdelta patch.'
  rm -f -- "$TMP"
  if [[ ! -f "$BACKUP" ]]; then
    verify_steam_source "$EXE"
    cp -p -- "$EXE" "$BACKUP"
    [[ "$(sha "$EXE")" == "$(sha "$BACKUP")" ]] || die 'backup verification failed'
    printf 'Backup created: %s\n' "$BACKUP"
  else
    verify_steam_source "$BACKUP"
    printf 'Using existing original backup: %s\n' "$BACKUP"
  fi
  "$XDELTA" -d -s "$BACKUP" "$STEAM_PATCH" "$TMP"
  [[ -s "$TMP" ]] || die 'xdelta3 did not create a valid output EXE'
  verify_steam_output_if_present "$TMP"
  chmod --reference="$BACKUP" "$TMP" 2>/dev/null || true
  mv -f -- "$TMP" "$EXE"
  printf '\nPASS: No Intro applied to the Steam version.\nPatched EXE SHA-256: %s\n' "$(sha "$EXE")"
}

steam_restore() {
  [[ -f "$BACKUP" ]] || die "original backup not found: $BACKUP"
  verify_steam_source "$BACKUP"
  rm -f -- "$TMP" "$EXE"
  mv -- "$BACKUP" "$EXE"
  printf '\nPASS: original Steam EXE restored.\nEXE SHA-256: %s\n' "$(sha "$EXE")"
}

gog_status() {
  local h bytes backup_state='none'
  h="$(sha "$EXE")"; bytes="$(gog_bytes_state "$EXE")"
  if [[ -f "$BACKUP" ]]; then
    if [[ "$(sha "$BACKUP")" == "$GOG_CLEAN_SHA" ]]; then backup_state='verified clean'; else backup_state='INVALID'; fi
  fi
  printf '\n========================================\n'
  case "$h:$bytes" in
    "$GOG_CLEAN_SHA:clean-bytes") printf 'No Intro state: CLEAN — No Intro is NOT installed\n' ;;
    "$GOG_LEGACY_QA6_SHA:legacy-qa6") printf 'No Intro state: LEGACY QA6 — logos skipped, OP also skipped\n' ;;
    *:patched-keep-op)
      if [[ "$backup_state" == 'verified clean' ]]; then printf 'No Intro state: PATCHED — No Intro installed, OP preserved\n'; else printf 'No Intro state: PATCHED-LIKE — OP preserved, but clean backup is missing\n'; fi ;;
    *) printf 'No Intro state: UNKNOWN / MODIFIED\n' ;;
  esac
  printf '========================================\n'
  printf 'Edition: GOG\nGame folder: %s\nEXE SHA-256: %s\n' "$ROOT" "$h"
  printf 'Backup: %s\n' "$backup_state"
}
gog_apply() {
  local h bytes
  h="$(sha "$EXE")"; bytes="$(gog_bytes_state "$EXE")"
  if [[ "$bytes" == patched-keep-op ]]; then
    [[ -f "$BACKUP" ]] || die 'GOG EXE already has the keep-OP bytes, but the verified original backup is missing.'
    verify_sha "$BACKUP" "$GOG_CLEAN_SHA" 'GOG backup/source EXE'
    printf 'PASS: GOG No Intro (keep OP) is already installed.\n'
    return 0
  fi
  if [[ "$h" != "$GOG_CLEAN_SHA" && "$h" != "$GOG_LEGACY_QA6_SHA" ]]; then
    die 'unsupported/modified GOG EXE; refusing to patch it'
  fi
  gog_make_clean_backup "$EXE" "$BACKUP" "$h" "$TMP"
  cp -p -- "$BACKUP" "$TMP"
  [[ "$(gog_bytes_state "$TMP")" == clean-bytes ]] || die 'clean GOG byte context mismatch before patch'
  write_hex_at "$TMP" "$GOG_EARLY_OFF" "$GOG_EARLY_PATCH"
  [[ "$(gog_bytes_state "$TMP")" == patched-keep-op ]] || die 'GOG keep-OP patch verification failed'
  mv -f -- "$TMP" "$EXE"
  printf '\nPASS: No Intro applied directly to the GOG version.\n'
  printf 'Startup logos are skipped; the normal OP is preserved.\n'
  printf 'Patched EXE SHA-256: %s\n' "$(sha "$EXE")"
}

gog_restore() {
  [[ -f "$BACKUP" ]] || die "original backup not found: $BACKUP"
  verify_sha "$BACKUP" "$GOG_CLEAN_SHA" 'GOG backup/source EXE'
  rm -f -- "$TMP" "$EXE"
  mv -- "$BACKUP" "$EXE"
  printf '\nPASS: exact clean GOG EXE restored.\nEXE SHA-256: %s\n' "$(sha "$EXE")"
}

if [[ $# -gt 2 ]]; then usage >&2; exit 2; fi
[[ -t 0 ]] || die 'No interactive terminal is available to choose Steam or GOG.'
EDITION="$(choose_edition)"
if [[ $# -eq 0 ]]; then
  MODE="$(choose_action)"
else
  MODE="$1"
  case "$MODE" in apply|status|restore) ;; *) usage >&2; exit 2 ;; esac
fi
ROOT="$(resolve_game_root "$EDITION" "${2:-}")"
EXE="$ROOT/$EXE_NAME"
BACKUP="$EXE$BACKUP_SUFFIX"
TMP="$EXE.UNBURGER_NOINTRO_TMP"

if [[ "$EDITION" == steam ]]; then
  case "$MODE" in status) steam_status ;; apply) steam_apply ;; restore) steam_restore ;; esac
else
  case "$MODE" in status) gog_status ;; apply) gog_apply ;; restore) gog_restore ;; esac
fi
