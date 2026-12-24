from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestScreenLockHardening(unittest.TestCase):
    def test_supervisor_wake_lock_notification_and_revive_job(self) -> None:
        text = (ROOT / "run_forever.sh").read_text(encoding="utf-8")
        self.assertIn("termux-wake-lock", text)
        self.assertIn('WAKE_LOCK_INTERVAL:-30', text)
        self.assertIn("termux-notification", text)
        self.assertIn("--ongoing", text)
        self.assertIn("termux-job-scheduler", text)
        self.assertIn("--persisted true", text)
        self.assertIn("revive_bot.sh", text)
        self.assertIn("revive_job.txt", text)

    def test_status_warns_about_revive_and_battery(self) -> None:
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("revive_job.txt", main)
        self.assertIn("Termux:API", main)
        self.assertIn("غير مقيدة", main)
        check = (ROOT / "check_status.sh").read_text(encoding="utf-8")
        self.assertIn("revive_job.txt", check)
        self.assertIn("Termux:API", check)

    def test_setup_and_update_install_termux_api(self) -> None:
        self.assertIn("termux-api", (ROOT / "setup_termux.sh").read_text(encoding="utf-8"))
        # Update only warns when Termux:API is missing; it must not block.
        update = (ROOT / "update_termux.sh").read_text(encoding="utf-8")
        self.assertIn("Termux:API غير مثبت — تحذير فقط", update)
        self.assertNotIn("pkg install -y termux-api", update)

    def test_revive_leaves_fresh_heartbeat_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "logs").mkdir()
            hb = app / "logs" / "heartbeat.json"
            hb.write_text("{}", encoding="utf-8")
            os.utime(hb, (time.time(), time.time()))
            shutil.copy(ROOT / "revive_bot.sh", app / "revive_bot.sh")
            result = subprocess.run(
                ["bash", str(app / "revive_bot.sh")],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((app / "logs" / "revive.txt").exists())


if __name__ == "__main__":
    unittest.main()
