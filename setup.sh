#!/usr/bin/env bash
# One-time setup (needs internet). Safe to run again. Ubuntu/Debian, including WSL.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
MODEL="qwen3:8b"

echo "[1/4] System packages"
sudo apt-get update || echo "Warning: apt update had errors, continuing"
sudo apt-get install -y curl zstd python3-venv tesseract-ocr poppler-utils libxcb-cursor0

echo "[2/4] Python virtual environment"
[ -x .venv/bin/pip ] || python3 -m venv --clear .venv
.venv/bin/pip install -r requirements.txt

echo "[3/4] Ollama"
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
source ./scripts/start_ollama.sh

echo "[4/4] Model $MODEL (about 5 GB the first time)"
ollama pull "$MODEL"

echo "Setup complete. Start the app with: bash run.sh"
