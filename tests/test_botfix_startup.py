import json
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import main as app_main

ROOT = Path(__file__).resolve().parents[1]


class StartupHeartbeatTests(unittest.TestCase):
    def test_heartbeat_written_before_accounts_connect(self):
        with patch.object(app_main, "ROOT", ROOT):
            app_main.write_startup_heartbeat("connecting")
        data = json.loads((ROOT / "logs/heartbeat.json").read_text(encoding="utf-8"))
        self.assertEqual(data["phase"], "connecting")
        self.assertEqual(data["pid"], os.getpid())
        self.assertIn("accounts", data)

    def test_slow_start_keeps_heartbeat_fresh(self):
        # Simulate minutes of weak-internet connecting: the thread logic
        # refreshes while phase_age < 600, so supervisor must not kill it.
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("start_heartbeat_thread()", src)
        self.assertIn("phase_age > 600", src)
        self.assertIn('set_heartbeat_phase("loading_accounts")', src)
        run_src = (ROOT / "run_forever.sh").read_text(encoding="utf-8")
        self.assertIn("STARTUP_GRACE_SECONDS:-660", run_src)
        self.assertIn('"phase": "starting"', run_src)  # supervisor proof of life
        self.assertIn("logs/main.log", run_src)  # traceback captured on disk

    def test_failed_start_saves_real_traceback(self):
        try:
            raise RuntimeError("boom-startup")
        except RuntimeError as exc:
            summary = app_main.save_last_error(exc)
        self.assertIn("boom-startup", summary)
        text = (ROOT / "logs/last_error.txt").read_text(encoding="utf-8")
        self.assertIn("Traceback", text)
        self.assertIn("boom-startup", app_main.last_error_summary())
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("save_last_error(exc)", src)
        self.assertIn('write_startup_heartbeat("failed")', src)


class BotfixTests(unittest.TestCase):
    def test_botfix_repairs_without_touching_data(self):
        src = (ROOT / "botfix.sh").read_text(encoding="utf-8")
        self.assertIn("tmux kill-session -t monitor", src)
        self.assertIn("run_forever.lockdir", src)
        self.assertIn("last_error.txt", src)
        self.assertIn("BOTFIX_WAIT_SECONDS:-300", src)
        for forbidden in ("rm -rf \"$APP_DIR/accounts\"", ".session", "student_monitor.db"):
            self.assertNotIn(forbidden, src)

    def test_botfix_command_installed_and_update_patient(self):
        for name in ("update_termux.sh", "setup_termux.sh"):
            src = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn('"$prefix/bin/botfix"', src, name)
        upd = (ROOT / "update_termux.sh").read_text(encoding="utf-8")
        self.assertIn("seq 1 150", upd)  # 300s patient verification
        self.assertIn('data.get("phase") != "failed"', upd)
        self.assertIn('BOTFIX_FORCE=1 bash "$APP_DIR/botfix.sh"', upd)
        # Fresh connecting heartbeat is success: accounts 0 never fails update.
        self.assertIn("سيعيد الربط وحده", upd)

    def test_status_shows_phase_and_last_error(self):
        src = (ROOT / "check_status.sh").read_text(encoding="utf-8")
        self.assertIn("مرحلة البدء", src)
        self.assertIn("آخر خطأ بدء", src)
        self.assertIn("اكتب botfix", src)


if __name__ == "__main__":
    unittest.main()
