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

    def test_unseen_saudi_paraphrases(self):
        # None of these sentences is stored verbatim in training data.
        positives = [
            "يلزمني واحد ينجز لي بحث التخرج قبل الخميس",
            "من يفزع لي يضبط تكليف التسويق الليلة",
            "ودي بشخص يشتغل على عرض المادة ويخلصه",
            "عندي تسليم بكرا ومحتاجة وحده تكتب التقرير",
            "تكفى احد حوله مهندس يخلص مشروع الشبكات",
            "نفسي بمدرس يفهمني الاحصاء قبل الكويز",
            "مضطر اطلع عذر صحتي اليوم من يعرف احد",
            "يا جماعة من عنده خبرة يراجع رسالتي ويدققها",
            "احد يسوي مشاريع",
        ]
        for text in positives:
            result = classify_local(text, "conservative")
            self.assertTrue(result.matched, text)
            self.assertGreaterEqual(result.confidence, 0.8, text)

    def test_hard_negatives_same_words_no_request(self):
        negatives = [
            "متى موعد تسليم مشروع التخرج",
            "وش رايكم اخذ مادة الذكاء الاصطناعي هالترم",
            "تتذكرون يوم طلبوا بوستر وسويناه",
            "نقدم مشاريع تخرج بضمان للتواصل خاص",
            "https://t.me/abc/123",
            "خلصت واجب الرياضيات وسلمته",
            "الدكتور قال التكليف الاسبوع الجاي",
            "هل عذر صحتي ينقبل عند الجامعة",
            "ابي انزل مادة بس النظام رافض",
            "و اذكر اول موضوع كانو طالبين تسوي بوستر بعد و نص الشباب هجت معهم",
            "تنصحوني انزل المواد الذاتية ولا لا",
        ]
        for text in negatives:
            self.assertFalse(classify_local(text, "conservative").matched, text)

    def test_feedback_teaches_and_excludes(self):
        pos = classify_local(
            "تكفون ابغى شخص يجهز ملف الانجاز",
            positive_feedback=["ابي احد يجهز لي ملف الانجاز"],
        )
        self.assertTrue(pos.matched)
        neg = classify_local(
            "تكفون ابغى احد يحل واجب الرياضيات اليوم",
            negative_feedback=["ابي احد يحل واجب الرياضيات اليوم"],
        )
        self.assertFalse(neg.matched)

    def test_external_off_without_key(self):
        result = asyncio.run(classify_external("ابي احد يحل واجبات", api_key="", model=""))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
