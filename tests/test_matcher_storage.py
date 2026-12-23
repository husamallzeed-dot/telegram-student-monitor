from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from config import Settings
from matcher import StudentLeadMatcher, normalize_text
from storage import AlertStorage

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEYWORDS = ROOT / "keywords.json"
SEED_KEYWORDS = {
    "require_intent": True,
    "strictness": "balanced",
    "strong_intent_words": ["بمقابل", "يحللي", "يسويلي"],
    "intent_words": ["احتاج", "ابي", "ابغى", "مساعدة", "مطلوب", "مين", "احد"],
    "ambiguous_keywords": ["فاينل", "ملخص", "تجميعات"],
    "categories": {
        "واجبات": ["واجب", "واجبات"],
        "مشاريع": ["مشروع", "مشاريع"],
        "بحوث وتقارير": ["بحث", "تقرير"],
        "اختبارات وشرح": ["فاينل", "اختبار"],
    },
    "strong_phrases": [],
    "noise_phrases": ["متى الاختبار", "موقع الجامعة", "ملخص", "تجميعات", "متى الكويز", "قاعة الاختبار", "حفل التخرج"],
    "exclude_words": ["نقدم", "متوفر", "خدمات طلابية", "فريق متخصص", "تواصل معنا", "نعمل"],
}


def write_seed_keywords(path: Path) -> None:
    path.write_text(json.dumps(SEED_KEYWORDS, ensure_ascii=False), encoding="utf-8")




