#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
CONFIG_DIR="$PROJECT_DIR/.local"
CONFIG_FILE="$CONFIG_DIR/jimaku_asr_runtime.env"
REQUIREMENTS="$SCRIPT_DIR/requirements-jimaku-asr.txt"
DEFAULT_ROOT="$HOME/.local/share/shinovi-versus-jimaku-asr"

strip_quotes() {
  local value="$1"
  value="${value#\"}"; value="${value%\"}"
  value="${value#\'}"; value="${value%\'}"
  if [[ "$value" == "~/"* ]]; then value="$HOME/${value:2}"; fi
  printf '%s' "$value"
}

choose_existing_file() {
  local prompt="$1" default="$2" value
  read -r -p "$prompt [$default]: " value
  value="${value:-$default}"
  strip_quotes "$value"
}

write_config() {
  mkdir -p -- "$CONFIG_DIR"
  {
    printf 'ASR_RUNTIME_ROOT=%q\n' "$ASR_RUNTIME_ROOT"
    printf 'ASR_PYTHON=%q\n' "$ASR_PYTHON"
    printf 'ASR_MODEL=%q\n' "$ASR_MODEL"
    printf 'ASR_MODEL_ID=%q\n' "$ASR_MODEL_ID"
    printf 'VGMSTREAM_CLI=%q\n' "$VGMSTREAM_CLI"
    printf 'ASR_BATCH_SIZE=%q\n' "${ASR_BATCH_SIZE:-16}"
    printf 'ASR_DEVICE=%q\n' "${ASR_DEVICE:-cuda:0}"
    printf 'ASR_DTYPE=%q\n' "${ASR_DTYPE:-bfloat16}"
  } > "$CONFIG_FILE"
  chmod 600 "$CONFIG_FILE"
}

prepare_layout() {
  mkdir -p -- \
    "$ASR_RUNTIME_ROOT/venv" \
    "$ASR_RUNTIME_ROOT/models" \
    "$ASR_RUNTIME_ROOT/hf_home" \
    "$ASR_RUNTIME_ROOT/torch" \
    "$ASR_RUNTIME_ROOT/cache/pip" \
    "$ASR_RUNTIME_ROOT/cache/uv" \
    "$ASR_RUNTIME_ROOT/cache/xdg" \
    "$ASR_RUNTIME_ROOT/cache/python" \
    "$ASR_RUNTIME_ROOT/tmp" \
    "$ASR_RUNTIME_ROOT/logs" \
    "$ASR_RUNTIME_ROOT/tools/vgmstream" \
    "$ASR_RUNTIME_ROOT/work/audio" \
    "$ASR_RUNTIME_ROOT/home"
}

confine_environment() {
  export HOME="$ASR_RUNTIME_ROOT/home"
  export HF_HOME="$ASR_RUNTIME_ROOT/hf_home"
  export HUGGINGFACE_HUB_CACHE="$ASR_RUNTIME_ROOT/hf_home/hub"
  export TRANSFORMERS_CACHE="$ASR_RUNTIME_ROOT/hf_home/transformers"
  export TORCH_HOME="$ASR_RUNTIME_ROOT/torch"
  export XDG_CACHE_HOME="$ASR_RUNTIME_ROOT/cache/xdg"
  export PIP_CACHE_DIR="$ASR_RUNTIME_ROOT/cache/pip"
  export UV_CACHE_DIR="$ASR_RUNTIME_ROOT/cache/uv"
  export TMPDIR="$ASR_RUNTIME_ROOT/tmp"
  export PYTHONPYCACHEPREFIX="$ASR_RUNTIME_ROOT/cache/python"
  export PYTHONNOUSERSITE=1
  mkdir -p -- "$HOME" "$HF_HOME" "$TORCH_HOME" "$XDG_CACHE_HOME" "$PIP_CACHE_DIR" "$UV_CACHE_DIR" "$TMPDIR" "$PYTHONPYCACHEPREFIX"
}

