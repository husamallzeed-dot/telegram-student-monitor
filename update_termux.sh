#!/usr/bin/env bash
set -euo pipefail

# ==========================================================
# سكربت تحديث وإعادة تشغيل البوت على Termux (بدون pkg/apt)
# يحافظ على .env وملفات الجلسات وقاعدة البيانات والكلمات المخصصة
# ==========================================================
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

PYTHON_BIN="python"
if ! command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi

echo "==> 1/3 جلب آخر تحديثات البوت من GitHub..."
KW_BACKUP=""
if ! git diff --quiet -- keywords.json 2>/dev/null; then
  KW_BACKUP="$APP_DIR/keywords.backup.$(date +%Y%m%d_%H%M%S).json"
  cp "$APP_DIR/keywords.json" "$KW_BACKUP"
  git checkout -- keywords.json
  echo "💾 تم حفظ نسخة احتياطية من كلماتك المخصصة في: $(basename "$KW_BACKUP")"
fi

# Restore every locally-modified script (mode changes included) so the
# pull never stops asking for a manual checkout. Keywords were backed up
# and merged above; accounts/.env/database are untouched.
git checkout -- '*.sh' 2>/dev/null || true
if [[ "${SKIP_PULL:-}" == "1" ]]; then
  echo "ℹ️ تخطي السحب (تحديث تلقائي/رجوع) — النسخة الحالية: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
else
  git fetch origin main
  git pull --ff-only origin main
fi

# Merge any custom words/excludes the user previously added via the bot
if [[ -n "$KW_BACKUP" && -f "$KW_BACKUP" ]]; then
  "$PYTHON_BIN" - "$KW_BACKUP" "$APP_DIR/keywords.json" <<'PY' || true
import json, sys
from pathlib import Path
from matcher import normalize_text

bak_path, cur_path = Path(sys.argv[1]), Path(sys.argv[2])
bak = json.loads(bak_path.read_text(encoding="utf-8"))
cur = json.loads(cur_path.read_text(encoding="utf-8"))
added = 0

for cat, words in bak.get("categories", {}).items():
    bucket = cur.setdefault("categories", {}).setdefault(cat, [])
    seen = {normalize_text(w) for w in bucket}
    for w in words:
        nw = normalize_text(w)
        if nw and nw not in seen:
            bucket.append(w)
            seen.add(nw)
            added += 1

for key in ("exclude_words", "strong_phrases", "noise_phrases"):
    bucket = cur.setdefault(key, [])
    seen = {normalize_text(w) for w in bucket}
    for w in bak.get(key, []):
        nw = normalize_text(w)
        if nw and nw not in seen:
            bucket.append(w)
            seen.add(nw)
            added += 1

if added:
    cur_path.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"✅ تم دمج {added} كلمة/عبارة مخصصة من النسخة الاحتياطية بنجاح.")
PY
fi

echo "📌 النسخة المثبّتة الآن: $(git log -n 1 --oneline)"

echo "==> 2/3 التأكد من المكتبات..."
"$PYTHON_BIN" -m pip install --no-cache-dir -r "$APP_DIR/requirements.txt" -q

# Verify Alert Bot settings exist (optional helper).
# Auto-update must never wait for typed input or run interactive setup.
if [[ "${AUTO_UPDATE:-}" == "1" ]]; then
  echo "ℹ️ وضع التحديث التلقائي: تخطي الأسئلة والإعداد التفاعلي."
