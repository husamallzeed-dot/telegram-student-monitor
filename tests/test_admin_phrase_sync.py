"""مزامنة جمل المالك ونائب المالك دون خلط المشتركين."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


def make_bot():
    bot = main.SimpleBot.__new__(main.SimpleBot)
    bot.owner_id = "111"
    bot.deputy_ids = {"222"}
    bot.store = {
        "111": {"phrases": ["ابغى أحد يسوي بحث", "أبي مصمم عروض تقديمية"],
                "expires": time.time() + 86400},
        "222": {"phrases": ["أبي مصمم عروض تقديمية", "احتاج أحد يراجع مشروعي"],
                "expires": time.time() + 86400},
        "333": {"phrases": ["جملة مشترك خاصة به"], "expires": time.time() + 86400},
    }
    bot.settings = {}
    bot.paused = False
    return bot


class AdminPhraseSyncTests(unittest.TestCase):
    def test_merge_dedup_and_client_isolation(self):
        bot = make_bot()
        self.assertTrue(bot.sync_admin_phrases())
        self.assertEqual(bot.phrases_for("111"), bot.phrases_for("222"))
        self.assertEqual(len(bot.phrases_for("111")), 3)
        self.assertEqual(bot.store["333"]["phrases"], ["جملة مشترك خاصة به"])

    def test_miniapp_add_and_delete_sync_both_ways(self):
        bot = make_bot()
        with patch.object(main, "save_clients", lambda data: None), \
             patch.object(main, "save_settings", lambda data: None):
            bot.apply_miniapp_save("111", True, {
                "add_phrases": ["ابغى أحد يجهز ملف إنجاز"]})
            self.assertIn("ابغى أحد يجهز ملف إنجاز", bot.phrases_for("222"))
            bot.apply_miniapp_save("222", True, {
                "del_phrases": ["ابغى أحد يسوي بحث"]})
            self.assertNotIn("ابغى أحد يسوي بحث", bot.phrases_for("111"))
            self.assertEqual(bot.store["333"]["phrases"], ["جملة مشترك خاصة به"])


if __name__ == "__main__":
    unittest.main()
