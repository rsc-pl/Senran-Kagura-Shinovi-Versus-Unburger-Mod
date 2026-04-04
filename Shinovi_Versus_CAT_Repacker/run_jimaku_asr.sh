#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
CONFIG_FILE="$PROJECT_DIR/.local/jimaku_asr_runtime.env"
TRANSLATION_DIR="$PROJECT_DIR/translation"
PROJECT_LOG_DIR="$PROJECT_DIR/logs"

[[ -f "$CONFIG_FILE" ]] || {
  echo "ERROR: ASR runtime is not initialized." >&2
  echo "Run: bash \"$SCRIPT_DIR/init_jimaku_asr_runtime.sh\"" >&2
  exit 1
}
# shellcheck disable=SC1090
source "$CONFIG_FILE"

strip_quotes() {
  local value="$1"
  value="${value#\"}"; value="${value%\"}"
  value="${value#\'}"; value="${value%\'}"
  if [[ "$value" == "~/"* ]]; then value="$ORIGINAL_HOME/${value:2}"; fi
  printf '%s' "$value"
}

ORIGINAL_HOME="$HOME"
GAME_ROOT=""
EXTRA_ARGS=()
while (( $# )); do
  case "$1" in
    --game-root)
      [[ $# -ge 2 ]] || { echo "ERROR: --game-root requires a path." >&2; exit 2; }
      GAME_ROOT="$2"; shift 2 ;;
    --map-only|--force)
      EXTRA_ARGS+=("$1"); shift ;;
    --batch-size)
      [[ $# -ge 2 ]] || { echo "ERROR: --batch-size requires a number." >&2; exit 2; }
      ASR_BATCH_SIZE="$2"; shift 2 ;;
    *) echo "ERROR: unknown option: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$GAME_ROOT" ]]; then
  read -r -p "Path to the Shinovi Versus game directory: " GAME_ROOT
fi
GAME_ROOT="$(strip_quotes "$GAME_ROOT")"
GAME_ROOT="$(realpath -e -- "$GAME_ROOT")"
[[ -d "$GAME_ROOT/sound" ]] || { echo "ERROR: game sound directory not found: $GAME_ROOT/sound" >&2; exit 1; }
[[ -d "$TRANSLATION_DIR/jimaku" ]] || { echo "ERROR: translation/jimaku does not exist; run ./02_create_translation_files.sh --refresh-translation first." >&2; exit 1; }

# Confine every runtime/cache path. Even HOME is redirected for this process so
# third-party libraries cannot create dotfiles in the user's actual HOME.
export HOME="$ASR_RUNTIME_ROOT/home"
export HF_HOME="$ASR_RUNTIME_ROOT/hf_home"
export HUGGINGFACE_HUB_CACHE="$ASR_RUNTIME_ROOT/hf_home/hub"
export TORCH_HOME="$ASR_RUNTIME_ROOT/torch"
export XDG_CACHE_HOME="$ASR_RUNTIME_ROOT/cache/xdg"
export PIP_CACHE_DIR="$ASR_RUNTIME_ROOT/cache/pip"
export UV_CACHE_DIR="$ASR_RUNTIME_ROOT/cache/uv"
export TMPDIR="$ASR_RUNTIME_ROOT/tmp"
export PYTHONPYCACHEPREFIX="$ASR_RUNTIME_ROOT/cache/python"
export PYTHONNOUSERSITE=1
mkdir -p -- "$HOME" "$HF_HOME" "$TORCH_HOME" "$XDG_CACHE_HOME" "$PIP_CACHE_DIR" "$UV_CACHE_DIR" "$TMPDIR" "$PYTHONPYCACHEPREFIX" "$ASR_RUNTIME_ROOT/work/audio" "$ASR_RUNTIME_ROOT/logs" "$PROJECT_LOG_DIR"

ASR_MODEL_ID=${ASR_MODEL_ID:-$(basename -- "$ASR_MODEL")}

ARGS=(
  "$GAME_ROOT"
  "$TRANSLATION_DIR"
  --work-dir "$ASR_RUNTIME_ROOT/work"
  --model "$ASR_MODEL"
  --model-id "$ASR_MODEL_ID"
  --batch-size "$ASR_BATCH_SIZE"
  --device "$ASR_DEVICE"
  --dtype "$ASR_DTYPE"
  --report "$PROJECT_LOG_DIR/JIMAKU_ASR_REPORT.json"
)
if [[ " ${EXTRA_ARGS[*]} " != *" --map-only "* ]]; then
  ARGS+=(--vgmstream "$VGMSTREAM_CLI")
fi
ARGS+=("${EXTRA_ARGS[@]}")

exec "$ASR_PYTHON" "$SCRIPT_DIR/sv_jimaku_asr.py" "${ARGS[@]}"
