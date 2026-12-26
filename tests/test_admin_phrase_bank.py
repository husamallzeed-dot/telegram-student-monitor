"""بنك جمل كبير للمالك/النائب: عدد، سلامة، مطابقة سريعة، وعدم تجاوز الحظر."""
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import ui_format

ROOT = Path(__file__).resolve().parents[1]


def load_bank():
    lines = (ROOT / "docs" / "ADMIN_PHRASE_BANK.txt").read_text(encoding="utf-8").splitlines()
    return [re.sub(r"^\d+\.\s*", "", x).strip() for x in lines if re.match(r"^\d+\.", x)]


class AdminPhraseBankTests(unittest.TestCase):
    def test_bank_size_dedup_and_no_ads(self):
        bank = load_bank()
        self.assertGreaterEqual(len(bank), 500)
        self.assertEqual(len(bank), len({main.normalize(x) for x in bank}))
        for phrase in bank:
            self.assertNotEqual(main.classify_message(phrase)["label"], "ad", phrase)
            self.assertFalse(main._OFFICIAL_RE.search(main.normalize(phrase)), phrase)

    def test_blocked_stays_review_and_legit_matches(self):
        bank = load_bank()
        for text in ["يا بنات ابي وحده تسجل حضوري اليوم",
                     "ابي احد يمسك ماده وحده هالترم",
                     "ابي احد يحل واجبات المنصه",
                     "تكفون مين يحل منتديات المنصه"]:
            self.assertEqual(main.classify_message(text)["label"], "review", text)
        self.assertTrue(main.phrase_match("تكفون ابي احد يدقق بحثي لغويا ضروري", bank))
        self.assertFalse(main.phrase_match("سلام عليكم كيف الحال اليوم يا شباب", bank))
        self.assertFalse(main.custom_phrase_allows(
            "تنبيه مهم من الدعم الفني ابي احد يراجع مشروعي", {"label": "irrelevant"}))
        self.assertFalse(main.custom_phrase_allows(
            "نوفر حل واجبات ومشاريع للتواصل واتساب", {"label": "irrelevant"}))

    def test_match_performance_and_pagination(self):
        bank = load_bank()
        main.phrase_match("ابي احد يدقق بحثي لغويا", bank)  # بناء الفهرس مرة
        start = time.perf_counter()
        for _ in range(1000):
            main.phrase_match("سلام عليكم كيف الحال اليوم يا شباب", bank)
        avg_ms = (time.perf_counter() - start) * 1000 / 1000
        self.assertLess(avg_ms, 0.2, avg_ms)
        markup = ui_format.phrases_markup(2, 18)
        datas = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("myphrases:1", datas)
        self.assertIn("myphrases:3", datas)


if __name__ == "__main__":
    unittest.main()
