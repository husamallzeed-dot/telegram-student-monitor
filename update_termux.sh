#!/usr/bin/env bash
# تحديث بسيط: جلب النسخة، إيقاف القديم مرة واحدة، تشغيل الجديد، تحقق.
set -u
APP_DIR="$(cd "$(dirname "$0")" && pwd)"; cd "$APP_DIR" || exit 1
git checkout -- '*.sh' 2>/dev/null || true
git pull --ff-only origin main || { echo "❌ فشل الجلب، تحقق من النت"; exit 1; }
python -m pip install -q -r requirements.txt || true
# تثبيت أمر botupdate
if [ -n "${PREFIX:-}" ]; then
  mkdir -p "$PREFIX/bin"
  printf '#!/usr/bin/env bash\nexec bash "%s/update_termux.sh"\n' "$APP_DIR" > "$PREFIX/bin/botupdate"
  chmod +x "$PREFIX/bin/botupdate"
fi
# إيقاف النسخة القديمة مرة واحدة فقط
tmux kill-session -t monitor 2>/dev/null || true
pkill -f "python main.py" 2>/dev/null || true
sleep 2
rm -f logs/status.json
tmux new-session -d -s monitor "bash '$APP_DIR/run_forever.sh'"
for i in $(seq 1 24); do
  sleep 5
  if [ -f logs/status.json ]; then
    echo "✅ البوت يعمل: $(cat logs/status.json)"
    echo "النسخة: $(git rev-parse --short HEAD)"
    exit 0
  fi
done
echo "⚠️ لم يظهر تأكيد بعد، انتظر دقيقة ثم اكتب: bash ./check_status.sh"
