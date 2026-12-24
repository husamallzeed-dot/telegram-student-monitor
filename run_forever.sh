#!/usr/bin/env bash
# تشغيل بسيط مستقر: إعادة تشغيل هادئة بعد 10 ثوانٍ عند أي خروج.
cd "$(dirname "$0")" || exit 1
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true
exec 9>.bot.lock
flock -n 9 || { echo "البوت يعمل أصلًا"; exit 0; }
while true; do
  python main.py
  echo "توقف البوت، إعادة تشغيل بعد 10 ثوانٍ..."
  sleep 10
done
