#!/usr/bin/env bash
# Auto-restart watchdog loop for Termux or Linux
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

PYTHON_BIN="python3"
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$APP_DIR/.venv/bin/python"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

while true; do
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting student monitor..."
  "$PYTHON_BIN" "$APP_DIR/main.py"
  EXIT_CODE=$?
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Stopped (code=$EXIT_CODE). Restarting in 10s..."
  sleep 10
done
