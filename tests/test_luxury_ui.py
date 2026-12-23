import unittest
from datetime import datetime, timezone

from bot_control import main_menu_markup
from matcher import MatchResult
from notifier import build_alert_markup, format_alert_html
from ui import brand_footer, brand_header, render_startup_banner


class SimpleUiTests(unittest.TestCase):
    def test_header_is_simple(self):
        self.assertEqual(brand_header("القائمة"), "<b>القائمة</b>")
        self.assertIn("غير مقيدة", brand_footer())

    def test_owner_menu_keeps_callbacks_and_clear_labels(self):
        markup = main_menu_markup(False, accounts_count=3)
        callbacks = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
        self.assertEqual(
            callbacks,
            ["status", "summary", "kw_hub", "test_msg", "accounts", "groups",
             "pause_menu", "settings", "clients"],
        )
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("الحسابات · 3", labels)
        self.assertIn("التحكم", labels)
        self.assertNotIn("الإعدادات", labels)

    def test_alert_is_short_and_clear(self):
        result = MatchResult(
            matched=True, score=9, confidence="عالية", categories=["واجبات"],
            keywords=["يحل واجبات"], strong_phrases=[], reason="طلب خدمة واضح",
            link_types=["whatsapp"],
        )
        text = format_alert_html(
            chat_title="مجموعة الطلاب", sender_name="سالم", sender_id=55,
            sender_username="salem", message_text="ابي احد يحل واجبات",
            message_link="https://t.me/group/1", result=result,
            account_label="حساب العميل", timestamp=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        for expected in ["طلب جديد", "ابي احد يحل واجبات", "المجموعة:", "المرسل:", "الحساب:", "الوقت:", "فتح الرسالة", "03:30 م"]:
            self.assertIn(expected, text)
        for removed in ["فرصة ذهبية", "قوة الإشارة", "سبب الالتقاط", "الإشارات", "الرفيق الأكاديمي"]:
            self.assertNotIn(removed, text)
        markup = build_alert_markup(alert_id=1, chat_id=-1, message_link="https://t.me/group/1", sender_username="salem")
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["فتح الرسالة", "مناسبة", "استبعاد نهائي", "تم التواصل", "كتم المجموعة", "رد جاهز", "القائمة"])
        callbacks = [b.get("callback_data") for row in markup["inline_keyboard"] for b in row]
        self.assertIn("done:1:-1", callbacks)
        self.assertIn("mute:-1", callbacks)
        self.assertIn("menu", callbacks)

    def test_startup_banner_has_no_old_brand(self):
        banner = render_startup_banner(
            accounts_active=1, accounts_total=1, monitor_mode="all",
            strictness_label="متوازن", delivery_mode="Bot API",
            kw_stats={"keywords": 1, "strong_phrases": 1, "exclude_words": 1},
            today_alerts=0, total_alerts=0,
        )
        self.assertIn("بوت مراقبة الطلبات", banner)
        self.assertNotIn("الرفيق الأكاديمي", banner)
        self.assertNotIn("Academic Companion", banner)


if __name__ == "__main__":
    unittest.main()
