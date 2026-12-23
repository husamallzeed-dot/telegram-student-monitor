from __future__ import annotations

import json
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from matcher import MatchOptions, StudentLeadMatcher, detect_links, normalize_text
from notifier import format_alert_html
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




class SmartMatcherBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.kw_path = Path(self.tmpdir.name) / "keywords.json"
        write_seed_keywords(self.kw_path)
        self.matcher = StudentLeadMatcher(self.kw_path, ignore_competitor_ads=True)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()


class TestSemanticUnderstanding(SmartMatcherBase):
    def test_paraphrases_of_homework_request(self) -> None:
        samples = [
            "ابي احد يحل واجبات",
            "أبغى شخص يخلص لي التكليف قبل بكرة",
            "محتاج مدرس يشرح لي مادة الاحصاء",
            "مين يقدر يكتب لي بحث عن الذكاء الاصطناعي؟",
            "هل يوجد أحد يسوي مشروع التخرج؟",
            "عايز حد يعمل لي عرض بوربوينت",
            "أحتــاااج وحده تحل الواجب",
            "ابي احد يضبط لي تقرير التدريب",
            "مطلوب مبرمج يسوي تطبيق بسيط",
            "بدي شخص يترجم لي مقال",
            "abi a7d y7l wajbat",
            "need someone to solve my homework",
        ]
        for text in samples:
            with self.subTest(text=text):
                res = self.matcher.match(text)
                self.assertTrue(res.matched, text)
                self.assertIn("فهم ذكي", res.reason)

    def test_semantic_works_without_keyword_file_entries(self) -> None:
        empty = Path(self.tmpdir.name) / "empty.json"
        empty.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
        matcher = StudentLeadMatcher(empty)
        self.assertTrue(matcher.match("ابي احد يحل واجبات").matched)

    def test_smart_off_disables_semantic(self) -> None:
        empty = Path(self.tmpdir.name) / "empty2.json"
        empty.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
        matcher = StudentLeadMatcher(empty, options=MatchOptions(smart_enabled=False))
        self.assertFalse(matcher.match("ابي احد يحل واجبات").matched)

    def test_sensitivity_levels(self) -> None:
        soft = "عندي واجب بكرة"  # task only, no want/person/action
        broad = StudentLeadMatcher(
            self.kw_path, options=MatchOptions(sensitivity="broad")
        )
        # Broad still needs a request signal beyond the task word itself.
        self.assertFalse(broad.match(soft).matched)
        self.assertTrue(broad.match("احد عنده واجب الاحصاء؟").matched)
        empty = Path(self.tmpdir.name) / "empty3.json"
        empty.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
        conservative = StudentLeadMatcher(
            empty, options=MatchOptions(sensitivity="conservative")
        )
        self.assertTrue(conservative.match("ابي احد يحل واجبات").matched)
        self.assertFalse(conservative.match("احد يحل واجبات").matched)

    def test_info_questions_and_chatter_rejected(self) -> None:
        for text in [
            "متى الاختبار يا شباب؟",
            "احد يعرف موقع الجامعة للتسجيل",
            "مين عنده ملخص المادة؟",
            "سلمت الواجب الحمد لله",
            "كيف افتح المنصة؟",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.matcher.match(text).matched, text)

    def test_competitor_offers_rejected(self) -> None:
        ads = [
            "نقدم حل واجبات ومشاريع بأسعار مناسبة للتواصل واتساب",
            "متوفر حل جميع الواجبات والاختبارات خصم خاص احجز الآن",
            "خدماتنا: بحوث وتقارير ومشاريع جاهزة للطلب والاستفسار",
            "فريق متخصص لعمل مشاريع التخرج تواصل معنا wa.me/966501234567",
        ]
        for ad in ads:
            with self.subTest(ad=ad):
                res = self.matcher.match(ad)
                self.assertFalse(res.matched, ad)
                self.assertTrue(res.excluded_reason)

    def test_normalization_variants(self) -> None:
        self.assertEqual(normalize_text("أبغىٰ واجباات"), "ابغي واجبات")
        self.assertTrue(self.matcher.match("أَبْغَى أَحَد يَحِلّ الوَاجِبَات").matched)


