#!/usr/bin/env bash
# Safe automatic update: backup -> pull -> restart -> verify heartbeat.
# On any failure, roll back to the previous commit and restart it.
# Never touches .env, accounts/, sessions, the database, or training data
# (training/settings live in the database; keywords.json is backed up).
set -uo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR" || exit 1
mkdir -p logs backups

PYTHON_BIN="python"
command -v python >/dev/null 2>&1 || PYTHON_BIN="python3"

OLD_SHA="${1:-$(git rev-parse HEAD 2>/dev/null || echo unknown)}"
NEW_SHA="${2:-unknown}"
RESULT_FILE="$APP_DIR/logs/auto_update_result.json"
LOCK_DIR="$APP_DIR/logs/auto_update.lockdir"

# One auto-update at a time; clear a stale lock from a dead process.
if [[ -d "$LOCK_DIR" ]]; then
  LOCK_PID="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
  if [[ -n "$LOCK_PID" ]] && kill -0 "$LOCK_PID" 2>/dev/null; then
    echo "⚠️ التحديث التلقائي يعمل بالفعل — لن أبدأ نسخة ثانية."
    exit 1
  fi
  rm -rf "$LOCK_DIR"
fi
mkdir "$LOCK_DIR" 2>/dev/null || exit 1
echo "$$" > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT

write_result() {
  # $1=status $2=detail ; accounts count comes from the fresh heartbeat.
  "$PYTHON_BIN" - "$RESULT_FILE" "$1" "$OLD_SHA" "$NEW_SHA" "$2" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
path, status, old, new, detail = sys.argv[1:6]
accounts = ""
try:
    hb = json.loads(Path("logs/heartbeat.json").read_text(encoding="utf-8"))
    rows = hb.get("accounts") or []
    connected = sum(1 for r in rows if r.get("connected"))
    accounts = f"{connected}/{len(rows)}"
except Exception:
    pass
payload = {
    "status": status,
    "from_sha": old,
    "to_sha": new,
    "detail": detail,
    "accounts_connected": accounts,
    "at": datetime.now(timezone.utc).isoformat(),
}
tmp = Path(path + ".tmp")
tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
tmp.replace(path)
PY
}

# No internet -> do nothing at all; the bot retries on the next check.
if ! git fetch origin main >/dev/null 2>&1; then
  echo "ℹ️ لا يوجد إنترنت — تأجل التحديث التلقائي."
  exit 2
fi
REMOTE_SHA="$(git rev-parse origin/main 2>/dev/null || echo unknown)"
[[ "$NEW_SHA" == "unknown" ]] && NEW_SHA="$REMOTE_SHA"
if [[ "$REMOTE_SHA" == "$OLD_SHA" ]]; then
  echo "ℹ️ لا يوجد تحديث جديد."
  exit 0
fi

# Backup locally modified tracked files (scripts/keywords) before pulling.
BACKUP_DIR="$APP_DIR/backups/auto-$(date +%Y%m%d_%H%M%S)"
CHANGED="$(git diff --name-only 2>/dev/null || true)"
if [[ -n "$CHANGED" ]]; then
  mkdir -p "$BACKUP_DIR"
  while IFS= read -r f; do
    [[ -n "$f" && -f "$f" ]] && cp "$f" "$BACKUP_DIR/" 2>/dev/null || true
  done <<< "$CHANGED"
  echo "💾 نسخة احتياطية: backups/$(basename "$BACKUP_DIR")"
fi
KW_BACKUP=""
if [[ -f keywords.json ]]; then
  KW_BACKUP="$BACKUP_DIR/keywords.json"
  mkdir -p "$BACKUP_DIR"
  cp keywords.json "$KW_BACKUP" 2>/dev/null || KW_BACKUP=""
fi

rollback() {
  # Never reset back to the previous commit: the owner explicitly
  # reverted away from a broken version, and an auto-update failure
  # must not resurrect it. Stay on the new code, restore keywords,
  # retry the restart once, and report honestly.
  echo "⚠️ فشل إثبات التحديث — البقاء على النسخة الجديدة وعدم الرجوع للسابقة $OLD_SHA"
  if [[ -n "$KW_BACKUP" && -f "$KW_BACKUP" ]]; then
    cp "$KW_BACKUP" keywords.json 2>/dev/null || true
  fi
  if [[ "$(git rev-parse HEAD 2>/dev/null || echo unknown)" != "$OLD_SHA" ]] && AUTO_UPDATE=1 SKIP_PULL=1 bash ./update_termux.sh; then
    write_result "success" "اكتمل التحديث التلقائي في المحاولة الثانية ويعمل."
  else
    write_result "failed" "فشل إثبات التحديث — اكتب botupdate في Termux."
  fi
}

git checkout -- '*.sh' keywords.json 2>/dev/null || true
if ! git pull --ff-only origin main; then
  rollback
  exit 1
fi

# update_termux.sh restarts the bot and only succeeds when a fresh
# heartbeat proves the new version (new PID + expected version) runs.
if AUTO_UPDATE=1 SKIP_PULL=1 bash ./update_termux.sh; then
  write_result "success" "تم التحديث التلقائي وإعادة التشغيل بنجاح."
  echo "✅ اكتمل التحديث التلقائي."
  exit 0
fi

rollback
exit 1
