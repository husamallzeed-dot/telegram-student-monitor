from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from main import ManagedAccount, StudentMonitorApp
from storage import AlertStorage
from tests.test_catchup import FakeClient, FakeMsg, FakeStorage, SlowChatClient


def bare(messages):
    app = StudentMonitorApp.__new__(StudentMonitorApp)
    app.storage = FakeStorage()
    app.accounts = {"primary": ManagedAccount(
        key="primary", label="x", client=FakeClient(messages), is_primary=True)}
    app._catchup_running = set()
    app._live_inflight = 0
    app._live_tasks = set()
    app._message_claims = set()
    app.monitoring_allowed = lambda acc: True
    app._should_monitor_chat = lambda *a, **k: True
    return app


class TestLivePriority(unittest.TestCase):
    def test_live_sent_immediately_during_long_catchup(self):
        now = datetime.now(timezone.utc)
        slow = [FakeMsg(1, "احد يسوي مشاريع", now - timedelta(hours=6))]
        app = bare([])
        app.accounts["primary"].client = SlowChatClient(slow, [], delay=1.0)
        order = []

        async def fake_process(acc, event, missed=False):
            order.append(("missed" if missed else "live", event.id))
            return True

        app._process_incoming = fake_process

        async def run():
            catchup = asyncio.create_task(
                app.catch_up_account(app.accounts["primary"], now - timedelta(days=1)))
            await asyncio.sleep(0.1)  # scan still running
            live = SimpleNamespace(id=99, raw_text="احد يسوي مشاريع", chat_id=-1001)
            await app._process_live(app.accounts["primary"], live)
            self.assertFalse(catchup.done())  # live did not wait for scan
            self.assertEqual(order, [("live", 99)])
            sent, done = await catchup
            self.assertTrue(done)
            self.assertEqual(sent, 1)
            self.assertEqual(order, [("live", 99), ("missed", 1)])

        asyncio.run(run())

    def test_missed_waits_for_live_inflight(self):
        now = datetime.now(timezone.utc)
        msgs = [FakeMsg(1, "احد يسوي مشاريع", now - timedelta(hours=1))]
        app = bare(msgs)
        order = []

        async def fake_process(acc, event, missed=False):
            if not missed:
                await asyncio.sleep(0.3)
            order.append("missed" if missed else "live")
            return True

        app._process_incoming = fake_process

        async def run():
            live = asyncio.create_task(app._process_live(
                app.accounts["primary"],
                SimpleNamespace(id=99, raw_text="x", chat_id=-1001)))
            await asyncio.sleep(0.05)
            catchup = asyncio.create_task(
                app.catch_up_account(app.accounts["primary"], now - timedelta(days=1)))
            await asyncio.gather(live, catchup)
            self.assertEqual(order, ["live", "missed"])

        asyncio.run(run())

    def test_live_same_text_other_student_not_suppressed(self):
        with tempfile.TemporaryDirectory() as d:
            st = AlertStorage(Path(d) / "t.db")
            st.record_alert(chat_id=-1001, chat_title="g", sender_id=42,
                            sender_name="x", sender_username=None, message_id=1,
                            message_link=None, categories=[], keywords=[],
                            confidence="عالية", message_text="احد يسوي مشاريع")
            # Same person repeating in same chat: duplicate.
            self.assertTrue(st.is_duplicate("احد يسوي مشاريع", 48, 0,
                                            sender_id=42, chat_id=-1001))
            # Another student, same words: a new current client.
            self.assertFalse(st.is_duplicate("احد يسوي مشاريع", 48, 0,
                                             sender_id=77, chat_id=-1001))
            st.close()

    def test_pending_live_before_missed(self):
        with tempfile.TemporaryDirectory() as d:
            st = AlertStorage(Path(d) / "t.db")
            old = datetime.now(timezone.utc) - timedelta(hours=5)
            st.enqueue_pending_alert(dedupe_key="alert:1", target_chat_id="9",
                                     html_text="missed", created_at=old, priority=1)
            st.enqueue_pending_alert(dedupe_key="alert:2", target_chat_id="9",
                                     html_text="live", priority=0)
            due = st.due_pending_alerts()
            self.assertEqual([x["html_text"] for x in due], ["live", "missed"])
            st.close()


if __name__ == "__main__":
    unittest.main()
