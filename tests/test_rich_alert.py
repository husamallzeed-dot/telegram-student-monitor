"""بطاقة Rich Message الأحدث: شكل، أمان، مرسل، بلا زر نسخ."""
from __future__ import annotations

import unittest

import ui_format as ui

R = {"label": "confirmed", "priority": "عالية جدًا", "score": 95,
     "service": "تصميم عروض تقديمية",
     "services": ["تصميم عروض تقديمية", "تنسيق بحث"],
     "power": 88, "power_label": "قوية", "deadline": "اليوم قبل التسليم",
     "detail_chips": ["15 شريحة", "ميزانية مذكورة"],
     "subject_match": "إدارة مشاريع",
     "reasons": ["طلب صريح", "موعد اليوم"], "confidence": 92}


class TestRichAlert(unittest.TestCase):
    def test_urgent_card(self):
        rich = ui.rich_opportunity_message(
            R, "يا شباب ابي برزنتيشن ضروري اليوم <b>خطر</b>",
            group="طلاب جامعة الملك سعود", who="أحمد محمد",
            link_url="https://t.me/c/123/456", when="03:14",
            username="ahmad_99", sender_id="777")
        h = rich["html"]
        self.assertTrue(rich["is_rtl"])
        for needle in ("<h2>🚨🔴 فرصة عاجلة</h2>", "<mark>", "<blockquote>",
                       "<table bordered striped compact>", "@ahmad_99",
                       "https://t.me/ahmad_99", "tg-button",
                       'style="primary"', "<details>", "&lt;b&gt;خطر"):
            self.assertIn(needle, h)
        self.assertNotIn("copy", h.lower())
        self.assertNotIn("نسخ", h)

    def test_long_expandable_and_sender_link(self):
        rich = ui.rich_opportunity_message(R, "ابي عرض " * 80,
                                           who="سارة", sender_id="888")
        self.assertIn("<blockquote expandable>", rich["html"])
        self.assertIn("tg://user?id=888", rich["html"])

    def test_probable_warns(self):
        rich = ui.rich_opportunity_message(
            {**R, "label": "probable", "score": 60}, "يمكن احتاج عرض")
        self.assertIn("فرصة محتملة", rich["html"])
        self.assertIn("تحقق قبل التواصل", rich["html"])

    def test_markup_without_open_or_copy(self):
        m = ui.alert_markup("abc", link_url="https://t.me/c/1/2",
                            include_open=False)
        flat = [b["text"] for row in m["inline_keyboard"] for b in row]
        self.assertFalse(any("فتح الرسالة" in t or "نسخ" in t for t in flat))
        self.assertEqual(ui.validate_markup(m), [])


if __name__ == "__main__":
    unittest.main()
