"""محاكاة توقف وعودة: لا نسيان مهما طال التوقف، ترتيب زمني، لا تكرار."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import catchup as cu


class TestCatchupBatch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "catchup_state.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_outage_return_no_forgetting_no_duplicates(self):
        cp = cu.Checkpoints(self.path)
        # قبل التوقف: عولجت حتى الرسالة 10 في المجموعة أ و5 في ب
        cp.advance("owner", -1001, 10)
        cp.advance("owner", -1002, 5)
        cp.save(force=True)
        # توقف طويل (>ساعة): وصلت طلبات كثيرة، ومجموعة جديدة فيها غير مقروء
        dialogs = [
            {"chat_id": -1001, "eligible": True, "top_id": 14, "unread": 4},
            {"chat_id": -1002, "eligible": True, "top_id": 5, "unread": 0},
            {"chat_id": -1003, "eligible": True, "top_id": 99, "unread": 3},
            {"chat_id": -1004, "eligible": True, "top_id": 7, "unread": 0},
            {"chat_id": 555, "eligible": False, "top_id": 9, "unread": 9},
        ]
        # إعادة تشغيل العملية: النقاط تُقرأ من القرص
        cp2 = cu.Checkpoints(self.path)
        to_fetch, baseline = cu.scan_plan(dialogs, cp2, "owner")
        fetch = {i["chat_id"]: i for i in to_fetch}
        self.assertEqual(fetch[-1001]["min_id"], 10)   # كل ما بعد آخر معالجة
        self.assertEqual(fetch[-1003]["limit"], 3)     # غير مقروء المجموعة الجديدة
        self.assertNotIn(-1002, fetch)                 # لا جديد
        self.assertEqual(baseline, {-1004: 7})         # جديدة بلا غير مقروء: بداية فقط
        self.assertNotIn(555, fetch)                   # غير مؤهلة

        # رسائل فائتة من حسابين لنفس المجموعة المشتركة + قديمة جدًا
        now = time.time()
        items = [
            {"chat_id": -1001, "msg_id": 12, "ts": now - 5 * 3600},
            {"chat_id": -1001, "msg_id": 11, "ts": now - 6 * 3600},
            {"chat_id": -1001, "msg_id": 12, "ts": now - 5 * 3600},  # حساب ثانٍ
            {"chat_id": -1003, "msg_id": 98, "ts": now - 5.5 * 3600},
            {"chat_id": -1001, "msg_id": 14, "ts": now - 60},
        ]
        batch = cu.order_candidates(items)
        self.assertEqual([(b["chat_id"], b["msg_id"]) for b in batch],
                         [(-1001, 11), (-1003, 98), (-1001, 12), (-1001, 14)])
        # علامة الفائتة بوقتها الأصلي حتى بعد 6 ساعات
        banner = cu.missed_banner(now - 6 * 3600)
        self.assertIn("فائتة أثناء التوقف", banner)
        self.assertIn(time.strftime("%Y-%m-%d %H:%M",
                                    time.localtime(now - 6 * 3600)), banner)
        # بعد معالجة الدفعة لا يُعاد مسحها
        for b in batch:
            cp2.advance("owner", b["chat_id"], b["msg_id"])
        cp2.save(force=True)
        to_fetch2, _ = cu.scan_plan(dialogs, cu.Checkpoints(self.path), "owner")
        self.assertEqual([i["chat_id"] for i in to_fetch2], [-1003])

    def test_checkpoint_never_goes_back(self):
        cp = cu.Checkpoints(self.path)
        self.assertTrue(cp.advance("u", -1, 50))
        self.assertFalse(cp.advance("u", -1, 49))
        self.assertEqual(cp.get("u", -1), 50)

    def test_floodwait_and_outbox(self):
        self.assertEqual(cu.retry_after_seconds(
            429, {"parameters": {"retry_after": 17}}), 17)
        self.assertEqual(cu.retry_after_seconds(200, {}), 0)
        items = [{"ts": i} for i in range(cu.OUTBOX_CAP + 5)]
        kept = cu.outbox_trim(items)
        self.assertEqual(len(kept), cu.OUTBOX_CAP)
        self.assertEqual(kept[0]["ts"], 5)  # لا حذف زمني، سقف أمان فقط


if __name__ == "__main__":
    unittest.main()
