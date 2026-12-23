import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class UxImprovementsTests(unittest.TestCase):
    def test_botupdate_handles_local_script_changes(self):
        for name in ("setup_termux.sh", "update_termux.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("backups/update-", text, name)
            self.assertIn("git checkout -- '*.sh' keywords.json", text, name)
            self.assertIn("git pull --ff-only origin main", text, name)

    def test_update_restores_all_scripts(self):
        text = (ROOT / "update_termux.sh").read_text(encoding="utf-8")
        self.assertIn("git checkout -- '*.sh'", text)

    def test_main_menu_is_simple(self):
        from bot_control import main_menu_markup

        rows = main_menu_markup(False, 7)["inline_keyboard"]
        labels = [b["text"] for row in rows for b in row]
        self.assertEqual(len(rows), 3)
        for basic in ("الحالة", "اختبار رسالة", "التحكم"):
            self.assertIn(basic, labels)
        for hidden in ("ملخص اليوم", "الكلمات", "المجموعات"):
            self.assertNotIn(hidden, labels)

    def test_status_and_test_message_wording(self):
        text = (ROOT / "bot_control.py").read_text(encoding="utf-8")
        self.assertIn("آخر تنبيه", text)
        self.assertIn("get_recent_alerts(limit=1)", text)
        self.assertIn("رسائل حسابك المربوط نفسه لا تصلك كتنبيه", text)


if __name__ == "__main__":
    unittest.main()