class TestLinkUnderstanding(SmartMatcherBase):
    def test_detect_link_types(self) -> None:
        cases = {
            "https://chat.whatsapp.com/AbCdEfGh1234": "whatsapp",
            "chat. WhatsApp. com/AbCdEfGh1234": "whatsapp",
            "chat[dot]whatsapp[dot]com/AbCdEfGh1234": "whatsapp",
            "https://wa.me/967700000000": "whatsapp",
            "wa . me / 967700000000": "whatsapp",
            "https://api.whatsapp.com/send?phone=967700000000": "whatsapp",
            "whatsapp://send?phone=967700000000": "whatsapp",
            "https://t.me/+AbCdEfGh1234": "telegram_invite",
            "t . me / +AbCdEfGh1234": "telegram_invite",
            "https://t.me/joinchat/AbCdEfGh1234": "telegram_invite",
            "telegram.me/+AbCdEfGh1234": "telegram_invite",
            "tg://join?invite=AbCdEfGh1234": "telegram_invite",
            "https://t.me/somechannel": "telegram",
            "telegram.me/somegroup": "telegram",
        }
        for text, kind in cases.items():
            with self.subTest(text=text):
                hits = detect_links(text)
                self.assertTrue(hits, text)
                self.assertEqual(hits[0].kind, kind)

    def test_link_alerts_and_classification(self) -> None:
        res = self.matcher.match("رابط قروب المادة chat. WhatsApp. com/AbCdEfGh1234")
        self.assertTrue(res.matched)
        self.assertIn("رابط واتساب", res.categories)
        self.assertEqual(res.link_types, ["whatsapp"])
        res = self.matcher.match("انضموا t.me/+AbCdEfGh1234")
        self.assertTrue(res.matched)
        self.assertIn("رابط دعوة تليجرام", res.categories)

    def test_link_toggles_off(self) -> None:
        matcher = StudentLeadMatcher(
            self.kw_path,
            options=MatchOptions(whatsapp_links=False, telegram_invite_links=False),
        )
        self.assertFalse(matcher.match("chat.whatsapp.com/AbCdEfGh1234").matched)
        self.assertFalse(matcher.match("t.me/+AbCdEfGh1234").matched)

    def test_link_keyword_rules(self) -> None:
        # Public telegram links match only via an explicit rule/toggle.
        self.assertFalse(self.matcher.match("https://t.me/somechannel").matched)
        self.assertTrue(self.matcher.add_keyword("روابط تليجرام", category="روابط"))
        res = self.matcher.match("https://t.me/somechannel")
        self.assertTrue(res.matched)
        self.assertIn("رابط تليجرام", res.categories)

        kw2 = Path(self.tmpdir.name) / "kw2.json"
        write_seed_keywords(kw2)
        matcher = StudentLeadMatcher(
            kw2,
            options=MatchOptions(whatsapp_links=False, telegram_invite_links=False),
        )
        self.assertTrue(matcher.add_keyword("روابط واتساب", category="روابط"))
        self.assertTrue(matcher.match("wa.me/967700000000").matched)
        self.assertFalse(matcher.match("t.me/+AbCdEfGh1234").matched)

    def test_ad_with_link_still_excluded(self) -> None:
        res = self.matcher.match(
            "نقدم حل واجبات بأسعار مناسبة للتواصل chat.whatsapp.com/AbCdEfGh1234"
        )
        self.assertFalse(res.matched)

    def test_alert_shows_link_type_and_reason(self) -> None:
        res = self.matcher.match("ابي احد يحل واجبات chat.whatsapp.com/AbCdEfGh1234")
        html = format_alert_html(
            chat_title="قروب", sender_name="طالب", sender_id=1,
            sender_username=None, message_text="ابي احد يحل واجبات",
            message_link=None, result=res, show_reason=True,
        )
        self.assertIn("رابط واتساب", html)
        self.assertIn("سبب الالتقاط", html)
        hidden = format_alert_html(
            chat_title="قروب", sender_name="طالب", sender_id=1,
            sender_username=None, message_text="ابي احد يحل واجبات",
            message_link=None, result=res, show_reason=False,
        )
        self.assertNotIn("سبب الالتقاط", hidden)


class TestPerClientSmartSettings(unittest.TestCase):
    def test_settings_isolated_per_client(self) -> None:
        from config import Settings
        from main import StudentMonitorApp

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                api_id=1, api_hash="x",
                db_path=str(Path(tmp) / "t.db"),
                keywords_file=str(DEFAULT_KEYWORDS),
                session_name=str(Path(tmp) / "sess"),
            )
            app = StudentMonitorApp(settings)
            try:
                app.set_smart_option(111, "whatsapp_links", False)
                app.set_smart_option(111, "smart_sensitivity", "broad")
                app.set_smart_option(222, "smart_enabled", False)
                self.assertFalse(app.get_smart_options(111).whatsapp_links)
                self.assertEqual(app.get_smart_options(111).sensitivity, "broad")
                self.assertTrue(app.get_smart_options(111).smart_enabled)
                self.assertFalse(app.get_smart_options(222).smart_enabled)
                self.assertTrue(app.get_smart_options(222).whatsapp_links)
                # Owner defaults untouched by clients.
                self.assertTrue(app.get_smart_options(0).whatsapp_links)
                self.assertTrue(app.get_smart_options(0).smart_enabled)
                # Bot views render per-client callbacks.
                from bot_control import AlertBotController
                ctl = AlertBotController.__new__(AlertBotController)
                ctl.app = app
                _text, markup = ctl._build_smart_view(111)
                callbacks = [
                    b["callback_data"]
                    for row in markup["inline_keyboard"] for b in row
                ]
                self.assertIn("c_tog_wa", callbacks)
                self.assertIn("c_set_sens:broad", callbacks)
                _text, markup = ctl._build_smart_view(0)
                callbacks = [
                    b["callback_data"]
                    for row in markup["inline_keyboard"] for b in row
                ]
                self.assertIn("tog_smart", callbacks)
            finally:
                app.storage.close()


if __name__ == "__main__":
    unittest.main()
