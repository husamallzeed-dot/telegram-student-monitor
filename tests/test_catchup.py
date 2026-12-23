from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from main import ManagedAccount, StudentMonitorApp
from storage import AlertStorage


class FakeMsg:
    def __init__(self, mid, text, date):
        self.id = mid
        self.message = text
        self.date = date
        self.chat_id = -1001
        self.sender_id = 42
        self.sender = None


class FakeClient:
    def __init__(self, messages):
        self.connected = True
        self.messages = messages

    def is_connected(self):
        return self.connected

    async def iter_dialogs(self):
        yield SimpleNamespace(
            id=-1001, is_group=True, is_channel=False,
            entity=SimpleNamespace(title="مجموعة", username=None),
        )

    async def iter_messages(self, entity, limit=100):
        for m in self.messages:
            yield m


class FakeStorage:
    def __init__(self):
        self.state = {}

    def get_state(self, key, default=""):
        return self.state.get(key, default)

    def set_state(self, key, value):
        self.state[key] = value

    def list_all_accounts(self):
        return []

    def is_subscription_active(self, owner=0):
        return True


class FakeBot:
    def __init__(self):
        self.consecutive_failures = 0
        self.last_success_monotonic = 0
        self.sent = []

    async def send(self, text, **kwargs):
        self.sent.append(text)
        return {"ok": True}


def bare_app(messages):
    app = StudentMonitorApp.__new__(StudentMonitorApp)
    app.storage = FakeStorage()
    app.accounts = {
        "primary": ManagedAccount(
            key="primary", label="الحساب الأساسي",
            client=FakeClient(messages), is_primary=True,
        )
    }
    app.bot_controller = FakeBot()
    app.notifier = SimpleNamespace()
    app._connection_state = {}
    app._connection_pending = []
    app._catchup_pending = {}
    app._catchup_running = set()
    app._last_missed_count = None
    app._last_disconnect_at = ""
    app._last_reconnect_at = ""
    app._connection_monitor_ready = False
    app.monitoring_allowed = lambda acc: True
    app._should_monitor_chat = lambda *a, **k: True
    seen = set()
    processed = []

    async def fake_process(acc, event, missed=False):
        processed.append((event.id, missed, event.raw_text))
        if event.id in seen or "يسوي مشاريع" not in event.raw_text:
            return False
        seen.add(event.id)
        return True

    app._process_incoming = fake_process
    app.processed = processed
    return app


class TestCatchup(unittest.TestCase):
    def test_outage_then_reconnect_scans_missed_once(self):
        t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        msgs = [  # newest first, like Telethon
            FakeMsg(3, "احد يسوي مشاريع", t0 + timedelta(minutes=4)),
            FakeMsg(2, "كلام عادي", t0 + timedelta(minutes=3)),
            FakeMsg(1, "احد يسوي مشاريع", t0 - timedelta(minutes=5)),  # before outage
        ]
        app = bare_app(msgs)
        asyncio.run(app.check_connection_changes(t0))
        app.accounts["primary"].client.connected = False
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=1)))
        self.assertIn("primary", app._catchup_pending)
        app.accounts["primary"].client.connected = True
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=5)))
        joined = "\n".join(app.bot_controller.sent)
        self.assertIn("رجع الاتصال", joined)
        self.assertIn("طلبات فائتة أثناء الانقطاع", joined)
        self.assertIn(": 1", joined)
        self.assertEqual(app._catchup_pending, {})
        self.assertEqual(app._last_missed_count, 1)
        # Only messages from the outage window were scanned, flagged missed.
        self.assertEqual([p[0] for p in app.processed], [3, 2])
        self.assertTrue(all(p[1] for p in app.processed))
        # A second scan sends nothing twice.
        sent, done = asyncio.run(
            app.catch_up_account(app.accounts["primary"], t0 + timedelta(minutes=1))
        )
        self.assertTrue(done)
        self.assertEqual(sent, 0)

    def test_storage_exact_message_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            st = AlertStorage(Path(d) / "t.db")
            self.assertFalse(st.has_alert_for_message(-1001, 7, 0))
            st.record_alert(
                chat_id=-1001, chat_title="g", sender_id=1, sender_name="x",
                sender_username=None, message_id=7, message_link=None,
                categories=[], keywords=[], confidence="عالية",
                message_text="احد يسوي مشاريع",
            )
            self.assertTrue(st.has_alert_for_message(-1001, 7, 0))
            self.assertFalse(st.has_alert_for_message(-1001, 8, 0))
            self.assertFalse(st.has_alert_for_message(-1001, 7, 99))


if __name__ == "__main__":
    unittest.main()
