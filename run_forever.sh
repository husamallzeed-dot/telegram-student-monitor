#!/usr/bin/env bash
# Auto-restart watchdog loop for Termux or Linux.
# Guarantees a single supervisor instance and backs off on crash loops.
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"
mkdir -p "$APP_DIR/logs"

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

# --- Single-instance lock -------------------------------------------------
LOCK_FILE="$APP_DIR/logs/run_forever.lock"
LOCK_DIR="$APP_DIR/logs/run_forever.lockdir"
if command -v flock >/dev/null 2>&1; then
  exec 9>"$LOCK_FILE"
  if ! flock -n 9; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] نسخة أخرى من المشرف تعمل بالفعل — لن أبدأ نسخة ثانية."
    exit 0
  fi
else
  # Termux fallback when flock is unavailable: atomic mkdir + stale check.
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    OLD_PID="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
      echo "[$(date '+%Y-%m-%d %H:%M:%S')] نسخة أخرى من المشرف تعمل بالفعل (PID=$OLD_PID) — لن أبدأ نسخة ثانية."
      exit 0
    fi
    rm -rf "$LOCK_DIR"
    mkdir "$LOCK_DIR" || exit 0
  fi
  echo "$$" > "$LOCK_DIR/pid"
  trap 'rm -rf "$LOCK_DIR"' EXIT INT TERM
fi

PYTHON_BIN="python3"
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$APP_DIR/.venv/bin/python"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

export APP_VERSION="$(git -C "$APP_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"

RESTART_DELAY=5
HEARTBEAT_FILE="$APP_DIR/logs/heartbeat.json"
HEARTBEAT_STALE_SECONDS="${HEARTBEAT_STALE_SECONDS:-240}"
STARTUP_GRACE_SECONDS="${STARTUP_GRACE_SECONDS:-240}"
CHECK_INTERVAL="${CHECK_INTERVAL:-10}"
CHILD_PID=""

stop_child() {
  if [[ -n "$CHILD_PID" ]] && kill -0 "$CHILD_PID" 2>/dev/null; then
    kill -TERM "$CHILD_PID" 2>/dev/null || true
  fi
}
trap 'stop_child; rm -rf "$LOCK_DIR"; exit 0' INT TERM

heartbeat_mtime() {
  stat -c %Y "$HEARTBEAT_FILE" 2>/dev/null || stat -f %m "$HEARTBEAT_FILE" 2>/dev/null || echo 0
}

while true; do
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting student monitor (version=$APP_VERSION)..."
  date '+%Y-%m-%d %H:%M:%S' > "$APP_DIR/logs/watchdog.txt"
  START_TS="$(date +%s)"
  # 9>&- : the child must not inherit the flock fd, otherwise an orphaned
  # main.py keeps the lock after this supervisor is killed and the updated
  # supervisor exits immediately, leaving the old process in charge.
  "$PYTHON_BIN" "$APP_DIR/main.py" 9>&- &
  CHILD_PID=$!
  while kill -0 "$CHILD_PID" 2>/dev/null; do
    sleep "$CHECK_INTERVAL"
    NOW_TS="$(date +%s)"
    RUNTIME=$((NOW_TS - START_TS))
    HB_TS="$(heartbeat_mtime)"
    HB_AGE=$((NOW_TS - HB_TS))
    # A process can stay alive but wedged after a network drop. If its
    # heartbeat stops for a generous period, restart only this child;
    # the supervisor lock prevents a second copy from starting.
    if [[ "$RUNTIME" -ge "$STARTUP_GRACE_SECONDS" && "$HB_AGE" -ge "$HEARTBEAT_STALE_SECONDS" ]]; then
      echo "[$(date '+%Y-%m-%d %H:%M:%S')] Heartbeat stale (${HB_AGE}s) — restarting stuck process..."
      kill -TERM "$CHILD_PID" 2>/dev/null || true
      for _ in 1 2 3 4 5 6 7 8 9 10; do
        kill -0 "$CHILD_PID" 2>/dev/null || break
        sleep 1
      done
      kill -KILL "$CHILD_PID" 2>/dev/null || true
      break
    fi
  done
  wait "$CHILD_PID" 2>/dev/null
  EXIT_CODE=$?
  CHILD_PID=""
  END_TS="$(date +%s)"
  RUNTIME=$((END_TS - START_TS))
  if [[ "$RUNTIME" -ge 120 ]]; then
    RESTART_DELAY=5
  fi
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Stopped (code=$EXIT_CODE, ran=${RUNTIME}s). Restarting in ${RESTART_DELAY}s..."
  sleep "$RESTART_DELAY"
  if [[ "$RUNTIME" -lt 120 ]]; then
    RESTART_DELAY=$((RESTART_DELAY * 2))
    if [[ "$RESTART_DELAY" -gt 60 ]]; then
      RESTART_DELAY=60
    fi
  fi
done
