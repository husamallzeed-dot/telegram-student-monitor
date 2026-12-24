#!/usr/bin/env bash
# Auto-restart watchdog loop for Termux or Linux.
# Guarantees a single supervisor instance and backs off on crash loops.
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"
mkdir -p "$APP_DIR/logs"

WAKE_LOCK_FILE="$APP_DIR/logs/wake_lock.txt"
WAKE_LOCK_INTERVAL="${WAKE_LOCK_INTERVAL:-30}"
LAST_WAKE_LOCK_TS=0

renew_wake_lock() {
  local now_ts status
  now_ts="$(date +%s)"
  if command -v termux-wake-lock >/dev/null 2>&1; then
    if termux-wake-lock >/dev/null 2>&1; then
      status="active"
    else
      status="failed"
    fi
  else
    status="unavailable"
  fi
  printf '%s %s\n' "$now_ts" "$status" > "$WAKE_LOCK_FILE" 2>/dev/null || true
  LAST_WAKE_LOCK_TS="$now_ts"
}

# Android may drop the lock while the screen is off; renew it periodically
# from the supervisor instead of trusting the one call made at startup.
renew_wake_lock

# Ongoing notification: Android is far less likely to kill Termux while
# it shows a persistent notification, and the user can see the bot is
# alive with the screen locked. Renewed periodically, alert-once so it
# never buzzes on renewal.
NOTIFY_INTERVAL="${NOTIFY_INTERVAL:-300}"
LAST_NOTIFY_TS=0
renew_notification() {
  local now_ts
  now_ts="$(date +%s)"
  LAST_NOTIFY_TS="$now_ts"
  if command -v termux-notification >/dev/null 2>&1; then
    termux-notification --id student-monitor --ongoing --alert-once \
      --priority high --title "بوت مراقبة الطلاب يعمل" \
      --content "يراقب المجموعات الآن — لا تغلق Termux من التطبيقات الحديثة" \
      >/dev/null 2>&1 || true
  fi
}
renew_notification

# Periodic revive job (Termux:API job scheduler): if Android kills the
# whole Termux process tree while the screen is locked, nothing inside
# Termux can restart itself — the scheduled job is what brings it back,
# and on return the bot sends missed requests in order while live
# messages go out immediately. Persisted so it survives reboots too.
REVIVE_JOB_FILE="$APP_DIR/logs/revive_job.txt"
schedule_revive_job() {
  local status
  chmod +x "$APP_DIR/revive_bot.sh" 2>/dev/null || true
  if command -v termux-job-scheduler >/dev/null 2>&1; then
    if termux-job-scheduler --job-id 7717 --period-ms 900000 \
        --persisted true --script "$APP_DIR/revive_bot.sh" >/dev/null 2>&1; then
      status="active"
    else
      status="failed"
    fi
  else
    status="unavailable"
  fi
  printf '%s %s\n' "$(date +%s)" "$status" > "$REVIVE_JOB_FILE" 2>/dev/null || true
}
schedule_revive_job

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
HEARTBEAT_STALE_SECONDS="${HEARTBEAT_STALE_SECONDS:-90}"
STARTUP_GRACE_SECONDS="${STARTUP_GRACE_SECONDS:-660}"
CHECK_INTERVAL="${CHECK_INTERVAL:-5}"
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
  renew_wake_lock
  renew_notification
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting student monitor (version=$APP_VERSION)..."
  date '+%Y-%m-%d %H:%M:%S' > "$APP_DIR/logs/watchdog.txt"
  START_TS="$(date +%s)"
  # 9>&- : the child must not inherit the flock fd, otherwise an orphaned
  # main.py keeps the lock after this supervisor is killed and the updated
  # supervisor exits immediately, leaving the old process in charge.
  # Capture output so a startup crash leaves a real traceback on disk
  # (tmux scrollback alone proved useless). Rotate once when large.
  if [[ -f "$APP_DIR/logs/main.log" ]] && [[ "$(stat -c %s "$APP_DIR/logs/main.log" 2>/dev/null || echo 0)" -gt 5242880 ]]; then
    mv "$APP_DIR/logs/main.log" "$APP_DIR/logs/main.log.old" 2>/dev/null || true
  fi
  "$PYTHON_BIN" -u "$APP_DIR/main.py" >> "$APP_DIR/logs/main.log" 2>&1 9>&- &
  CHILD_PID=$!
  # Proof of life from the first second, before Python imports finish:
  # main.py's heartbeat thread takes over within seconds. Written once
  # here only, so a wedged child still goes stale and gets restarted.
  "$PYTHON_BIN" - "$CHILD_PID" "$APP_VERSION" "$HEARTBEAT_FILE" <<'PY' 2>/dev/null || true
import json, sys
from datetime import datetime, timezone
from pathlib import Path
pid, version, path = int(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
payload = {"timestamp": datetime.now(timezone.utc).isoformat(), "pid": pid,
           "version": version, "phase": "starting", "phase_age_seconds": 0,
           "owner_chat_id": "", "paused": False, "accounts_active": 0, "accounts": []}
tmp = path.with_name(f"heartbeat.json.{pid}.tmp")
tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
tmp.replace(path)
PY
  while kill -0 "$CHILD_PID" 2>/dev/null; do
    sleep "$CHECK_INTERVAL"
    NOW_TS="$(date +%s)"
    if [[ $((NOW_TS - LAST_WAKE_LOCK_TS)) -ge "$WAKE_LOCK_INTERVAL" ]]; then
      renew_wake_lock
    fi
    if [[ $((NOW_TS - LAST_NOTIFY_TS)) -ge "$NOTIFY_INTERVAL" ]]; then
      renew_notification
    fi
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
