#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/3] Creating Python virtual environment (.venv)..."
python3 -m venv .venv

echo "[2/3] Installing Python dependencies (Pillow, fonttools)..."
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

echo "[3/3] Running painting-cinema-v1 doctor..."
python scripts/pipeline.py doctor

echo ""
echo "[OK] Standalone setup complete!"
echo "Activate with: source .venv/bin/activate"
