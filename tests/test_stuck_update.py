from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestStuckUpdate(unittest.TestCase):
    def test_update_kills_all_old_and_clears_stale_state(self) -> None:
        text = (ROOT / "update_termux.sh").read_text(encoding="utf-8")
        self.assertIn("app_pids()", text)
        self.assertIn("wait_app_dead 15", text)
        self.assertIn("stop_app_processes KILL", text)
        self.assertIn("heartbeat.stale.json", text)
        self.assertIn("run_forever.lockdir", text)
        self.assertIn("الحسابات المتصلة الآن", text)
        # Missing Termux:API warns only; update never installs/blocks on it.
        self.assertIn("تحذير فقط", text)
        self.assertNotIn("pkg install -y termux-api", text)

    def test_fast_revive_thresholds(self) -> None:
        revive = (ROOT / "revive_bot.sh").read_text(encoding="utf-8")
        self.assertIn("REVIVE_FRESH_SECONDS:-90", revive)
        self.assertIn("REVIVE_STUCK_SECONDS:-90", revive)
        run = (ROOT / "run_forever.sh").read_text(encoding="utf-8")
        self.assertIn("HEARTBEAT_STALE_SECONDS:-90", run)
        self.assertIn("STARTUP_GRACE_SECONDS:-660", run)

    def test_revive_replaces_stuck_session_quickly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "logs").mkdir()
            hb = app / "logs" / "heartbeat.json"
            hb.write_text('{"accounts": []}', encoding="utf-8")
            old = time.time() - 316  # screenshot: heartbeat age 316s, 0/6
            os.utime(hb, (old, old))
            shutil.copy(ROOT / "revive_bot.sh", app / "revive_bot.sh")
            (app / "run_forever.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            bindir = app / "bin"
            bindir.mkdir()
            log = app / "tmux.log"
            (bindir / "tmux").write_text(
                "#!/bin/sh\n"
                f'echo "$@" >> "{log}"\n'
                'case "$1" in has-session) exit 0;; *) exit 0;; esac\n',
                encoding="utf-8",
            )
            (bindir / "tmux").chmod(0o755)
            env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
            result = subprocess.run(
                ["bash", str(app / "revive_bot.sh")],
                capture_output=True, text=True, timeout=30, env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = log.read_text(encoding="utf-8")
            self.assertIn("kill-session", calls)
            self.assertIn("new-session", calls)


if __name__ == "__main__":
    unittest.main()
