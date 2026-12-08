#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f ".env" && -f ".env.example" ]]; then
  cp .env.example .env
  echo "[YouJuKePing] Created .env from .env.example. Edit .env to add your LLM_API_KEY."
fi

if [[ -x ".venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
else
  PYTHON_BIN="${PYTHON:-python3}"
fi

BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  echo ""
  echo "[YouJuKePing] Shutting down services..."
  if [[ -n "$FRONTEND_PID" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
    kill "$FRONTEND_PID" 2>/dev/null || true
  fi
  if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "[YouJuKePing] Starting FastAPI backend on http://${BACKEND_HOST}:${BACKEND_PORT} ..."
PYTHONPATH="$ROOT_DIR" "$PYTHON_BIN" -m uvicorn backend.app.main:app \
  --host "$BACKEND_HOST" \
  --port "$BACKEND_PORT" &
BACKEND_PID=$!

for _ in $(seq 1 30); do
  if curl -fsS "http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health" >/dev/null 2>&1; then
    echo "[YouJuKePing] Backend health check passed: http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health"
    break
  fi
  sleep 0.5
done

if [[ -f "frontend/package.json" ]]; then
  if [[ ! -d "frontend/node_modules" ]]; then
    echo "[YouJuKePing] Installing frontend dependencies..."
    (cd frontend && npm install)
  fi
  echo "[YouJuKePing] Starting Next.js workbench on http://localhost:${FRONTEND_PORT} ..."
  (
    cd frontend
    NEXT_PUBLIC_API_BASE_URL="http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1" \
    NEXT_PUBLIC_USE_MOCK="${NEXT_PUBLIC_USE_MOCK:-false}" \
    npm run dev -- --port "$FRONTEND_PORT"
  ) &
  FRONTEND_PID=$!
else
  echo "[YouJuKePing] frontend/package.json not yet merged; running backend service only."
fi

wait