elif [[ -f "$APP_DIR/.env" ]]; then
  CURRENT_BOT="$(grep -E '^ALERT_BOT_TOKEN=' "$APP_DIR/.env" | tail -n1 | cut -d= -f2- | tr -d "[:space:]\"'" || true)"
  CURRENT_CHAT_ID="$(grep -E '^ALERT_BOT_CHAT_ID=' "$APP_DIR/.env" | tail -n1 | cut -d= -f2- | tr -d "[:space:]\"'" || true)"
  if [[ -z "$CURRENT_BOT" ]]; then
    echo ""
    echo "💡 نصيحة: بوت التنبيهات والتحكم بالأزرار غير مربوط بعد (لذلك تصلك الرسائل في المحفوظة)."
    read -r -p "أدخل ALERT_BOT_TOKEN من @BotFather (أو اضغط Enter للتخطي): " NEW_TOKEN
    NEW_TOKEN="$(echo "$NEW_TOKEN" | tr -d "[:space:]\"'")"
    if [[ -n "$NEW_TOKEN" ]]; then
      sed -i '/^ALERT_BOT_TOKEN=/d; /^ALERT_BOT_CHAT_ID=/d' "$APP_DIR/.env"
      [[ -s "$APP_DIR/.env" && "$(tail -c1 "$APP_DIR/.env" | wc -l)" -eq 0 ]] && echo "" >> "$APP_DIR/.env"
      echo "ALERT_BOT_TOKEN=${NEW_TOKEN}" >> "$APP_DIR/.env"
      echo "ALERT_BOT_CHAT_ID=" >> "$APP_DIR/.env"
      echo "افتح بوتك في تليجرام واضغط Start الآن ثم اضغط Enter لاكتشاف رقم حسابك تلقائياً..."
      read -r _
      "$PYTHON_BIN" "$APP_DIR/setup_and_test.py" || true
    fi
  elif [[ -z "$CURRENT_CHAT_ID" ]]; then
    echo ""
    echo "ℹ️ تم العثور على ALERT_BOT_TOKEN بدون ALERT_BOT_CHAT_ID."
    echo "   سيتم محاولة اكتشاف معرف حسابك تلقائياً (وسيستخدم البوت معرف حسابك المسجّل تلقائياً عند التشغيل)."
    "$PYTHON_BIN" "$APP_DIR/setup_and_test.py" || true
  else
    echo "🔎 جاري فحص ربط بوت التنبيهات والتحكم..."
    "$PYTHON_BIN" "$APP_DIR/setup_and_test.py" || true
  fi
fi