class TestArabicMatcher(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.kw_path = Path(self.tmpdir.name) / "keywords.json"
        write_seed_keywords(self.kw_path)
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
        self.assertTrue(self.matcher.add_keyword("لابفيو", category="مشاريع"))
        self.assertFalse(self.matcher.add_keyword("لابفيو", category="مشاريع"))

        reloaded = StudentLeadMatcher(self.kw_path)
        res = reloaded.match("احتاج مساعدة في لابفيو")
        self.assertTrue(res.matched)

        removed = reloaded.remove_keyword("لابفيو")
        self.assertEqual(removed, ["مشاريع"])

        reloaded2 = StudentLeadMatcher(self.kw_path)
        res2 = reloaded2.match("احتاج مساعدة في لابفيو")
        self.assertFalse(res2.matched)

    def test_clear_all_keywords_keeps_structure(self) -> None:
        self.assertGreater(self.matcher.clear_all_keywords(), 0)
        reloaded = StudentLeadMatcher(self.kw_path)
        self.assertEqual(reloaded.stats()["keywords"], 0)
        self.assertEqual(reloaded.stats()["strong_phrases"], 0)
        self.assertEqual(reloaded.stats()["exclude_words"], 0)
        self.assertTrue(all(not words for words in reloaded.categories.values()))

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


class TestUpgradedAccuracyAndUI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.kw_path = Path(self.tmpdir.name) / "keywords.json"
        write_seed_keywords(self.kw_path)
        self.matcher = StudentLeadMatcher(self.kw_path, ignore_competitor_ads=True)
        self.storage = AlertStorage(Path(self.tmpdir.name) / "upgrade.db")

    def tearDown(self) -> None:
        self.storage.close()
        self.tmpdir.cleanup()

    def test_dialect_attached_pronouns_match(self) -> None:
        leads = [
            "مين يسويلي عرض بوربوينت قبل بكرة؟",
            "احد يحللي واجب الاحصاء بمقابل",
            "ابغى شخص يصمملي بوستر للمشروع",
            "ممكن احد يشرحلي مادة الخوارزميات؟",
            "مطلوب مبرمج فلاتر لتطبيق بسيط",
        ]
        for text in leads:
            with self.subTest(text=text):
                res = self.matcher.match(text)
                self.assertTrue(res.matched, f"Expected dialect lead match: {text}")
                self.assertIn("عالية", res.confidence)

    def test_rejects_student_chatter_and_ambiguous_noise(self) -> None:
        noise = [
            "شباب متى الاختبار ضروري بالله",
            "مين يعرف متى حفل التخرج؟",
            "احد يعرف موقع الجامعة للتسجيل",
            "ابي ملخص مادة الكيمياء اللي عنده يرسله",
            "احد عنده تجميعات الفاينل؟",
            "ضروري متى الكويز بكرة؟",
            "محتاج اعرف قاعة الاختبار وين",
        ]
        for text in noise:
            with self.subTest(text=text):
                res = self.matcher.match(text, strictness="balanced")
                self.assertFalse(res.matched, f"Expected rejection in balanced mode: {text}")
                self.assertTrue(bool(res.excluded_reason))

    def test_strictness_modes(self) -> None:
        soft_msg = "احتاج مساعدة في فاينل الرياضيات"
        self.assertFalse(self.matcher.match(soft_msg, strictness="strict").matched)
        self.assertFalse(self.matcher.match(soft_msg, strictness="balanced").matched)
        self.assertTrue(self.matcher.match(soft_msg, strictness="broad").matched)

        direct_msg = "احتاج احد يحللي واجب بايثون بمقابل"
        self.assertTrue(self.matcher.match(direct_msg, strictness="strict").matched)
        self.assertTrue(self.matcher.match(direct_msg, strictness="balanced").matched)
        self.assertTrue(self.matcher.match(direct_msg, strictness="broad").matched)

    def test_arabic_digit_phones_zero_width_and_listings_excluded(self) -> None:
        ads = [
            "محتاج تسوي مشروع؟ تواصل خاص على ٠٥٥١٢٣٤٥٦٧",
            "احتاج واجب تواصل @student_office_99",
            "خ\u200bدمات طلابية حل واجبات وبحوث ومشاريع تخرج",
            "حل جميع:\n✅ واجبات\n✅ مشاريع تخرج\n✅ بحوث وتقارير\nللتواصل خاص اسعار مناسبة",
        ]
        for ad in ads:
            with self.subTest(ad=ad):
                res = self.matcher.match(ad)
                self.assertFalse(res.matched, f"Expected competitor exclusion: {ad}")
                self.assertTrue(bool(res.excluded_reason))

    def test_strong_and_noise_phrase_persistence(self) -> None:
        self.assertTrue(self.matcher.add_strong_phrase("مطلوب مصمم كانفا"))
        self.assertFalse(self.matcher.add_strong_phrase("مطلوب مصمم كانفا"))
        self.assertTrue(self.matcher.match("مطلوب مصمم كانفا مستعجل").matched)
        self.assertTrue(self.matcher.remove_strong_phrase("مطلوب مصمم كانفا"))

        self.assertTrue(self.matcher.add_noise_phrase("توزيع الدرجات"))
        self.assertFalse(self.matcher.match("ضروري كيف توزيع الدرجات للمشروع").matched)
        self.assertTrue(self.matcher.remove_noise_phrase("توزيع الدرجات"))

    def test_multi_account_enable_disable_and_dedup(self) -> None:
        a1 = self.storage.add_account(
            label="حساب 2",
            phone="+967711111111",
            session_path="accounts/acc_1",
            user_id=101,
            username="acc_one",
            display_name="أول",
        )
        self.assertIsNotNone(self.storage.get_account_by_user_id(101))
        self.assertTrue(self.storage.set_account_enabled(a1, False))
        self.assertEqual(len(self.storage.list_accounts()), 0)
        self.assertEqual(len(self.storage.list_all_accounts()), 1)
        self.assertTrue(self.storage.set_account_enabled(a1, True))
        self.assertEqual(len(self.storage.list_accounts()), 1)
        self.assertGreaterEqual(self.storage.next_account_number(), 3)

    def test_phone_normalization(self) -> None:
        from bot_control import normalize_phone_input

        self.assertEqual(normalize_phone_input("00967 77 123-4567"), "+967771234567")
        self.assertEqual(normalize_phone_input("٩٦٦٥٠١٢٣٤٥٦٧"), "+966501234567")
        self.assertEqual(normalize_phone_input("+967 71 000 0000"), "+967710000000")

    def test_alert_html_and_ui_helpers(self) -> None:
        from datetime import datetime, timezone

        from notifier import build_alert_markup, format_alert_html
        from ui import format_yemen_time, progress_bar, render_startup_banner, score_bar

        res = self.matcher.match("احتاج احد يسويلي مشروع تخرج بايثون بمقابل")
        html_msg = format_alert_html(
            chat_title="طلاب الحاسوب",
            sender_name="سالم",
            sender_id=55,
            sender_username="salem",
            message_text="احتاج احد يسويلي مشروع تخرج بايثون بمقابل",
            message_link="https://t.me/cs_group/77",
            result=res,
            account_label="حساب 2 (علي)",
            timestamp=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.assertIn("طلب جديد", html_msg)
        self.assertIn("03:30 م", html_msg)  # 12:30 UTC == 15:30 Yemen (UTC+3)
        self.assertIn("حساب 2 (علي)", html_msg)
        self.assertNotIn("دقة عالية", html_msg)

        markup = build_alert_markup(
            alert_id=1, chat_id=-1001, message_link="https://t.me/cs_group/77", sender_username="salem"
        )
        self.assertEqual(len(markup["inline_keyboard"]), 4)
        self.assertIn("50%", progress_bar(1, 2))
        self.assertIn("8/10", score_bar(8))
        self.assertIn("2026-12-23", format_yemen_time(datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)))
        banner = render_startup_banner(
            accounts_active=2,
            accounts_total=2,
            monitor_mode="all",
            strictness_label="متوازن (موصى به)",
            delivery_mode="Bot API",
            kw_stats=self.matcher.stats(),
            today_alerts=4,
            total_alerts=25,
        )
        self.assertIn("بوت مراقبة الطلبات", banner)


if __name__ == "__main__":
    unittest.main()
