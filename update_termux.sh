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

git checkout -- setup_termux.sh run_forever.sh check_status.sh 2>/dev/null || true
git fetch origin main
git pull --ff-only origin main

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

chmod +x "$APP_DIR/run_forever.sh" "$APP_DIR/setup_termux.sh" "$APP_DIR/update_termux.sh" "$APP_DIR/check_status.sh"

# Refresh the Boot script too, without killing a healthy session at boot.
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/start-student-monitor.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
if tmux has-session -t monitor 2>/dev/null; then
  exit 0
fi
tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"
EOF
chmod +x "$HOME/.termux/boot/start-student-monitor.sh"

echo "==> 3/3 إعادة تشغيل البوت في الخلفية 24/7..."
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi
# Restart is intentional here so the updated code takes effect. Only this
# app's tmux session / main.py are stopped; other Python jobs are untouched.
tmux kill-session -t monitor 2>/dev/null || true
pkill -f "$APP_DIR/main.py" 2>/dev/null || true
sleep 2
tmux new-session -d -s monitor "$APP_DIR/run_forever.sh"
sleep 3

echo ""
if tmux has-session -t monitor 2>/dev/null; then
  echo "🎉 تم التحديث وإعادة التشغيل بنجاح (يعمل الآن 24/7 في الخلفية)!"
else
  echo "⚠️ لم يتم التأكد من عمل جلسة tmux. شغّل يدوياً: ./run_forever.sh"
fi
"$APP_DIR/check_status.sh" || true
echo "• لفحص النبض والحسابات: ./check_status.sh"
echo "• لمشاهدة السجل المباشر: tmux attach -t monitor"
echo "• للخروج بدون إيقاف: Ctrl+B ثم D"
echo "• بعد التشغيل، افتح بوت التنبيهات واضغط /menu لعرض اللوحة المطوّرة."
