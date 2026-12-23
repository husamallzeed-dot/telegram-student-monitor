import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from ai_classifier import LocalAIClassifier, classify_external, classify_local
from matcher import MatchOptions, StudentLeadMatcher


class LocalAITests(unittest.TestCase):
    def test_categories(self):
        cases = {
            "السلام عليكم يا شباب ابي احد يحل واجبات": "homework",
            "تكفون مين يسوي مشروع تخرج": "projects",
            "ابغى احد يخلص لي التكليف": "assignments",
            "ابي عذر طبي صحتي بباركود": "medical_excuse",
            "احتاج عذر مرافق مريض ورقي": "companion_excuse",
            "مين يساعدني في رسالة الماجستير": "postgraduate",
        }
        for text, cat in cases.items():
            result = classify_local(text)
            self.assertTrue(result.matched, text)
            self.assertEqual(result.category, cat, text)
            self.assertGreaterEqual(result.confidence, 0.62)

    def test_rejects_info_and_ads(self):
        self.assertFalse(classify_local("متى تسليم الواجب؟").matched)
        self.assertFalse(classify_local("نقدم حل واجبات باسعار مناسبة للتواصل").matched)
        self.assertFalse(classify_local("الواجب صعب").matched)

    def test_user_example_training(self):
        clf = LocalAIClassifier(["ابي احد يجهز لي ملف الانجاز"])
        result = clf.classify("تكفون ابغى شخص يجهز ملف الانجاز")
        self.assertTrue(result.matched)

    def test_matcher_ai_toggle(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "keywords.json"
            path.write_text(json.dumps({"categories": {}, "exclude_words": []}), encoding="utf-8")
            on = StudentLeadMatcher(path, options=MatchOptions(smart_enabled=False, ai_enabled=True))
            off = StudentLeadMatcher(path, options=MatchOptions(smart_enabled=False, ai_enabled=False))
            text = "يا شباب ابي عذر مرافق مريض بباركود"
            self.assertTrue(on.match(text).matched)
            self.assertEqual(on.match(text).ai_category, "companion_excuse")
            self.assertFalse(off.match(text).matched)

    def test_external_off_without_key(self):
        result = asyncio.run(classify_external("ابي احد يحل واجبات", api_key="", model=""))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
