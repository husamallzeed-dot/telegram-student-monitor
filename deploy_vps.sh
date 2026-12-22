#!/usr/bin/env bash
set -euo pipefail

# One-command installer for Ubuntu/Debian VPS (runs 24/7 with systemd)
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_USER="$(id -un)"

echo "==> Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip

echo "==> Creating virtual environment and installing requirements..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [[ ! -f "$APP_DIR/.env" ]]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo "⚠️  تم إنشاء ملف .env — عدّل API_ID و API_HASH و ALERT_BOT_TOKEN ثم أعد تشغيل السكربت."
  exit 1
fi

chmod 600 "$APP_DIR/.env"
[[ -f "$APP_DIR/student_monitor.session" ]] && chmod 600 "$APP_DIR/student_monitor.session"

if [[ ! -f "$APP_DIR/student_monitor.session" ]]; then
  echo "==> First-time Telegram login required..."
  echo "شغّل الأمر التالي لإتمام تسجيل الدخول لأول مرة ثم أعد تشغيل deploy_vps.sh:"
  echo "  $APP_DIR/.venv/bin/python $APP_DIR/main.py"
  exit 0
fi

echo "==> Configuring systemd service for 24/7 operation..."
SERVICE_FILE="/etc/systemd/system/student-monitor.service"
sudo tee "$SERVICE_FILE" > /dev/null <<EOF
[Unit]
Description=Telegram Student Client Monitor Userbot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/.venv/bin/python main.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now student-monitor
echo "✅ تم تفعيل البوت ليعمل طوال اليوم (24/7)!"
sudo systemctl status student-monitor --no-pager -l | head -n 15
