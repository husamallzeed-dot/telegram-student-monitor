from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from matcher import MatchOptions, StudentLeadMatcher


class TestFilterHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        kw = Path(self.tmp.name) / "keywords.json"
        kw.write_text(json.dumps({"categories": {}, "examples": []}), encoding="utf-8")
        self.matcher = StudentLeadMatcher(kw)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_new_saudi_phrasings_match(self) -> None:
        positives = [
            "ياشباب عندي واجب احصاء ما فهمته من يخلصه لي اليوم",
            "بنات احتاج وحده تكتب لي بحث التخرج قبل الخميس",
            "من يعرف مكتب يجهز عذر طبي بصحتي بسرعه",
            "عندي مشروع تخرج وابي مهندس يبرمجه لي",
            "تكفون ابغى ملخص مادة القانون احد يلخصها لي",
            "احد يشرح لي درس التفاضل قبل الكويز",
            "ابغى ترجمة بحثي للانجليزي من يسويها",
            "عندي عرض بوربوينت بكرا من يجهزه لي",
            "احتاج تحليل استبيان SPSS احد يسويه",
            "من تسوي لي سيره ذاتيه احترافيه",
            "ابي احد ينسق رسالة الماجستير ويدققها",
            "عندي تكليف اداره ما لحقت اخلصه من يسويه عني",
            "ابغى عذر مرافق مع امي بالمستشفى من يطلعه",
            "احد يحل كويز الرياضيات الليلة",
            "يابنات من تحل لي واجب المحاسبه ضروري",
            "ابي شخص يساعدني اخلص بحث الماجستير هالاسبوع",
            "عندي واجب بيتسلم بعد ساعه وما عرفت احله",
            "مشروعي باقي عليه يوم ولسا ما بديت فيه احد ينقذني",
            "من يقدر يخلص لي التقرير الليلة بمقابل",
            "ابغى وحده شاطره بالاحصاء تحل لي الاسئله",
        ]
        for text in positives:
            with self.subTest(text=text):
                self.assertTrue(self.matcher.match(text).matched, text)

    def test_hard_negatives_rejected(self) -> None:
        negatives = [
            "متى يبدا تسجيل المواد للفصل الجاي",
            "ابي انزل مادة بس يرفض يقول قيد على مجال الدراسه",
            "و اذكر اول موضوع كانو طالبين تسوي بوستر بعد و نص الشباب هجت معهم",
            "تنصحوني انزل المواد الذاتيه ولا لا المعدل مهم بس مين يكتب اسئلة الفاينل",
            "ابغى قناة ملخصات قون",
            "مهارات لغوية فيه قناه تشرح الدروس وفيها بعض الملخصات والاختبارات",
            "مشروع التخرج كان صعب بس خلصته الحمدلله",
            "الدكتور شرح الواجب امس وقال التسليم الاحد",
            "عندنا اختبار واجبات الاسبوع الجاي ذاكروا",
            "مين يعرف متى موعد مشروع التخرج",
            "ابي اروح الجامعة بكرا مين معه سيارة",
            "اعلان: نسوي واجبات ومشاريع باسعار منافسة تواصل واتساب",
            "نقدم خدمة حل الواجبات والمشاريع للطلاب",
            "سويت مشروعي بنفسي واخذت الدرجة كاملة",
            "الواجب سهل حليته في عشر دقايق",
            "هل البحث مطلوب يكون بالعربي او الانجليزي",
            "ابي اعرف درجات الواجب نزلت ولا لا",
            "قروبنا يشرح ملخصات كل اسبوع حياكم",
            "مين راح يحضر محاضرة المشاريع بكرا",
            "تكفون ادعوا لي عندي اختبار بكرا",
            "مين خلص الواجب يرسله لي اشوف الحل",
            "احد عنده ملخص المادة يرسله",
            "من صور سبورة المحاضرة اليوم",
            "ابي اعرف وش قال الدكتور عن المشروع",
        ]
        for text in negatives:
            with self.subTest(text=text):
                self.assertFalse(self.matcher.match(text).matched, text)

    def test_feedback_learning_generalises(self) -> None:
        opts = MatchOptions(
            positive_feedback=("عندي واجب بيتسلم بعد ساعه وما عرفت احله",),
            negative_feedback=("مين خلص الواجب يرسله لي اشوف الحل",),
        )
        self.assertTrue(
            self.matcher.match(
                "عندي تكليف بيتسلم بعد ساعه وما عرفت اسويه", options=opts
            ).matched
        )
        self.assertFalse(
            self.matcher.match("مين خلص التكليف يرسله لي اشوفه", options=opts).matched
        )


if __name__ == "__main__":
    unittest.main()
