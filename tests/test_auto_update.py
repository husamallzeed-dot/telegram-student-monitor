import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AutoUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "auto_update.sh").read_text(encoding="utf-8")
        cls.main = (ROOT / "main.py").read_text(encoding="utf-8")
        cls.control = (ROOT / "bot_control.py").read_text(encoding="utf-8")
        cls.updater = (ROOT / "update_termux.sh").read_text(encoding="utf-8")

    def test_backup_pull_restart_verify(self):
        self.assertIn("backups/auto-", self.script)
        self.assertIn("git pull --ff-only origin main", self.script)
        self.assertIn("AUTO_UPDATE=1 SKIP_PULL=1 bash ./update_termux.sh", self.script)
        self.assertIn("auto_update_result.json", self.script)
        self.assertIn("accounts_connected", self.script)

    def test_rollback_to_previous_version(self):
        self.assertIn('git reset --hard "$OLD_SHA"', self.script)
        self.assertIn('"rolled_back"', self.script)
        self.assertIn("auto_update_failed_sha", self.main)

    def test_never_touches_user_data(self):
        for forbidden in ("rm -rf accounts", "rm .env", "student_monitor.db", "rm -rf sessions"):
            self.assertNotIn(forbidden, self.script)
        self.assertIn("keywords.json", self.script)  # backed up + restored

    def test_offline_and_single_instance(self):
        self.assertIn("git fetch origin main", self.script)
        self.assertIn("تأجل التحديث التلقائي", self.script)
        self.assertIn("auto_update.lockdir", self.script)

    def test_default_on_with_bot_toggle(self):
        self.assertIn('get_bool_state("auto_update_enabled", True)', self.main)
        self.assertIn('"tog_autoupd"', self.control)
        self.assertIn("تحديث تلقائي", self.control)

    def test_updater_noninteractive_in_auto_mode(self):
        self.assertIn('SKIP_PULL', self.updater)
        self.assertIn('AUTO_UPDATE', self.updater)
        self.assertIn("تخطي الأسئلة والإعداد التفاعلي", self.updater)


if __name__ == "__main__":
    unittest.main()
