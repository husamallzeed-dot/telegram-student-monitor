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
    print("heartbeat: غير موجود بعد — البوت لم يكتب نبضًا ⚠️")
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
print(f"نسخة الكود الشغالة: {data.get('version') or 'unknown'} · مالك البوت: {data.get('owner_chat_id') or 'غير معروف'}")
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

if age > 120 or not alive:
    print("النتيجة: النبض قديم أو العملية ميتة — راجع tmux attach -t monitor ⚠️")
    raise SystemExit(1)
print("النتيجة: البوت حي ويراقب ✅")
PY
