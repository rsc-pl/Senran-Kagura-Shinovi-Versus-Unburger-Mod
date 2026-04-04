#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'USAGE'
Usage:
  bash verify_text_tree.sh GAME_ROOT WORKSPACE REBUILT_TREE [REPORT_FILE]

The script verifies every archive and passthrough file listed in
WORKSPACE/tree_manifest.json. It does not modify the game directory.
USAGE
}

if [[ $# -lt 3 || $# -gt 4 ]]; then
    usage >&2
    exit 2
fi

game_root="$1"
workspace="$2"
rebuilt_root="$3"
report_file="${4:-$rebuilt_root/SV_FULL_ROUNDTRIP_REPORT.json}"

python3 - "$game_root" "$workspace" "$rebuilt_root" "$report_file" <<'PY'
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


game = Path(sys.argv[1]).resolve()
workspace = Path(sys.argv[2]).resolve()
rebuilt = Path(sys.argv[3]).resolve()
report_path = Path(sys.argv[4]).resolve()
manifest_path = workspace / 'tree_manifest.json'

if not manifest_path.is_file():
    raise SystemExit(f'ERROR: missing {manifest_path}')

manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
paths: list[str] = []
paths.extend(item['path'] for item in manifest.get('archives', []))
paths.extend(item['path'] for item in manifest.get('passthrough_files', []))

results = []
all_identical = True
for rel in paths:
    original = game / rel
    output = rebuilt / rel
    item = {
        'path': rel,
        'original_exists': original.is_file(),
        'rebuilt_exists': output.is_file(),
    }
    if original.is_file() and output.is_file():
        item['original_size'] = original.stat().st_size
        item['rebuilt_size'] = output.stat().st_size
        item['original_sha256'] = sha256(original)
        item['rebuilt_sha256'] = sha256(output)
        item['byte_identical'] = (
            item['original_size'] == item['rebuilt_size']
            and original.read_bytes() == output.read_bytes()
        )
    else:
        item['byte_identical'] = False
    all_identical = all_identical and bool(item['byte_identical'])
    results.append(item)

report = {
    'type': 'sv_full_roundtrip_report',
    'game_root': str(game),
    'workspace': str(workspace),
    'rebuilt_tree': str(rebuilt),
    'checked_files': len(results),
    'all_byte_identical': all_identical,
    'results': results,
}
report_path.parent.mkdir(parents=True, exist_ok=True)
report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')

for item in results:
    status = 'OK' if item['byte_identical'] else 'FAIL'
    print(f'[{status}] {item["path"]}')
print(f'Checked files: {len(results)}')
print(f'All byte-identical: {"YES" if all_identical else "NO"}')
print(f'Report: {report_path}')
raise SystemExit(0 if all_identical else 1)
PY
