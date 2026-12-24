#!/usr/bin/env bash
# تشغيل بسيط مستقر: Wake Lock متجدد + إعادة تشغيل عند الموت أو التعليق.
cd "$(dirname "$0")" || exit 1
exec 9>.bot.lock
flock -n 9 || { echo "البوت يعمل أصلًا"; exit 0; }

wake_lock() { command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null || true; }
wake_lock
# تجديد Wake Lock كل 4 دقائق: قفل الشاشة قد يلغيه
( while true; do sleep 240; wake_lock; done ) &
WAKE_PID=$!
trap 'kill $WAKE_PID 2>/dev/null; command -v termux-wake-unlock >/dev/null 2>&1 && termux-wake-unlock 2>/dev/null; exit 0' INT TERM

while true; do
  rm -f logs/status.json
  python main.py &
  BOT_PID=$!
  START=$(date +%s)
  while kill -0 "$BOT_PID" 2>/dev/null; do
    sleep 30
    wake_lock
    # تعليق: لا heartbeat منذ 4 دقائق بعد مهلة بدء 4 دقائق
    NOW=$(date +%s)
    if [ $((NOW - START)) -gt 240 ]; then
      if [ -f logs/status.json ]; then
        AGE=$((NOW - $(stat -c %Y logs/status.json 2>/dev/null || echo "$NOW")))
      else
        AGE=999
      fi
      if [ "$AGE" -gt 240 ]; then
        echo "البوت معلّق (لا نبض منذ ${AGE}ث)، إعادة تشغيل..."
        kill "$BOT_PID" 2>/dev/null; sleep 3; kill -9 "$BOT_PID" 2>/dev/null
        break
      fi
    fi
  done
  wait "$BOT_PID" 2>/dev/null
  echo "توقف البوت، إعادة تشغيل بعد 5 ثوانٍ..."
  sleep 5
done
