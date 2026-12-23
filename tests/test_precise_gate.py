from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from matcher import MatchOptions, StudentLeadMatcher


class TestPreciseGate(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.kw = Path(self.tmp.name) / "keywords.json"
        self.kw.write_text(json.dumps({"categories": {}, "examples": []}), encoding="utf-8")
        self.matcher = StudentLeadMatcher(self.kw)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_screenshot_negatives_rejected(self) -> None:
        for text in [
            "ابي انزل مادة بس يرفض يقول قيد على مجال الدراسه؟",
            "https://t.me/+9MW9dltiKdkMGIO اللي تبي نقل للجامعه من غرب الرياض",
            "ابي جدول اختبارات كلية الرس للبنات وين القاه؟",
            "ابغى اعرف موعد القبول والتسجيل",
            "chat.whatsapp.com/AbCdEfGh1234",
            "t.me/+AbCdEfGh1234",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.matcher.match(text).matched)

    def test_clear_requests_accepted(self) -> None:
        for text in [
            "ابغى احد يحل واجبات",
            "ابغى احد يسوي مشاريع",
            "مين يسوي تكاليف؟",
            "ابي عذر طبي صحتي",
            "ابي عذر مرافق مريض",
            "ابي احد يكتب رسالة ماجستير",
        ]:
            with self.subTest(text=text):
                self.assertTrue(self.matcher.match(text).matched)

    def test_link_only_rejected_even_when_enabled(self) -> None:
        matcher = StudentLeadMatcher(
            self.kw,
            options=MatchOptions(telegram_invite_links=True, whatsapp_links=True),
        )
        self.assertFalse(matcher.match("t.me/+AbCdEfGh1234").matched)
        self.assertFalse(matcher.match("https://wa.me/966500000000").matched)

    def test_user_reported_negatives_rejected(self) -> None:
        for text in [
            "و اذكر اول موضوع كانو طالبين تسوي بوستر بعد و نص الشباب هجت معهم",
            "اشتراك IPTV قنوات رياضية wa.me/966500000000",
            "تنصحوني انزل المواد الي تصير ذاتيه مثل الذكاء الاصطناعي و السيرة النبويه ولا لا لأني اول سنه و المعدل مهم بس مين يكتب اسئلة الفاينل",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.matcher.match(text).matched)

    def test_channel_and_description_rejected_but_summary_service_accepted(self) -> None:
        for text in [
            "ابغى قناة ملخصات قون",
            "مهارات لغوية فيه قناه تشرح الدروس وفيها بعض الملخصات والاختبارات",
            "ابي قناة فيها ملخصات واختبارات",
            "المادة فيها ملخصات واختبارات كثيرة",
        ]:
            with self.subTest(text=text):
                self.assertFalse(self.matcher.match(text).matched)
        for text in [
            "ابي احد يلخص لي المنهج",
            "تكفون مين يسوي ملخصات؟",
            "مين يلخص لي المنهج قبل الاختبار؟",
            "ابغى ملخص جاهز قبل الاختبار مين يسويه؟",
        ]:
            with self.subTest(text=text):
                self.assertTrue(self.matcher.match(text).matched)

    def test_user_test_sentence_accepted(self) -> None:
        self.assertTrue(self.matcher.match("احتاج احد يسوي مشاريع").matched)
        self.assertTrue(
            self.matcher.match("احد يسوي مشاريع", min_length=30).matched
        )


if __name__ == "__main__":
    unittest.main()