install_vgmstream() {
  local archive="$ASR_RUNTIME_ROOT/tmp/vgmstream-linux-cli.tar.gz"
  local target="$ASR_RUNTIME_ROOT/tools/vgmstream"
  echo "Downloading the official vgmstream Linux CLI into the isolated runtime..."
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 -o "$archive" \
      "https://github.com/vgmstream/vgmstream-releases/releases/download/nightly/vgmstream-linux-cli.tar.gz"
  elif command -v wget >/dev/null 2>&1; then
    wget -O "$archive" \
      "https://github.com/vgmstream/vgmstream-releases/releases/download/nightly/vgmstream-linux-cli.tar.gz"
  else
    echo "ERROR: curl or wget is required to download vgmstream." >&2
    exit 1
  fi
  rm -rf -- "$target"
  mkdir -p -- "$target"
  tar -xzf "$archive" -C "$target"
  VGMSTREAM_CLI="$(find "$target" -type f -name 'vgmstream-cli' -print -quit)"
  if [[ -z "$VGMSTREAM_CLI" ]]; then
    echo "ERROR: downloaded archive did not contain vgmstream-cli." >&2
    exit 1
  fi
  chmod +x "$VGMSTREAM_CLI"
}

select_model() {
  local choice model_id local_path
  echo
  echo "Select the ASR model:"
  echo "  1) Qwen3-ASR-1.7B (recommended)"
  echo "  2) Qwen3-ASR-0.6B (smaller/faster)"
  echo "  3) Existing local Qwen3-ASR model"
  read -r -p "Choice [1]: " choice
  choice="${choice:-1}"
  case "$choice" in
    1) model_id="Qwen/Qwen3-ASR-1.7B" ;;
    2) model_id="Qwen/Qwen3-ASR-0.6B" ;;
    3)
      read -r -p "Path to the existing local model: " local_path
      local_path="$(strip_quotes "$local_path")"
      ASR_MODEL="$(realpath -e -- "$local_path")"
      [[ -f "$ASR_MODEL/config.json" ]] || { echo "ERROR: model config.json not found: $ASR_MODEL" >&2; exit 1; }
      read -r -p "Portable model identifier [$(basename -- "$ASR_MODEL")]: " ASR_MODEL_ID
      ASR_MODEL_ID="${ASR_MODEL_ID:-$(basename -- "$ASR_MODEL")}"
      return
      ;;
    *) echo "ERROR: invalid model choice." >&2; exit 2 ;;
  esac
  ASR_MODEL="$ASR_RUNTIME_ROOT/models/${model_id##*/}"
  ASR_MODEL_ID="$model_id"
  echo "Downloading $model_id to $ASR_MODEL ..."
  "$ASR_PYTHON" - "$model_id" "$ASR_MODEL" <<'PY'
from huggingface_hub import snapshot_download
import sys
snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2])
PY
}

echo "Shinovi Versus Jimaku Qwen3-ASR runtime initialization"
echo
echo "  1) Create a new runtime in a directory selected by the user"
echo "  2) Create a new runtime in the default HOME location"
echo "  3) Reuse an existing compatible Qwen3-ASR runtime"
read -r -p "Choice [1]: " MODE
MODE="${MODE:-1}"

case "$MODE" in
  1)
    read -r -p "Runtime directory: " INPUT_ROOT
    INPUT_ROOT="$(strip_quotes "$INPUT_ROOT")"
    [[ -n "$INPUT_ROOT" ]] || { echo "ERROR: runtime directory is empty." >&2; exit 1; }
    ASR_RUNTIME_ROOT="$(realpath -m -- "$INPUT_ROOT")"
    ;;
  2)
    ASR_RUNTIME_ROOT="$DEFAULT_ROOT"
    ;;
  3)
    read -r -p "Existing runtime root: " INPUT_ROOT
    INPUT_ROOT="$(strip_quotes "$INPUT_ROOT")"
    ASR_RUNTIME_ROOT="$(realpath -e -- "$INPUT_ROOT")"
    ;;
  *) echo "ERROR: invalid choice." >&2; exit 2 ;;
esac

prepare_layout
confine_environment

