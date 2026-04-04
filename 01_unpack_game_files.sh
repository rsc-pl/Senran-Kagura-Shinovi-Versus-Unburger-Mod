#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
SV_PROJECT_ROOT="$SCRIPT_DIR" exec bash "$SCRIPT_DIR/Shinovi_Versus_CAT_Repacker/setup_project.sh" "$@"