chmod +x "$APP_DIR"/*.sh 2>/dev/null || true

# Install the short `botupdate` command so updating is one word from any
# folder in Termux. The wrapper remembers this project folder, pulls the
# latest code, then runs the full updater. BOTUPDATE_RUNNING prevents a
# loop if the updater ever calls botupdate itself.
install_botupdate_command() {
  local prefix="${PREFIX:-}"
  if [[ -z "$prefix" && -d "/data/data/com.termux/files/usr/bin" ]]; then
    prefix="/data/data/com.termux/files/usr"
  fi
  if [[ -z "$prefix" ]]; then
    echo "ℹ️ لم يُثبّت أمر botupdate (لا يوجد $PREFIX — لست داخل Termux؟)."
    return 0
  fi
  mkdir -p "$prefix/bin" 2>/dev/null || {
    echo "⚠️ تعذّر إنشاء $prefix/bin لتثبيت أمر botupdate."
    return 0
  }
  local app_dir_q
  app_dir_q="$(printf '%q' "$APP_DIR")"
  cat > "$prefix/bin/botupdate" <<EOF
#!/usr/bin/env bash
# Short update command for telegram-student-monitor (installed automatically).
if [[ "\${BOTUPDATE_RUNNING:-}" == "1" ]]; then
  echo "⚠️ التحديث يعمل بالفعل — لن أبدأ نسخة ثانية."
  exit 1
fi
export BOTUPDATE_RUNNING=1
APP_DIR=${app_dir_q}
if [[ ! -d "\$APP_DIR" ]]; then
  APP_DIR="\$HOME/telegram-student-monitor"
fi
if ! cd "\$APP_DIR" 2>/dev/null; then
  echo "❌ لم أجد مجلد المشروع: \$APP_DIR"
  echo "   تأكد أن المشروع موجود في ~/telegram-student-monitor ثم أعد المحاولة."
  exit 1
fi
echo "🔄 جاري تحديث البوت من GitHub..."
# Local edits to scripts/keywords (often just +x mode changes) must never
# block the update: back them up, restore the tracked copies, then pull.
# Accounts, .env, sessions and the database are never touched here.
CHANGED="\$(git diff --name-only -- '*.sh' keywords.json 2>/dev/null || true)"
if [[ -n "\$CHANGED" ]]; then
  BACKUP_DIR="\$APP_DIR/backups/update-\$(date +%Y%m%d_%H%M%S)"
  mkdir -p "\$BACKUP_DIR"
  while IFS= read -r f; do
    [[ -n "\$f" && -f "\$f" ]] && cp "\$f" "\$BACKUP_DIR/" 2>/dev/null || true
  done <<< "\$CHANGED"
  git checkout -- '*.sh' keywords.json 2>/dev/null || true
  echo "💾 حُفظت نسخة احتياطية من ملفاتك المعدّلة في: backups/\$(basename "\$BACKUP_DIR")"
fi
if ! git pull --ff-only origin main; then
  echo "❌ فشل جلب التحديث من GitHub. تحقق من الإنترنت ثم اكتب: botupdate"
  exit 1
fi
if ! bash ./update_termux.sh; then
  echo "❌ فشل إكمال التحديث. راجع الرسائل أعلاه، ثم أعد المحاولة بـ: botupdate"
  exit 1
fi
echo "✅ اكتمل التحديث. في المرة القادمة اكتب فقط: botupdate"
EOF
  chmod +x "$prefix/bin/botupdate" 2>/dev/null || true
  cat > "$prefix/bin/botfix" <<EOF2
#!/usr/bin/env bash
# One-command repair for telegram-student-monitor (installed automatically).
APP_DIR=${app_dir_q}
[[ -d "\$APP_DIR" ]] || APP_DIR="\$HOME/telegram-student-monitor"
exec bash "\$APP_DIR/botfix.sh" "\$@"
EOF2
  chmod +x "$prefix/bin/botfix" 2>/dev/null || true
  echo "✅ ثُبّت أمرا botupdate و botfix (يعملان من أي مجلد)"
}

install_botupdate_command

# Refresh the Boot script too, without killing a healthy session at boot.
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/start-student-monitor.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
export PATH="/data/data/com.termux/files/usr/bin:\$PATH"
termux-wake-lock 2>/dev/null || true
cd "$APP_DIR" || exit 1
mkdir -p "$APP_DIR/logs"
echo "\$(date '+%Y-%m-%d %H:%M:%S') boot start" >> "$APP_DIR/logs/boot.txt"
# Do not kill a healthy running session; the supervisor lock also
# prevents a second copy if Boot fires twice.
if tmux has-session -t monitor 2>/dev/null; then
  exit 0
fi
# At phone boot tmux/network may need a moment; retry briefly. The bot
# itself reconnects and catch-up scans missed requests on first start.
i=0
while [ \$i -lt 5 ]; do
  if tmux new-session -d -s monitor "$APP_DIR/run_forever.sh" 2>/dev/null; then
    exit 0
  fi
  i=\$((i + 1))
  sleep 3
done
nohup "$APP_DIR/run_forever.sh" >> "$APP_DIR/logs/boot.txt" 2>&1 &
EOF
chmod +x "$HOME/.termux/boot/start-student-monitor.sh"

# Termux:API only powers the ongoing notification + periodic revive job.
# Its absence must never block the bot or the update: warn only.
if ! command -v termux-job-scheduler >/dev/null 2>&1; then
  echo "⚠️ Termux:API غير مثبت — تحذير فقط، البوت والتحديث يكملان بدونه."
fi
chmod +x "$APP_DIR/revive_bot.sh" "$APP_DIR/botfix.sh" 2>/dev/null || true

echo "==> 3/3 إعادة تشغيل البوت في الخلفية 24/7..."
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

# Remember the old process so we can prove a NEW one replaced it. A fresh
# heartbeat alone is not proof: the old process may still be writing it.
OLD_PID="$("$PYTHON_BIN" -c 'import json,pathlib; print(json.loads(pathlib.Path("logs/heartbeat.json").read_text()).get("pid") or "")' 2>/dev/null || true)"
EXPECTED_VERSION="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
RESTART_EPOCH="$(date +%s)"

# Stop ONLY this app's supervisor + main.py, wherever they were started
# from (tmux, Boot, or manually with a relative path). Matching by cwd or
# by absolute path avoids killing unrelated Python jobs, and killing the
# supervisor together with main.py prevents it restarting the old code.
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

stop_app_processes() {
  local sig="$1" pid
  for pid in $(app_pids); do
    kill -"$sig" "$pid" 2>/dev/null || true
  done
}

wait_app_dead() {
  local tries="$1" i
  for i in $(seq 1 "$tries"); do
    [[ -z "$(app_pids)" ]] && return 0
    sleep 1
  done
  [[ -z "$(app_pids)" ]]
}

tmux kill-session -t monitor 2>/dev/null || true
stop_app_processes TERM
pkill -f "$APP_DIR/main.py" 2>/dev/null || true
pkill -f "$APP_DIR/run_forever.sh" 2>/dev/null || true
if ! wait_app_dead 15; then
  echo "⚠️ العملية القديمة عالقة — إيقاف قسري..."
  stop_app_processes KILL
  pkill -9 -f "$APP_DIR/main.py" 2>/dev/null || true
  pkill -9 -f "$APP_DIR/run_forever.sh" 2>/dev/null || true
  wait_app_dead 10 || true
fi
if [[ -n "$(app_pids)" ]]; then
  echo "❌ ما زالت عملية قديمة حية: $(app_pids | tr '\n' ' ')"
  exit 1
fi
# All old processes confirmed dead: clear locks + stale heartbeat so
# verification can only pass on the NEW process.
rm -rf "$APP_DIR/logs/run_forever.lockdir"
rm -f "$APP_DIR/logs/run_forever.lock" "$APP_DIR/logs/heartbeat.json.tmp"
if [[ -f "$APP_DIR/logs/heartbeat.json" ]]; then
  mv "$APP_DIR/logs/heartbeat.json" "$APP_DIR/logs/heartbeat.stale.json" 2>/dev/null || rm -f "$APP_DIR/logs/heartbeat.json"
fi

tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"

# Wait until the heartbeat proves the new code is running: written after
# this restart, by a different PID, with the expected git version.
# Weak internet + 6 accounts: patient wait, and a fresh heartbeat in
# starting/connecting phase is success — never kill the new process
# just because accounts are still connecting.
echo "⏳ انتظار إثبات أن النسخة الجديدة ($EXPECTED_VERSION) هي الشغالة..."
NEW_OK=""
for i in $(seq 1 150); do
  sleep 2
  if [[ $((i % 15)) -eq 0 ]]; then echo "⏳ ما زال يبدأ/يتصل... ($((i * 2)) ثانية)"; fi
  if "$PYTHON_BIN" - "$OLD_PID" "$EXPECTED_VERSION" "$RESTART_EPOCH" <<'PY'
import json, sys
from datetime import datetime
from pathlib import Path
old_pid, expected, epoch = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    data = json.loads(Path("logs/heartbeat.json").read_text(encoding="utf-8"))
    ts = datetime.fromisoformat(str(data["timestamp"])).timestamp()
except Exception:
    raise SystemExit(1)
ok = (
    ts >= epoch - 5
    and str(data.get("pid") or "") != str(old_pid)
    and (expected == "unknown" or data.get("version") == expected)
    and data.get("phase") != "failed"
)
raise SystemExit(0 if ok else 1)
PY
  then
    NEW_OK="yes"
    break
  fi
  # Do not break just because tmux vanished once: the supervisor may
  # be restarting a crashed child; keep waiting the full patient window.
done

echo ""
if [[ -n "$NEW_OK" ]]; then
  echo "🎉 تم التحديث وإعادة التشغيل بنجاح — النسخة الجديدة ($EXPECTED_VERSION) هي الشغالة الآن 24/7!"
  # Accounts may still connect on weak internet: warn, never fail update.
  ACCOUNTS_LINE="?/?"
  for _ in $(seq 1 15); do
    ACCOUNTS_LINE="$("$PYTHON_BIN" - <<'PY' 2>/dev/null || echo "?/?"
import json
from pathlib import Path
d = json.loads(Path("logs/heartbeat.json").read_text(encoding="utf-8"))
r = d.get("accounts") or []
print(f"{sum(1 for x in r if x.get('connected'))}/{len(r)}")
PY
)"
    [[ "$ACCOUNTS_LINE" != 0/* && "$ACCOUNTS_LINE" != "?/?" ]] && break
    sleep 2
  done
  echo "📡 الحسابات المتصلة الآن: $ACCOUNTS_LINE (إن كانت 0 فالنت ضعيف، وسيعيد الربط وحده)"
else
  echo "⚠️ لم يثبت البدء بعد — تشغيل الإصلاح التلقائي botfix..."
  if BOTFIX_FORCE=1 bash "$APP_DIR/botfix.sh"; then
    NEW_OK="yes"
  else
    echo "❌ فشل البدء والإصلاح. آخر خطأ حقيقي أعلاه."
    echo "   نسخة الكود المتوقعة: $EXPECTED_VERSION"
  fi
fi
"$APP_DIR/check_status.sh" || true
if [[ -z "$NEW_OK" ]]; then
  exit 1
fi
echo "• لفحص النبض والحسابات: bash ./check_status.sh"
echo "• التحديث لاحقًا: تلقائي (أو اكتب botupdate يدويًا)"
echo "• لمشاهدة السجل المباشر: tmux attach -t monitor"
echo "• للخروج بدون إيقاف: Ctrl+B ثم D"
echo "• بعد التشغيل، افتح بوت التنبيهات واضغط /menu لعرض اللوحة المطوّرة."
