from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from matcher import MatchOptions, StudentLeadMatcher


class TestSaudiCategories(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        kw = Path(self.tmp.name) / "keywords.json"
        kw.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
        self.m = StudentLeadMatcher(kw, ignore_competitor_ads=True)
        self.off = StudentLeadMatcher(
            kw, ignore_competitor_ads=True, options=MatchOptions(smart_enabled=False, ai_enabled=False)
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_all_categories_saudi_phrasing(self) -> None:
        samples = [
            # واجبات
            "السلام عليكم، يا شباب ابي احد يحل لي الواجب",
            "تكفون مين يحل واجبات؟",
            "يا بنات مين تحل واجب الاحصاء",
            # مشاريع
            "ابغى احد يخلص لي مشروع التخرج",
            "مين يسوي مشاريع برمجة؟",
            "ابي مشروع جاهز ضروري",
            # تكاليف
            "احد يعرف شخص يسوي التكليف؟",
            "احتاج التكليف قبل التسليم، مين يخلصه",
            # أعذار طبية
            "يا شباب ابي عذر طبي صحتي",
            "ابغى عذر طبي بباركود",
            "مين يطلع عذر ورقي؟",
            "تكفون احتاج عذر طبي اليوم",
            # مرافق مريض
            "ابي عذر مرافق مريض",
            "مين يسوي عذر مرافق بباركود؟",
            "كنت مرافق بالمستشفى، ابغى عذر مرافق للجامعة",
            # دراسات عليا
            "ابي احد يكتب لي رسالة ماجستير",
            "مين يسوي تحليل SPSS لرسالة الدكتوراه؟",
            "احتاج احد يجهز لي خطة بحث",
            "ابغى احد يعدل لي الاطار النظري لرسالة الماجستير",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertTrue(self.m.match(text).matched, text)

    def test_negatives(self) -> None:
        for text in [
            "الواجب بيتسلم بكرا",
            "متى تسليم المشروع يا شباب؟",
            "احد يعرف متى تسليم الواجب؟",
            "ابي جدول اختبارات كلية الرس للبنات وين القاه؟",
            "سلمت التكليف الحمد لله",
            "نقدم حل واجبات ومشاريع واعذار طبية باسعار مناسبة للتواصل",
            "متوفر عذر طبي صحتي بباركود، احجز الان",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.m.match(text).matched, text)

    def test_smart_toggle_off(self) -> None:
        self.assertFalse(self.off.match("ابي احد يحل لي الواجب").matched)
        self.assertFalse(self.off.match("ابي عذر طبي صحتي").matched)


if __name__ == "__main__":
    unittest.main()
