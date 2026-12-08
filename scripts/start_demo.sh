#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# Prefer standard Homebrew/system Node over hardened .app-bundled Node binaries on macOS
if [[ "$(command -v node || true)" == *".app/Contents/"* ]]; then
  for candidate_bin in "/opt/homebrew/bin" "/usr/local/bin"; do
    if [[ -x "${candidate_bin}/node" ]]; then
      export PATH="${candidate_bin}:$PATH"
      break
    fi
  done
fi

if [[ ! -f ".env" && -f ".env.example" ]]; then
  cp .env.example .env
  echo "[YouJuKePing] Created .env from .env.example. Edit .env to add your LLM_API_KEY."
fi

if [[ -x ".venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
else
  PYTHON_BIN="${PYTHON:-python3}"
fi

# Resolve BACKEND_HOST and BACKEND_PORT directly via BackendConfig.from_env() so .env is honored
RESOLVED_BINDING="$(PYTHONPATH="$ROOT_DIR" "$PYTHON_BIN" -c '
from backend.app.config import BackendConfig
cfg = BackendConfig.from_env()
print(cfg.host)
print(cfg.port)
')"
BACKEND_HOST="$(printf '%s\n' "$RESOLVED_BINDING" | sed -n '1p')"
BACKEND_PORT="$(printf '%s\n' "$RESOLVED_BINDING" | sed -n '2p')"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
FRONTEND_INTERNAL_PORT="${FRONTEND_INTERNAL_PORT:-$((FRONTEND_PORT + 1))}"
if [[ "$FRONTEND_INTERNAL_PORT" == "$BACKEND_PORT" ]]; then
  FRONTEND_INTERNAL_PORT=$((FRONTEND_INTERNAL_PORT + 1))
fi

if [[ "$BACKEND_HOST" == "0.0.0.0" || "$BACKEND_HOST" == "::" ]]; then
  PROBE_HOST="127.0.0.1"
else
  PROBE_HOST="$BACKEND_HOST"
fi

BACKEND_PID=""
FRONTEND_PID=""
PROXY_PID=""

cleanup() {
  local exit_code=$?
  trap - EXIT INT TERM
  echo ""
  echo "[YouJuKePing] Shutting down services..."
  for pid_var in "$PROXY_PID" "$FRONTEND_PID" "$BACKEND_PID"; do
    if [[ -n "$pid_var" ]] && kill -0 "$pid_var" 2>/dev/null; then
      kill "$pid_var" 2>/dev/null || true
      wait "$pid_var" 2>/dev/null || true
    fi
  done
  exit "$exit_code"
}
trap cleanup EXIT INT TERM

echo "[YouJuKePing] Starting FastAPI backend on http://${BACKEND_HOST}:${BACKEND_PORT} ..."
PYTHONPATH="$ROOT_DIR" "$PYTHON_BIN" -m uvicorn backend.app.main:app \
  --host "$BACKEND_HOST" \
  --port "$BACKEND_PORT" &
BACKEND_PID=$!

BACKEND_READY=0
for _ in $(seq 1 40); do
  if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "[YouJuKePing] ERROR: Backend process exited before becoming healthy." >&2
    wait "$BACKEND_PID" || exit 1
    exit 1
  fi
  if curl -fsS "http://${PROBE_HOST}:${BACKEND_PORT}/api/v1/health" >/dev/null 2>&1; then
    BACKEND_READY=1
    echo "[YouJuKePing] Backend health check passed: http://${PROBE_HOST}:${BACKEND_PORT}/api/v1/health"
    break
  fi
  sleep 0.5
done

if [[ "$BACKEND_READY" -ne 1 ]]; then
  echo "[YouJuKePing] ERROR: Backend readiness timed out at http://${PROBE_HOST}:${BACKEND_PORT}/api/v1/health" >&2
  exit 1
fi

if [[ -f "frontend/package.json" ]]; then
  if [[ ! -d "frontend/node_modules" ]]; then
    echo "[YouJuKePing] Installing frontend dependencies..."
    (cd frontend && npm install)
  fi
  echo "[YouJuKePing] Starting internal Next.js upstream on http://127.0.0.1:${FRONTEND_INTERNAL_PORT} ..."
  (
    cd frontend
    NEXT_PUBLIC_API_BASE_URL="/api/v1" \
    NEXT_PUBLIC_USE_MOCK="${NEXT_PUBLIC_USE_MOCK:-false}" \
    npm run dev -- --webpack --hostname 127.0.0.1 --port "$FRONTEND_INTERNAL_PORT"
  ) &
  FRONTEND_PID=$!

  echo "[YouJuKePing] Starting unified same-origin workbench gateway on http://${PROBE_HOST}:${FRONTEND_PORT} ..."
  YJK_BACKEND_UPSTREAM="http://${PROBE_HOST}:${BACKEND_PORT}" \
  YJK_FRONTEND_UPSTREAM="http://127.0.0.1:${FRONTEND_INTERNAL_PORT}" \
  PYTHONPATH="$ROOT_DIR" "$PYTHON_BIN" -m uvicorn backend.app.dev_proxy:app \
    --host "$BACKEND_HOST" \
    --port "$FRONTEND_PORT" &
  PROXY_PID=$!

  echo "[YouJuKePing] Open Workbench in browser: http://${PROBE_HOST}:${FRONTEND_PORT}"

  while true; do
    for pid_var in "$BACKEND_PID" "$FRONTEND_PID" "$PROXY_PID"; do
      if ! kill -0 "$pid_var" 2>/dev/null; then
        wait "$pid_var"
        exit $?
      fi
    done
    sleep 1
  done
else
  echo "[YouJuKePing] frontend/package.json not yet merged; running backend service only."
  wait "$BACKEND_PID"
fi