if [[ "$MODE" == 3 ]]; then
  mapfile -t PYTHON_CANDIDATES < <(find "$ASR_RUNTIME_ROOT" -maxdepth 5 \( -type f -o -type l \) -path '*/venv/bin/python' -print | sort)
  if (( ${#PYTHON_CANDIDATES[@]} == 0 )); then
    echo "ERROR: no venv/bin/python found under $ASR_RUNTIME_ROOT" >&2
    exit 1
  fi
  echo "Detected Python environments:"
  for i in "${!PYTHON_CANDIDATES[@]}"; do printf '  %d) %s\n' "$((i+1))" "${PYTHON_CANDIDATES[$i]}"; done
  read -r -p "Python choice [1]: " PICK
  PICK="${PICK:-1}"
  [[ "$PICK" =~ ^[0-9]+$ ]] && (( PICK >= 1 && PICK <= ${#PYTHON_CANDIDATES[@]} )) || { echo "ERROR: invalid Python choice." >&2; exit 2; }
  ASR_PYTHON="${PYTHON_CANDIDATES[$((PICK-1))]}"
  "$ASR_PYTHON" -c 'import qwen_asr, torch; print("Qwen runtime OK; torch", torch.__version__)'

  mapfile -t MODEL_CANDIDATES < <(find "$ASR_RUNTIME_ROOT" -maxdepth 8 -type f -name config.json -path '*qwen*asr*' -printf '%h\n' | sort -u)
  DEFAULT_MODEL="${MODEL_CANDIDATES[0]:-}"
  ASR_MODEL="$(choose_existing_file 'Local Qwen3-ASR model directory' "$DEFAULT_MODEL")"
  ASR_MODEL="$(realpath -e -- "$ASR_MODEL")"
  [[ -f "$ASR_MODEL/config.json" ]] || { echo "ERROR: model config.json not found." >&2; exit 1; }
  read -r -p "Portable model identifier [$(basename -- "$ASR_MODEL")]: " ASR_MODEL_ID
  ASR_MODEL_ID="${ASR_MODEL_ID:-$(basename -- "$ASR_MODEL")}"
else
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.12 "$ASR_RUNTIME_ROOT/venv"
    ASR_PYTHON="$ASR_RUNTIME_ROOT/venv/bin/python"
    uv pip install --python "$ASR_PYTHON" -r "$REQUIREMENTS"
  else
    PY312="$(command -v python3.12 || true)"
    [[ -n "$PY312" ]] || { echo "ERROR: Python 3.12 or uv is required." >&2; exit 1; }
    "$PY312" -m venv "$ASR_RUNTIME_ROOT/venv"
    ASR_PYTHON="$ASR_RUNTIME_ROOT/venv/bin/python"
    "$ASR_PYTHON" -m pip install --upgrade pip
    "$ASR_PYTHON" -m pip install -r "$REQUIREMENTS"
  fi
  select_model
fi

if command -v vgmstream-cli >/dev/null 2>&1; then
  SYSTEM_VGMSTREAM="$(command -v vgmstream-cli)"
else
  SYSTEM_VGMSTREAM=""
fi
if [[ -x "$ASR_RUNTIME_ROOT/tools/vgmstream/vgmstream-cli" ]]; then
  VGMSTREAM_CLI="$ASR_RUNTIME_ROOT/tools/vgmstream/vgmstream-cli"
elif [[ -n "$SYSTEM_VGMSTREAM" ]]; then
  read -r -p "Use system vgmstream-cli at $SYSTEM_VGMSTREAM? [Y/n]: " USE_SYSTEM
  case "${USE_SYSTEM:-Y}" in
    n|N|no|NO) install_vgmstream ;;
    *) VGMSTREAM_CLI="$SYSTEM_VGMSTREAM" ;;
  esac
else
  install_vgmstream
fi

ASR_BATCH_SIZE=16
ASR_DEVICE="cuda:0"
ASR_DTYPE="bfloat16"
write_config

cat <<EOF

Runtime initialized successfully.

Runtime root:
  $ASR_RUNTIME_ROOT
Python:
  $ASR_PYTHON
Model path:
  $ASR_MODEL
Model identifier stored in translation JSON:
  $ASR_MODEL_ID
vgmstream:
  $VGMSTREAM_CLI
Project configuration:
  $CONFIG_FILE

All runtime caches, temporary files, models and the virtual environment are
contained under the runtime root. The user's normal HOME is not used by ASR.
EOF
