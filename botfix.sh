#!/usr/bin/env bash
# botfix — one command that diagnoses and repairs a stuck bot by itself:
# kills only this app's stuck processes, clears locks/stale heartbeat,
# restarts in tmux, waits patiently (weak internet + many accounts),
# and shows the real last error if startup truly fails.
# Never touches sessions, accounts, .env, database, or keywords.
set -uo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR" || exit 1
mkdir -p "$APP_DIR/logs"

PYTHON_BIN="python3"
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$APP_DIR/.venv/bin/python"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

WAIT_SECONDS="${BOTFIX_WAIT_SECONDS:-300}"
echo "🔧 botfix: فحص وإصلاح البوت..."

app_pids() {
  "$PYTHON_BIN" - "$APP_DIR" <<'PY'
import os, sys
from pathlib import Path
app_dir = sys.argv[1]
me = os.getpid()
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit() or int(proc.name) == me:
        continue
    try:
        cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
        cwd = os.readlink(proc / "cwd")
    except OSError:
        continue
    if ("main.py" in cmd or "run_forever.sh" in cmd) and (app_dir in cmd or cwd == app_dir):
        print(proc.name)
PY
}

# Healthy already? Fresh heartbeat + live pid + running/connecting phase.
HEALTHY="$("$PYTHON_BIN" - <<'PY' 2>/dev/null || echo ""
import json, os
from datetime import datetime, timezone
from pathlib import Path
try:
    d = json.loads(Path("logs/heartbeat.json").read_text(encoding="utf-8"))
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(str(d["timestamp"]))).total_seconds()
    os.kill(int(d["pid"]), 0)
    phase_age = float(d.get("phase_age_seconds") or 0)
    if age < 30 and d.get("phase") in ("running", "connecting", "loading_accounts", "starting") and phase_age < 600:
        acc = d.get("accounts") or []
        print(f"{d.get('phase')} {sum(1 for x in acc if x.get('connected'))}/{len(acc)}")
except Exception:
    pass
PY
)"
if [[ -n "$HEALTHY" && "${BOTFIX_FORCE:-}" != "1" ]]; then
  echo "✅ البوت حي أصلًا (الحالة: $HEALTHY) — لا حاجة لإعادة تشغيل."
  bash "$APP_DIR/check_status.sh" || true
  exit 0
fi

echo "⚠️ البوت عالق/ميت — إعادة تشغيل نظيفة (جلساتك وبياناتك محفوظة)..."
tmux kill-session -t monitor 2>/dev/null || true
for pid in $(app_pids); do kill -TERM "$pid" 2>/dev/null || true; done
for _ in $(seq 1 10); do [[ -z "$(app_pids)" ]] && break; sleep 1; done
if [[ -n "$(app_pids)" ]]; then
  for pid in $(app_pids); do kill -KILL "$pid" 2>/dev/null || true; done
  sleep 2
fi
rm -rf "$APP_DIR/logs/run_forever.lockdir"
rm -f "$APP_DIR/logs/run_forever.lock" "$APP_DIR"/logs/heartbeat.json.*.tmp
if [[ -f "$APP_DIR/logs/heartbeat.json" ]]; then
  mv "$APP_DIR/logs/heartbeat.json" "$APP_DIR/logs/heartbeat.stale.json" 2>/dev/null || rm -f "$APP_DIR/logs/heartbeat.json"
fi
chmod +x "$APP_DIR/run_forever.sh" "$APP_DIR/check_status.sh" 2>/dev/null || true
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock || true; fi

START_EPOCH="$(date +%s)"
if command -v tmux >/dev/null 2>&1; then
  tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"
else
  nohup "$APP_DIR/run_forever.sh" >> "$APP_DIR/logs/revive.txt" 2>&1 &
fi

echo "⏳ انتظار بدء البوت (حتى $((WAIT_SECONDS / 60)) دقائق للنت الضعيف والحسابات)..."
DEADLINE=$((START_EPOCH + WAIT_SECONDS))
RESULT=""
while [[ "$(date +%s)" -lt "$DEADLINE" ]]; do
  RESULT="$("$PYTHON_BIN" - "$START_EPOCH" <<'PY' 2>/dev/null || echo ""
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
epoch = int(sys.argv[1])
try:
    d = json.loads(Path("logs/heartbeat.json").read_text(encoding="utf-8"))
    ts = datetime.fromisoformat(str(d["timestamp"]))
    age = (datetime.now(timezone.utc) - ts).total_seconds()
    os.kill(int(d["pid"]), 0)
    if ts.timestamp() >= epoch - 5 and age < 30 and d.get("phase") != "failed":
        acc = d.get("accounts") or []
        print(f"{d.get('phase') or 'running'} {sum(1 for x in acc if x.get('connected'))}/{len(acc)} {d.get('version') or ''}")
except Exception:
    pass
PY
)"
  [[ -n "$RESULT" ]] && break
  sleep 3
done

if [[ -n "$RESULT" ]]; then
  echo "✅ اشتغل البوت (الحالة والحسابات والنسخة: $RESULT)"
  echo "إن كانت الحسابات 0 الآن فالنت ضعيف، وسيعيد الربط وحده دون إيقاف."
  bash "$APP_DIR/check_status.sh" || true
  exit 0
fi

echo "❌ لم يبدأ البوت. آخر خطأ حقيقي:"
if [[ -f "$APP_DIR/logs/last_error.txt" ]]; then
  tail -n 25 "$APP_DIR/logs/last_error.txt"
elif [[ -f "$APP_DIR/logs/main.log" ]]; then
  tail -n 25 "$APP_DIR/logs/main.log"
else
  echo "لا يوجد سجل خطأ بعد — أرسل صورة هذه الشاشة."
fi
exit 1
