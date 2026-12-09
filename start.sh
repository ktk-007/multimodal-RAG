#!/usr/bin/env bash
# One-command local start for macOS / Linux (no Docker needed).
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
[ -d .venv ] || "$PY" -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r backend/requirements.txt
if [ ! -f frontend/dist/index.html ]; then
  if command -v npm >/dev/null; then (cd frontend && npm ci --no-audit --no-fund && npm run build)
  else echo "npm not found: web UI not built (API still at http://localhost:8000/docs)"; fi
fi
[ -f .env ] || cp .env.example .env
PROVIDER=$(grep -E '^\s*LLM_PROVIDER=' .env | tail -1 | cut -d= -f2 || true); PROVIDER=${PROVIDER:-ollama}
MODEL=$(grep -E '^\s*LLM_MODEL=' .env | tail -1 | cut -d= -f2 || true); MODEL=${MODEL:-gemma4:e2b}
if [ "$PROVIDER" = "ollama" ]; then
  command -v ollama >/dev/null || { echo "Install Ollama from https://ollama.com/download first"; exit 1; }
  ollama list | grep -q "$MODEL" || ollama pull "$MODEL"
fi
echo "Starting on http://localhost:8000"
exec ./.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
