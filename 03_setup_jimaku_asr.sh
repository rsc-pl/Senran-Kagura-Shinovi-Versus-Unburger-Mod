#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec bash "$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker/init_jimaku_asr_runtime.sh" "$@"
