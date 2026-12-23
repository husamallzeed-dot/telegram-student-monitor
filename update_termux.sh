#!/usr/bin/env bash
set -euo pipefail

# ==========================================================
# سكربت تحديث وإعادة تشغيل البوت على Termux (بدون pkg/apt)
# يحافظ على .env وملفات الجلسات وقاعدة البيانات كما هي
# ==========================================================
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

echo "==> 1/3 جلب آخر تحديثات البوت من GitHub..."
git checkout -- setup_termux.sh 2>/dev/null || true
git pull --ff-only origin main

PYTHON_BIN="python"
if ! command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi

echo "==> 2/3 التأكد من المكتبات..."
"$PYTHON_BIN" -m pip install --no-cache-dir -r "$APP_DIR/requirements.txt" -q

# Verify Alert Bot settings exist (optional helper)
if [[ -f "$APP_DIR/.env" ]]; then
  CURRENT_BOT="$(grep -E '^ALERT_BOT_TOKEN=' "$APP_DIR/.env" | tail -n1 | cut -d= -f2- | tr -d "[:space:]\"'" || true)"
  CURRENT_CHAT_ID="$(grep -E '^ALERT_BOT_CHAT_ID=' "$APP_DIR/.env" | tail -n1 | cut -d= -f2- | tr -d "[:space:]\"'" || true)"
  if [[ -z "$CURRENT_BOT" ]]; then
    echo ""
    echo "💡 نصيحة: بوت التنبيهات والتحكم بالأزرار غير مربوط بعد (لذلك تصلك الرسائل في المحفوظة)."
    read -r -p "أدخل ALERT_BOT_TOKEN من @BotFather (أو اضغط Enter للتخطي): " NEW_TOKEN
    NEW_TOKEN="$(echo "$NEW_TOKEN" | tr -d "[:space:]\"'")"
    if [[ -n "$NEW_TOKEN" ]]; then
      sed -i '/^ALERT_BOT_TOKEN=/d; /^ALERT_BOT_CHAT_ID=/d' "$APP_DIR/.env"
      # Ensure trailing newline before appending so variables never glue to the previous line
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

chmod +x "$APP_DIR/run_forever.sh" "$APP_DIR/setup_termux.sh" "$APP_DIR/update_termux.sh"

echo "==> 3/3 إعادة تشغيل البوت في الخلفية 24/7..."
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi
tmux kill-session -t monitor 2>/dev/null || true
# Stop any stray main.py outside tmux to prevent Bot API 409 Conflict
pkill -f "$APP_DIR/main.py" 2>/dev/null || pkill -f "python.*main\.py" 2>/dev/null || true
sleep 1
tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"
sleep 1

echo ""
if tmux has-session -t monitor 2>/dev/null; then
  echo "🎉 تم التحديث وإعادة التشغيل بنجاح (يعمل الآن 24/7 في الخلفية)!"
else
  echo "⚠️ لم يتم التأكد من عمل جلسة tmux. شغّل يدوياً: ./run_forever.sh"
fi
echo "• لمشاهدة السجل: tmux attach -t monitor"
echo "• للخروج بدون إيقاف: Ctrl+B ثم D"
echo "• لعرض لوحة الحالة بسرعة: $PYTHON_BIN main.py --status"
echo "• بعد التشغيل، افتح بوت التنبيهات واضغط /menu لعرض أزرار التحكم المطوّرة."
