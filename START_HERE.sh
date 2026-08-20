#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

ok='[OK]'
no='[--]'

has_workspace=0
has_translation=0
has_speaker_schema=0
has_runtime=0
has_build=0
has_title_source=0
has_skip_logos=0
[[ -f "$SCRIPT_DIR/workspace/tree_manifest.json" ]] && has_workspace=1
manifest="$SCRIPT_DIR/translation/translation_manifest.json"
if [[ -f "$manifest" ]]; then
  has_translation=1
  if command -v python3 >/dev/null 2>&1 && python3 - "$manifest" <<'PY' >/dev/null 2>&1
import json, sys
d=json.load(open(sys.argv[1], encoding='utf-8'))
raise SystemExit(0 if int(d.get('format_version', 0)) >= 2 else 1)
PY
  then
    has_speaker_schema=1
  fi
fi
[[ -f "$SCRIPT_DIR/.local/jimaku_asr_runtime.env" ]] && has_runtime=1
[[ -d "$SCRIPT_DIR/build/rebuilt_game_tree" ]] && has_build=1
[[ -f "$SCRIPT_DIR/workspace/original_assets/2D/title_2d_tex.cat" ]] && has_title_source=1
[[ -f "$SCRIPT_DIR/optional/skip_startup_logos/skip_startup_logos_manifest.json" ]] && has_skip_logos=1

printf '\nSENRAN KAGURA SHINOVI VERSUS — project workflow\n\n'
if [[ -f "$SCRIPT_DIR/UNBURGER_VERSION" ]]; then
  marker_version="$(tr -d '[:space:]' < "$SCRIPT_DIR/UNBURGER_VERSION")"
  printf 'UNBURGER translation version: %s\n\n' "$marker_version"
fi
printf 'Current state:\n'
(( has_workspace ))   && printf '  %s Game files imported into workspace/\n' "$ok" || printf '  %s Game files not imported yet\n' "$no"
(( has_title_source )) && printf '  %s Canonical clean title footer source captured in workspace/\n' "$ok" || printf '  [!!] Canonical clean title footer source missing\n'
if (( has_translation && has_speaker_schema )); then
  printf '  %s Translation JSON schema v2 with speaker context\n' "$ok"
elif (( has_translation )); then
  printf '  [!!] Translation JSON files use the old schema; refresh required\n'
else
  printf '  %s Translation JSON files not created yet\n' "$no"
fi
(( has_runtime ))     && printf '  %s Jimaku ASR runtime configured\n' "$ok" || printf '  %s Jimaku ASR runtime not configured\n' "$no"
(( has_build ))       && printf '  %s Rebuilt output exists in build/rebuilt_game_tree/\n' "$ok" || printf '  %s No rebuilt output yet\n' "$no"
(( has_skip_logos ))  && printf '  %s Optional self-contained Steam/GOG No Intro component is present\n' "$ok" || printf '  [!!] Optional skip-startup-logos component is missing\n'
if (( has_skip_logos )) && command -v python3 >/dev/null 2>&1; then
  python3 - "$SCRIPT_DIR/optional/skip_startup_logos/skip_startup_logos_manifest.json" <<'PY_STATUS' || true
import json, pathlib, sys
try:
    p=pathlib.Path(sys.argv[1]); root=p.parent; data=json.load(open(p,encoding='utf-8'))
    steam=(root/'patches/steam/SKSV-NoIntro.patch').is_file()
    gog_direct=(data.get('gog_engine')=='direct_exact_bytes' and bool(data.get('gog_keep_op')))
    linux=(root/'bin/linux/xdelta3').is_file()
    windows=(root/'bin/windows/xdelta3.exe').is_file()
    print(f"  [--] No Intro: Steam delta={steam}, GOG direct keep-OP={gog_direct}, Linux xdelta3={linux}, Windows xdelta3={windows}, edition prompt first={bool(data.get('edition_prompt_before_detection'))}")
