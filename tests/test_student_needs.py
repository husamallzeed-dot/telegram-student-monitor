from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ai_classifier import TRAINING_EXAMPLES
from matcher import StudentLeadMatcher


class TestStudentNeeds(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        kw = Path(self.tmp.name) / "keywords.json"
        kw.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
        self.m = StudentLeadMatcher(kw, ignore_competitor_ads=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_all_training_sentences_match(self) -> None:
        # Only the owner's ten services alert now; translation/editing/
        # programming/design/CV training examples stay silent.
        ten = {"homework", "projects", "assignments", "medical_excuse",
               "companion_excuse", "postgraduate", "research", "reports",
               "presentations", "exams", "tutoring", "summaries", "statistics"}
        for category, examples in TRAINING_EXAMPLES.items():
            if category not in ten:
                continue
            for text in examples:
                with self.subTest(category=category, text=text):
                    self.assertTrue(self.m.match(text).matched, text)

    def test_expanded_student_needs(self) -> None:
        for text in [
            "السلام عليكم يا شباب، ابي احد يكتب لي بحث جامعي",
            "تكفون مين يجهز تقرير التدريب؟",
            "ابغى احد يصمم لي عرض بوربوينت",
            "احد يعرف شخص يحل كويز اونلاين؟",
            "ابي مدرس يشرح لي مادة الرياضيات",
            "مين يلخص لي المنهج قبل الاختبار؟",
            "ابي احد يدقق وينسق البحث",
            "تكفون مين يسوي تحليل SPSS؟",
            "مين يجهز لي خطة بحث ماجستير؟",
            "ابغى عذر مرافق مريض بباركود",
        ]:
            with self.subTest(text=text):
                self.assertTrue(self.m.match(text).matched, text)

    def test_outside_ten_services_silent(self) -> None:
        for text in ["احتاج مترجم يترجم لي المقال", "ابغى مبرمج يسوي لي تطبيق جوال",
                     "احد يعرف مصمم يسوي بوستر؟", "ابي احد يكتب لي سيرة ذاتية"]:
            with self.subTest(text=text):
                self.assertFalse(self.m.match(text).matched, text)

    def test_unrelated_and_single_words_rejected(self) -> None:
        for text in [
            "واجبات", "مشروع", "بحث", "ابي", "عذر طبي",
            "ابي انزل مادة بس يرفض يقول قيد على مجال الدراسه؟",
            "ابي جدول اختبارات كلية الرس للبنات وين القاه؟",
            "متى يفتح القبول والتسجيل؟",
            "احد يعرف موقع الجامعة؟",
            "اللي تبي نقل للجامعه من غرب الرياض https://t.me/+AbCdEfGh1234",
            "chat.whatsapp.com/AbCdEfGh1234",
            "نقدم حل واجبات ومشاريع وبحوث باسعار مناسبة للتواصل",
            "متوفر عذر طبي صحتي بباركود احجز الان",
            "سلمت البحث الحمد لله",
            "متى تسليم التقرير يا شباب؟",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.m.match(text).matched, text)


if __name__ == "__main__":
    unittest.main()
