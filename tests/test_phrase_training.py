from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from matcher import MatchOptions, StudentLeadMatcher


class PhraseTrainingBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmpdir.name)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def make(self, name: str = "k.json", smart: bool = True) -> StudentLeadMatcher:
        path = self.dir / name
        path.write_text(json.dumps({"categories": {}, "examples": []}), encoding="utf-8")
        return StudentLeadMatcher(path, options=MatchOptions(smart_enabled=smart, ai_enabled=smart))


class TestRequestIntentVariants(PhraseTrainingBase):
    def test_greeting_punctuation_and_extra_words(self) -> None:
        m = self.make()
        samples = [
            "السلام عليكم ابي احد يحل واجبات",
            "السلام عليكم... يا شباب، ابي احد يحل واجبات. بسرعة لو سمحتم",
            "مرحبا، احتاج احد يحل واجب قبل بكرة، الله يعطيكم العافية",
            "ابي احد يسوي واجب",
            "ابغى شخص يخلص لي التكليف",
            "واجباتي كثيرة، مين يقدر يحلها لي؟",
            "أحد هنا يسوي مشروع؟ محتاجه ضروري",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertTrue(m.match(text).matched, text)

    def test_single_word_and_info_question_rejected(self) -> None:
        m = self.make()
        for text in ["واجبات", "واجب", "متى الواجبات؟", "سلمت الواجب الحمد لله"]:
            with self.subTest(text=text):
                self.assertFalse(m.match(text).matched, text)


class TestTaughtExamples(PhraseTrainingBase):
    def test_example_generalises_without_smart(self) -> None:
        m = self.make(smart=False)
        self.assertTrue(m.add_example("ابي احد يحل واجبات"))
        for text in [
            "السلام عليكم، احتاج احد يحل واجب",
            "يا شباب... ابي احد يسوي واجب، بسرعة",
            "محتاج شخص يخلص تكليف",
        ]:
            with self.subTest(text=text):
                res = m.match(text)
                self.assertTrue(res.matched, text)
                self.assertIn("مثال مدرّب", res.reason)
        self.assertFalse(m.match("واجبات").matched)

    def test_examples_isolated_and_deletable(self) -> None:
        a = self.make("a.json", smart=False)
        b = self.make("b.json", smart=False)
        a.add_example("ابي احد يحل واجبات")
        self.assertTrue(a.match("احتاج احد يسوي واجب").matched)
        self.assertFalse(b.match("احتاج احد يسوي واجب").matched)
        self.assertEqual(a.remove_example(0), "ابي احد يحل واجبات")
        self.assertFalse(a.match("احتاج احد يسوي واجب").matched)

    def test_clear_all_removes_examples(self) -> None:
        m = self.make(smart=False)
        m.add_example("ابي احد يحل واجبات")
        m.clear_all_keywords()
        self.assertEqual(m.examples, [])


if __name__ == "__main__":
    unittest.main()