except Exception as exc:
    print(f"  [!!] Could not read No Intro manifest: {exc}")
PY_STATUS
fi

report="$SCRIPT_DIR/logs/JIMAKU_ASR_REPORT.json"
asr_complete=0
jimaku_dir="$SCRIPT_DIR/translation/jimaku"
if [[ -d "$jimaku_dir" ]] && command -v python3 >/dev/null 2>&1; then
  status_line="$(python3 - "$jimaku_dir" <<'PY'
import glob, json, os, sys
from collections import Counter
root=sys.argv[1]
counts=Counter()
records=0
for path in sorted(glob.glob(os.path.join(root, '*.json'))):
    try:
        data=json.load(open(path, encoding='utf-8'))
    except Exception:
        continue
    for record in data.get('records', []):
        if not isinstance(record, dict):
            continue
        records += 1
        counts[str(record.get('asr_status') or 'missing_status')] += 1
completed=int(counts.get('completed', 0))
unmapped=int(counts.get('unmapped_sound_event', 0))
pending=records-completed-unmapped
print(completed, pending, unmapped, records)
PY
)"
  read -r actual_completed actual_pending actual_unmapped actual_records <<<"$status_line"
  printf '  [OK] Jimaku JSON status: completed=%s, pending=%s, unmapped=%s, records=%s\n' \
    "$actual_completed" "$actual_pending" "$actual_unmapped" "$actual_records"
  if (( actual_completed >= 4921 && actual_pending == 0 && actual_unmapped == 1 && actual_records == 4922 )); then
    asr_complete=1
  fi
else
  printf '  %s Jimaku JSON status unavailable\n' "$no"
fi

# The report is retained as historical run metadata. It does not override the
# current per-record state after a schema refresh/carry-over.
if [[ -f "$report" ]] && command -v python3 >/dev/null 2>&1; then
  python3 - "$report" <<'PY'
import json, sys
p=sys.argv[1]
try:
    d=json.load(open(p, encoding='utf-8'))
    counts=d.get('final_status_counts', {})
    completed=int(counts.get('completed', 0))
    pending=sum(int(v) for k,v in counts.items() if k != 'completed' and k != 'unmapped_sound_event')
    unmapped=int(counts.get('unmapped_sound_event', 0))
    version=d.get('tool_version', '?')
    print(f"  [--] Last ASR report (historical): v{version}, completed={completed}, pending={pending}, unmapped={unmapped}")
except Exception as exc:
    print(f"  [!!] Could not read Jimaku report: {exc}")
PY
else
  printf '  %s No historical Jimaku ASR report\n' "$no"
fi

printf '\nRecommended next action:\n'
if (( ! has_workspace )); then
  printf '  ./01_unpack_game_files.sh\n'
elif (( ! has_translation )); then
  printf '  ./02_create_translation_files.sh\n'
elif (( ! has_speaker_schema )); then
  printf '  ./02_create_translation_files.sh --refresh-translation\n'
elif (( asr_complete )); then
  printf '  ./05_build_translated_game_files.sh\n'
elif (( ! has_runtime )); then
  printf '  ./03_setup_jimaku_asr.sh\n'
else
  printf '  ./04_run_jimaku_asr.sh --game-root "/path/to/Senran Kagura Shinovi Versus"\n'
fi

printf '\nMain shortcuts:\n'
printf '  01  Import/unpack clean game files\n'
printf '  02  Create translator-facing JSON files\n'
printf '  03  Configure Jimaku Qwen ASR once\n'
printf '  04  Run/resume Jimaku ASR\n'
printf '  05  Build translated game files\n'
printf '  06  Export public diff-only patch\n'
printf '  07  Apply public patch locally (includes the generated title footer)\n'
printf '  08  Validate release build and record persistent in-game QA results\n'
printf '  09  Build the end-user release ZIP (includes self-contained optional Steam/GOG No Intro)\n'
printf '      Title footer generation is integrated into 05/06; no separate marker step.\n\n'
