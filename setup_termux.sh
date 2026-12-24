#!/usr/bin/env bash
set -euo pipefail

# ==========================================================
# سكربت تثبيت وتشغيل بوت مراقبة عملاء الطلاب 24/7 على Termux
# مجاني 100% مدى الحياة بدون بطاقة بنكية
# ==========================================================
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

echo "==> 1/5 تحديث حزم Termux وتثبيت المتطلبات..."
pkg update -y
pkg install -y python git tmux termux-api

PYTHON_BIN="python"
if ! command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi

echo "==> 2/5 تثبيت مكتبات بايثون..."
"$PYTHON_BIN" -m pip install --no-cache-dir -r "$APP_DIR/requirements.txt"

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

echo "==> 3/5 تجهيز ملف التحكم (.env)..."
if [[ ! -f "$APP_DIR/.env" ]]; then
  read -r -p "أدخل API_ID: " IN_API_ID
  read -r -p "أدخل API_HASH: " IN_API_HASH
  read -r -p "أدخل ALERT_BOT_TOKEN (اختياري، اتركه فارغًا للرسائل المحفوظة): " IN_BOT_TOKEN
  read -r -p "أدخل ALERT_BOT_CHAT_ID (اختياري — يُكتشف تلقائيًا من حسابك إذا تركته فارغًا): " IN_CHAT_ID

  IN_API_ID="${IN_API_ID//[[:space:]]/}"
  IN_API_HASH="${IN_API_HASH//[[:space:]]/}"
  IN_BOT_TOKEN="${IN_BOT_TOKEN//[[:space:]]/}"
  IN_CHAT_ID="${IN_CHAT_ID//[[:space:]]/}"

  if [[ ! "$IN_API_ID" =~ ^[0-9]+$ ]]; then
    echo "❌ API_ID يجب أن يحتوي على أرقام فقط. أعد تشغيل bash ./setup_termux.sh"
    exit 1
  fi
  if [[ -z "$IN_API_HASH" ]]; then
    echo "❌ API_HASH لا يمكن أن يكون فارغًا. أعد تشغيل bash ./setup_termux.sh"
    exit 1
  fi

  cat > "$APP_DIR/.env" <<EOF
API_ID=${IN_API_ID}
API_HASH=${IN_API_HASH}
SESSION_NAME=student_monitor
ALERT_TARGET=me
ALERT_BOT_TOKEN=${IN_BOT_TOKEN}
ALERT_BOT_CHAT_ID=${IN_CHAT_ID}
MONITOR_MODE=all
ALLOWED_CHAT_IDS=
EXCLUDED_CHAT_IDS=
MONITOR_CHANNELS=false
MIN_MESSAGE_LENGTH=10
DEDUP_HOURS=24
IGNORE_BOTS=true
IGNORE_SELF=true
IGNORE_COMPETITOR_ADS=true
KEYWORDS_FILE=keywords.json
DB_PATH=monitor.db
LOG_LEVEL=INFO
EOF
  chmod 600 "$APP_DIR/.env"
  echo "✅ تم حفظ .env بصلاحيات محمية (chmod 600)."
fi

echo "==> 4/5 التحقق من تسجيل الدخول لحساب تليجرام..."
if [[ ! -f "$APP_DIR/student_monitor.session" ]]; then
  echo "سيطلب منك الآن رقم هاتفك وكود التحقق مرة واحدة فقط."
  echo "بعد ظهور (تم الاتصال بنجاح) اضغط Ctrl+C ليكمل السكربت تشغيله في الخلفية 24/7."
  "$PYTHON_BIN" "$APP_DIR/main.py" || true
fi

if [[ ! -f "$APP_DIR/student_monitor.session" ]]; then
  echo "⚠️ لم يتم العثور على ملف الجلسة. شغّل ($PYTHON_BIN main.py) لتسجيل الدخول ثم أعد تشغيل bash ./setup_termux.sh"
  exit 1
fi
chmod 600 "$APP_DIR/student_monitor.session"

echo "==> 5/5 تفعيل التشغيل الدائم في الخلفية (24/7)..."
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

# Configure Termux:Boot auto-start if Termux:Boot app is installed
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

# Start now in detached tmux session (leave a healthy one alone)
if tmux has-session -t monitor 2>/dev/null; then
  echo "ℹ️ جلسة monitor تعمل بالفعل — تركتها كما هي."
else
  tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"
fi

echo ""
echo "🎉 تم تشغيل البوت الآن في الخلفية طوال اليوم (24/7)!"
echo "• لمشاهدة السجل المباشر:   tmux attach -t monitor"
echo "• للخروج بدون إيقافه:     Ctrl+B ثم حرف D"
echo "• لإيقافه يدويًا:         tmux kill-session -t monitor"
echo "• لفحص النبض والحسابات:  bash ./check_status.sh"
echo "• لتحديث البوت لاحقًا:    botupdate"
echo "• (مهم) افتح Termux:Boot مرة واحدة، وثبّته من نفس مصدر Termux (F-Droid أو GitHub)."
echo "• (مهم) ثبّت تطبيق Termux:API من نفس مصدر Termux وافتحه مرة واحدة (للإشعار الثابت والإحياء التلقائي إذا قتل الجوال Termux مع قفل الشاشة)."
echo "• (مهم) عطّل توفير البطارية لتطبيقات Termux وTermux:Boot وTermux:API من إعدادات الأندرويد ليبقى يعمل دائمًا."
