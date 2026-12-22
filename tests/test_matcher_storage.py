from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from config import Settings
from matcher import StudentLeadMatcher, normalize_text
from storage import AlertStorage

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEYWORDS = ROOT / "keywords.json"


class TestArabicMatcher(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.kw_path = Path(self.tmpdir.name) / "keywords.json"
        shutil.copy(DEFAULT_KEYWORDS, self.kw_path)
        self.matcher = StudentLeadMatcher(self.kw_path, ignore_competitor_ads=True)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_normalization(self) -> None:
        self.assertEqual(normalize_text("أحتاج مشرووووع تَخَرُّج"), "احتاج مشروع تخرج")
        self.assertEqual(normalize_text("المُدَرِّسَة الخصوصى"), "المدرسه الخصوصي")
        self.assertEqual(normalize_text("مــــطــــلــــوب"), "مطلوب")

    def test_matches_real_student_leads(self) -> None:
        samples = [
            "السلام عليكم احتاج احد يسويلي مشروع تخرج بايثون بمقابل",
            "بالله يا جماعة ابي أحد يحل واجب الرياضيات اليوم ضروري",
            "محتاجة شخص يسوي لي عرض بوربوينت احترافي عن الذكاء الاصطناعي",
            "مين يعرف يحل اسايمنت جافا على الخاص؟",
            "أبغى مساعدة في كتابة بحث وتقرير قبل بكرة",
            "عايز حد يشرح لي مادة قواعد البيانات للميد",
            "مطلوب شخص يسوي لي موقع HTML و CSS مستعجل",
            "Can anyone help me solve my python assignment today?",
        ]
        for text in samples:
            with self.subTest(text=text):
                res = self.matcher.match(text)
                self.assertTrue(res.matched, f"Expected match for: {text}")
                self.assertTrue(len(res.categories) >= 1)

    def test_handles_prefixes_and_elongation(self) -> None:
        res = self.matcher.match("أحتااااج أحد يحل لي بالواجب ومشرووووع المادة")
        self.assertTrue(res.matched)
        self.assertIn("واجبات", res.categories)
        self.assertIn("مشاريع", res.categories)

    def test_excludes_competitor_ads(self) -> None:
        ads = [
            "نقدم خدمات طلابية متكاملة حل واجبات ومشاريع تخرج بأسعار مناسبة للتواصل واتساب",
            "متوفر حل جميع الواجبات والاختبارات بدقة عالية وضمان الفل مارك",
            "نعمل بحوث وتقارير ومشاريع تخرج تواصل معنا عبر https://wa.me/966501234567",
            "فريق متخصص لعمل مشاريع البرمجة والتخرج، للتواصل خاص +966 50 123 4567",
        ]
        for ad in ads:
            with self.subTest(ad=ad):
                res = self.matcher.match(ad)
                self.assertFalse(res.matched, f"Expected ad exclusion for: {ad}")
                self.assertTrue(bool(res.excluded_reason))

    def test_ignores_non_lead_chatter_and_ascii_substrings(self) -> None:
        chatter = [
            "صباح الخير يا شباب كيف الاختبار اليوم؟",
            "الحمد لله سلمت المشروع امس وارتحت",
            "please show me how to open this app",
            "تمام يعطيك العافية",
        ]
        for text in chatter:
            with self.subTest(text=text):
                res = self.matcher.match(text)
                self.assertFalse(res.matched, f"Expected non-match for: {text}")

    def test_add_and_remove_keyword_persistence(self) -> None:
        self.assertTrue(self.matcher.add_keyword("سيميولينك", category="مشاريع"))
        self.assertFalse(self.matcher.add_keyword("سيميولينك", category="مشاريع"))

        reloaded = StudentLeadMatcher(self.kw_path)
        res = reloaded.match("احتاج مساعدة في سيميولينك")
        self.assertTrue(res.matched)

        removed = reloaded.remove_keyword("سيميولينك")
        self.assertEqual(removed, ["مشاريع"])

        reloaded2 = StudentLeadMatcher(self.kw_path)
        res2 = reloaded2.match("احتاج مساعدة في سيميولينك")
        self.assertFalse(res2.matched)

    def test_add_and_remove_exclude_persistence(self) -> None:
        self.assertTrue(self.matcher.add_exclude("مكتب الإبداع"))
        res = self.matcher.match("احتاج احد يحل واجب - مكتب الإبداع")
        self.assertFalse(res.matched)
        self.assertTrue(self.matcher.remove_exclude("مكتب الإبداع"))


class TestStorageAndSettings(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.storage = AlertStorage(Path(self.tmpdir.name) / "test.db")

    def tearDown(self) -> None:
        self.storage.close()
        self.tmpdir.cleanup()

    def test_dedup_stats_and_pause(self) -> None:
        msg = "احتاج احد يحل واجب الفيزياء ضروري"
        self.assertFalse(self.storage.is_duplicate(msg, dedup_hours=24))
        self.storage.record_alert(
            chat_id=-1001,
            chat_title="طلاب الهندسة",
            sender_id=42,
            sender_name="أحمد",
            sender_username="ahmed",
            message_id=10,
            message_link="https://t.me/test/10",
            categories=["واجبات"],
            keywords=["واجب"],
            confidence="عالية 🔥",
            message_text=msg,
        )
        # Same message with minor Arabic normalization difference should be deduplicated
        self.assertTrue(self.storage.is_duplicate("أحتاااج احد يحل واجب الفيزياء ضروري", dedup_hours=24))
        stats = self.storage.get_stats()
        self.assertEqual(stats["today"], 1)
        self.assertEqual(stats["total"], 1)

        self.assertFalse(self.storage.is_paused())
        self.storage.set_paused(True)
        self.assertTrue(self.storage.is_paused())

    def test_settings_chat_filtering(self) -> None:
        s_all = Settings(api_id=1, api_hash="abc", monitor_mode="all", excluded_chat_ids={-1009})
        self.assertTrue(s_all.should_monitor_chat(-1001))
        self.assertFalse(s_all.should_monitor_chat(-1009))
        self.assertFalse(s_all.should_monitor_chat(-1002, is_channel=True))

        s_wl = Settings(
            api_id=1,
            api_hash="abc",
            monitor_mode="whitelist",
            allowed_chat_ids={-1005},
            session_string="1BVtsOHw...",
        )
        self.assertTrue(s_wl.should_monitor_chat(-1005))
        self.assertFalse(s_wl.should_monitor_chat(-1001))
        self.assertEqual(s_all.session_string, "")
        self.assertEqual(s_wl.session_string, "1BVtsOHw...")

    def test_advanced_storage_features(self) -> None:
        from datetime import datetime, timedelta, timezone

        aid = self.storage.record_alert(
            chat_id=-1001,
            chat_title="طلاب الهندسة",
            sender_id=42,
            sender_name="أحمد",
            sender_username="ahmed",
            message_id=11,
            message_link="https://t.me/test/11",
            categories=["واجبات"],
            keywords=["واجب"],
            confidence="عالية 🔥",
            message_text="احتاج احد يحل واجب الرياضيات",
        )
        self.storage.mark_alert_handled(aid, True)
        self.assertEqual(self.storage.get_stats()["handled_today"], 1)
        self.assertEqual(self.storage.get_daily_summary(24)["handled"], 1)

        self.storage.add_excluded_chat(-1007, "مجموعة مزعجة")
        self.assertIn(-1007, self.storage.get_excluded_chat_ids())
        self.assertTrue(self.storage.remove_excluded_chat(-1007))
        self.assertNotIn(-1007, self.storage.get_excluded_chat_ids())

        self.storage.set_pause_until(datetime.now(timezone.utc) + timedelta(hours=1))
        self.assertTrue(self.storage.is_paused())
        self.storage.set_pause_until(datetime.now(timezone.utc) - timedelta(seconds=5))
        self.assertFalse(self.storage.is_paused())

        acc_id = self.storage.add_account(
            label="حساب 2",
            phone="+967700000000",
            session_path="accounts/acc_1",
            user_id=99,
            username="u2",
            display_name="ثاني",
        )
        self.assertEqual(len(self.storage.list_accounts()), 1)
        self.assertIsNotNone(self.storage.remove_account(acc_id))
        self.assertEqual(len(self.storage.list_accounts()), 0)

        self.assertEqual(self.storage.get_latest_chat_title(-1001), "طلاب الهندسة")
        self.assertEqual(self.storage.get_latest_chat_title(-9999), "")

    def test_alert_bot_token_flags(self) -> None:
        s_none = Settings(api_id=1, api_hash="abc")
        self.assertFalse(s_none.has_alert_bot_token)
        self.assertFalse(s_none.use_alert_bot)

        s_token_only = Settings(api_id=1, api_hash="abc", alert_bot_token="123:tok")
        self.assertTrue(s_token_only.has_alert_bot_token)
        self.assertFalse(s_token_only.use_alert_bot)

        s_both = Settings(
            api_id=1, api_hash="abc", alert_bot_token="123:tok", alert_bot_chat_id="42"
        )
        self.assertTrue(s_both.has_alert_bot_token)
        self.assertTrue(s_both.use_alert_bot)


if __name__ == "__main__":
    unittest.main()
