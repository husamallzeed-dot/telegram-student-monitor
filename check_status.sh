#!/usr/bin/env bash
# Quick health check: heartbeat age, process, tmux, and every account.
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

PYTHON_BIN="python3"
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$APP_DIR/.venv/bin/python"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

if command -v tmux >/dev/null 2>&1; then
  if tmux has-session -t monitor 2>/dev/null; then
    echo "tmux: جلسة monitor تعمل ✅"
  else
    echo "tmux: لا توجد جلسة monitor ⚠️"
  fi
fi

"$PYTHON_BIN" - "$APP_DIR/logs/heartbeat.json" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

path = Path(sys.argv[1])
if not path.exists():
    print("heartbeat: غير موجود بعد — اكتب botfix ⚠️")
    raise SystemExit(1)

try:
    data = json.loads(path.read_text(encoding="utf-8"))
    ts = datetime.fromisoformat(str(data["timestamp"]))
    age = (datetime.now(timezone.utc) - ts).total_seconds()
except Exception as exc:
    print(f"heartbeat: تعذر قراءته ({exc}) ⚠️")
    raise SystemExit(1)

pid = data.get("pid")
alive = False
if isinstance(pid, int):
    try:
        os.kill(pid, 0)
        alive = True
    except OSError:
        alive = False

print(f"heartbeat: قبل {int(age)} ثانية · PID={pid} · العملية {'حية ✅' if alive else 'غير موجودة ⚠️'}")
wake_path = path.with_name("wake_lock.txt")
try:
    wake_ts_text, wake_status = wake_path.read_text(encoding="utf-8").split(maxsplit=1)
    wake_age = int(datetime.now(timezone.utc).timestamp() - int(wake_ts_text))
    wake_label = {
        "active": "مفعّل ✅",
        "failed": "فشل تفعيله ⚠️",
        "unavailable": "غير متاح في هذه البيئة ⚠️",
    }.get(wake_status.strip(), wake_status.strip())
    print(f"Wake Lock: {wake_label} · آخر تجديد قبل {wake_age} ثانية")
except Exception:
    print("Wake Lock: لا يوجد سجل تجديد بعد ⚠️")
revive_path = path.with_name("revive_job.txt")
try:
    _rts, revive_status = revive_path.read_text(encoding="utf-8").split(maxsplit=1)
    revive_label = {
        "active": "مفعّل ✅ (فحص كل 15 دقيقة)",
        "failed": "فشل جدولة ⚠️ — افتح Termux:API مرة واحدة ثم botupdate",
        "unavailable": "غير مفعّل ⚠️ — ثبّت Termux:API من نفس مصدر Termux وافتحه مرة واحدة ثم botupdate",
    }.get(revive_status.strip(), revive_status.strip())
    print(f"الإحياء التلقائي بعد قتل Termux: {revive_label}")
except Exception:
    print("الإحياء التلقائي بعد قتل Termux: لا يوجد سجل بعد ⚠️ — اكتب botupdate")
print("لقفل الشاشة: بطارية Termux وTermux:Boot وTermux:API «غير مقيدة»، تشغيل في الخلفية/بدء تلقائي مسموح، وثبّت Termux في التطبيقات الحديثة ولا تغلقه منها.")
print(f"نسخة الكود الشغالة: {data.get('version') or 'unknown'} · مالك البوت: {data.get('owner_chat_id') or 'غير معروف'}")
phase = data.get("phase") or "running"
phase_label = {"starting": "يبدأ", "connecting": "يتصل بالحساب الأساسي", "loading_accounts": "يحمّل الحسابات", "running": "يعمل", "failed": "فشل البدء"}.get(phase, phase)
print(f"مرحلة البدء: {phase_label}")
err_path = path.with_name("last_error.txt")
try:
    import time as _t
    if phase == "failed" or (_t.time() - err_path.stat().st_mtime < 3600 and phase != "running"):
        err_lines = err_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if len(err_lines) > 1:
            print(f"آخر خطأ بدء: {err_lines[1][:300]} — اكتب botfix")
except Exception:
    pass
print(f"الحالة: {'متوقف مؤقتًا ⏸' if data.get('paused') else 'يراقب 🟢'}")
accounts = data.get("accounts") or []
active = data.get("accounts_active", 0)
print(f"الحسابات النشطة: {active}/{len(accounts)}")
for acc in accounts:
    if not acc.get("enabled"):
        dot = "⏸"
    elif acc.get("connected"):
        dot = "🟢"
    else:
        dot = "🔴"
    line = (
        f"  {dot} {acc.get('label', '?')} — "
        f"فحص {acc.get('messages_scanned', 0)} · التقاط {acc.get('alerts_caught', 0)}"
    )
    if acc.get("last_error") and not acc.get("connected"):
        line += f" · {acc['last_error']}"
    print(line)

if age > 120 or not alive or phase == "failed":
    print("النتيجة: البوت لا يعمل — اكتب botfix ⚠️")
    raise SystemExit(1)
if phase != "running":
    print("النتيجة: البوت حي ويبدأ/يتصل الآن (النت الضعيف يبطّئ الحسابات) ✅")
else:
    print("النتيجة: البوت حي ويراقب ✅")
PY
