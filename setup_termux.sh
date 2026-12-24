#!/usr/bin/env bash
set -u
APP_DIR="$(cd "$(dirname "$0")" && pwd)"; cd "$APP_DIR" || exit 1
pkg install -y python git tmux 2>/dev/null || true
python -m pip install -q -r requirements.txt || true
mkdir -p ~/.termux/boot
printf '#!/usr/bin/env bash\ntermux-wake-lock 2>/dev/null || true\ntmux new-session -d -s monitor "bash %s/run_forever.sh" 2>/dev/null || true\n' "$APP_DIR" > ~/.termux/boot/start-bot.sh
chmod +x ~/.termux/boot/start-bot.sh
bash "$APP_DIR/update_termux.sh"
