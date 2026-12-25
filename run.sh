#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ -x .venv/bin/python ] && command -v ollama >/dev/null || { echo "Run 'bash setup.sh' first."; exit 1; }
source ./scripts/start_ollama.sh
exec .venv/bin/python run.py
