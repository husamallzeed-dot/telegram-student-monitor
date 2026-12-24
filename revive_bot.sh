#!/usr/bin/env bash
# Revive the monitor if Android killed Termux while the screen was locked.
# Scheduled periodically via termux-job-scheduler (Termux:API) and safe to
# run by hand: a fresh heartbeat means "leave it alone", and the
# supervisor lock in run_forever.sh prevents a second copy.
APP_DIR="${STUDENT_MONITOR_DIR:-$(cd "$(dirname "$0")" && pwd)}"
cd "$APP_DIR" 2>/dev/null || exit 0
mkdir -p "$APP_DIR/logs" 2>/dev/null || true

HEARTBEAT_FILE="$APP_DIR/logs/heartbeat.json"
FRESH_SECONDS="${REVIVE_FRESH_SECONDS:-180}"
STUCK_SECONDS="${REVIVE_STUCK_SECONDS:-600}"
NOW_TS="$(date +%s)"
HB_TS=0
if [[ -f "$HEARTBEAT_FILE" ]]; then
  HB_TS="$(stat -c %Y "$HEARTBEAT_FILE" 2>/dev/null || stat -f %m "$HEARTBEAT_FILE" 2>/dev/null || echo 0)"
fi
HB_AGE=$((NOW_TS - HB_TS))

# Healthy: heartbeat is fresh, do nothing.
if [[ "$HB_TS" -gt 0 && "$HB_AGE" -lt "$FRESH_SECONDS" ]]; then
  exit 0
fi

echo "$(date '+%Y-%m-%d %H:%M:%S') revive: heartbeat age=${HB_AGE}s — restarting monitor" >> "$APP_DIR/logs/revive.txt" 2>/dev/null || true

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock >/dev/null 2>&1 || true
fi

# A tmux session with a merely stale heartbeat may still be recovering
# (supervisor restarts a wedged child itself); only replace a session
# that has been stuck for a long time.
if command -v tmux >/dev/null 2>&1 && tmux has-session -t monitor 2>/dev/null; then
  if [[ "$HB_AGE" -lt "$STUCK_SECONDS" ]]; then
    exit 0
  fi
  tmux kill-session -t monitor 2>/dev/null || true
  sleep 2
fi

if command -v tmux >/dev/null 2>&1; then
  tmux new-session -d -s monitor "$APP_DIR/run_forever.sh" 2>/dev/null && exit 0
fi
nohup "$APP_DIR/run_forever.sh" >> "$APP_DIR/logs/revive.txt" 2>&1 &
exit 0
