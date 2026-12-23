import tempfile
import unittest
from pathlib import Path

from notifier import build_alert_markup
from storage import AlertStorage


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = AlertStorage(Path(self.tmp.name) / "monitor.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_negative_blocks_similar_not_different_and_isolated(self):
        self.st.add_feedback(0, 1, "negative", "السلام عليكم ابي احد يحل واجب الرياضيات اليوم")
        neg, _ = self.st.feedback_scores(0, "تكفون ابغى احد يحل لي واجب الرياضيات اليوم ضروري")
        self.assertGreaterEqual(neg, 0.74)
        neg2, _ = self.st.feedback_scores(0, "ابي احد يسوي مشروع تخرج هندسة")
        self.assertLess(neg2, 0.74)
        neg3, _ = self.st.feedback_scores(123, "ابي احد يحل واجب الرياضيات اليوم")
        self.assertEqual(neg3, 0.0)

    def test_positive_boosts_similar_and_undo(self):
        fid = self.st.add_feedback(7, 2, "positive", "يا شباب ابي عذر طبي صحتي بباركود")
        _, pos = self.st.feedback_scores(7, "تكفون ابغى عذر طبي صحتي باركود اليوم")
        self.assertGreaterEqual(pos, 0.52)
        self.assertTrue(self.st.delete_feedback(7, fid))
        self.assertEqual(self.st.feedback_scores(7, "ابي عذر طبي صحتي بباركود"), (0.0, 0.0))

    def test_alert_buttons(self):
        markup = build_alert_markup(alert_id=5, chat_id=-100, message_link=None, sender_username=None)
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("مناسبة", labels)
        self.assertIn("استبعاد نهائي", labels)
        neg = build_alert_markup(alert_id=5, chat_id=-100, message_link=None, sender_username=None, feedback="negative")
        labels = [b["text"] for row in neg["inline_keyboard"] for b in row]
        self.assertIn("تراجع", labels)


if __name__ == "__main__":
    unittest.main()
