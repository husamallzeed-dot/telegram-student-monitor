from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from config import Settings
from main import ManagedAccount, StudentMonitorApp
from notifier import AlertNotifier
from storage import AlertStorage


class TestPendingAlertOutbox(unittest.TestCase):
    def test_queue_persists_in_time_order_and_dedupes(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.db"
            st = AlertStorage(path)
            t0 = datetime(2026, 12, 24, tzinfo=timezone.utc)
            self.assertTrue(st.enqueue_pending_alert(
                dedupe_key="alert:1", target_chat_id="9", html_text="old",
                created_at=t0))
            self.assertTrue(st.enqueue_pending_alert(
                dedupe_key="alert:2", target_chat_id="9", html_text="new",
                reply_markup={"inline_keyboard": []},
                created_at=t0 + timedelta(minutes=1)))
            self.assertFalse(st.enqueue_pending_alert(
                dedupe_key="alert:2", target_chat_id="9", html_text="dup",
                created_at=t0 + timedelta(minutes=2)))
            st.close()
            st2 = AlertStorage(path)  # survives restart
            due = st2.due_pending_alerts(now=t0 + timedelta(minutes=3))
            self.assertEqual([x["html_text"] for x in due], ["old", "new"])
            self.assertEqual(st2.pending_alert_count(), 2)
            st2.defer_pending_alert(due[0]["id"], 60, "network")
            due2 = st2.due_pending_alerts(now=t0 + timedelta(minutes=3))
            self.assertEqual([x["html_text"] for x in due2], ["new"])
            st2.close()

    def test_flush_sends_oldest_first_and_stops_on_network_failure(self):
        with tempfile.TemporaryDirectory() as d:
            app = StudentMonitorApp.__new__(StudentMonitorApp)
            app.storage = AlertStorage(Path(d) / "t.db")
            app._flushing_pending_alerts = False
            t0 = datetime.now(timezone.utc) - timedelta(minutes=5)
            app.storage.enqueue_pending_alert(
                dedupe_key="a1", target_chat_id="9", html_text="old", created_at=t0)
            app.storage.enqueue_pending_alert(
                dedupe_key="a2", target_chat_id="9", html_text="new",
                created_at=t0 + timedelta(seconds=1))
            sent = []

            class FlakyNotifier:
                last_error_kind = "network"
                async def send_bot_message(self, text, reply_markup=None, chat_id=None):
                    sent.append(text)
                    return text == "old"  # oldest goes, then net drops

            app.notifier = FlakyNotifier()
            self.assertEqual(asyncio.run(app.flush_pending_alerts()), 1)
            self.assertEqual(sent, ["old", "new"])  # stopped after failure
            self.assertEqual(app.storage.pending_alert_count(), 1)
            # Deferred: immediate retry does not hammer the weak network.
            self.assertEqual(asyncio.run(app.flush_pending_alerts()), 0)
            app.storage.close()


    def test_force_due_and_permanent_drop_allows_rescan(self):
        with tempfile.TemporaryDirectory() as d:
            app = StudentMonitorApp.__new__(StudentMonitorApp)
            app.storage = AlertStorage(Path(d) / "t.db")
            app._flushing_pending_alerts = False
            alert_id = app.storage.record_alert(
                chat_id=-1001, chat_title="g", sender_id=1, sender_name="x",
                sender_username=None, message_id=7, message_link=None,
                categories=[], keywords=[], confidence="عالية",
                message_text="احد يسوي مشاريع")
            app.storage.enqueue_pending_alert(
                dedupe_key=f"alert:{alert_id}", target_chat_id="9",
                html_text="missed", created_at=datetime.now(timezone.utc))
            item = app.storage.due_pending_alerts()[0]
            app.storage.defer_pending_alert(item["id"], 3600, "network")
            # Deferred queue is not due until reconnect forces it.
            self.assertEqual(app.storage.due_pending_alerts(), [])

            class PermanentNotifier:
                last_error_kind = "permanent"
                async def send_bot_message(self, text, reply_markup=None, chat_id=None):
                    return False

            app.notifier = PermanentNotifier()
            asyncio.run(app.flush_pending_alerts(force_due=True))
            self.assertEqual(app.storage.pending_alert_count(), 0)
            # Alert record dropped too: next catch-up can retry the message.
            self.assertFalse(app.storage.has_alert_for_message(-1001, 7, 0))
            app.storage.close()

class FakeClient:
    def __init__(self, alive=True):
        self.connected = True
        self.alive = alive
    def is_connected(self):
        return self.connected
    async def get_me(self):
        if not self.alive:
            raise ConnectionError("slow network")
        return SimpleNamespace(id=1)
    async def disconnect(self):
        self.connected = False


class TestProbeTolerance(unittest.TestCase):
    def _app(self, client):
        app = StudentMonitorApp.__new__(StudentMonitorApp)
        acc = ManagedAccount(key="primary", label="x", client=client, is_primary=True)
        app.accounts = {"primary": acc}
        return app, acc

    def test_slow_probes_do_not_flap_account(self):
        client = FakeClient(alive=False)
        app, acc = self._app(client)
        for i in (1, 2):
            acc.last_probe_monotonic = 0
            self.assertTrue(asyncio.run(app._probe_account(acc)))
            self.assertTrue(client.connected)
            self.assertEqual(acc.probe_failures, i)
        acc.last_probe_monotonic = 0
        self.assertFalse(asyncio.run(app._probe_account(acc)))
        self.assertFalse(client.connected)

    def test_recent_messages_skip_probe(self):
        import time as _t
        client = FakeClient(alive=False)
        app, acc = self._app(client)
        acc.last_message_monotonic = _t.monotonic()
        self.assertTrue(asyncio.run(app._probe_account(acc)))
        self.assertTrue(client.connected)


class TestNotifierAdaptive(unittest.TestCase):
    def test_timeout_grows_with_failures(self):
        n = AlertNotifier(FakeClient(), Settings(api_id=1, api_hash="x"))  # type: ignore[arg-type]
        base = n._timeout().read
        n.consecutive_failures = 3
        self.assertGreater(n._timeout().read, base)
        self.assertLessEqual(n._timeout().read, 30.0)


if __name__ == "__main__":
    unittest.main()
