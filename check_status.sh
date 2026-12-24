#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
echo "النسخة: $(git rev-parse --short HEAD 2>/dev/null)"
tmux has-session -t monitor 2>/dev/null && echo "tmux: يعمل" || echo "tmux: متوقف"
[ -f logs/status.json ] && cat logs/status.json && echo || echo "لا حالة بعد"
