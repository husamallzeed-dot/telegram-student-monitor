from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from main import ManagedAccount, StudentMonitorApp


class FakeClient:
    def __init__(self, connected=True):
        self.connected = connected

    def is_connected(self):
        return self.connected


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
        self.online = True

    async def send(self, text, **kwargs):
        if not self.online:
            return None
        self.sent.append(text)
        return {"ok": True}


class FakeNotifier:
    async def send_alert(self, text, fallback_client=None):
        raise ConnectionError("offline")


def bare_app():
    app = StudentMonitorApp.__new__(StudentMonitorApp)
    app.storage = FakeStorage()
    app.accounts = {
        "primary": ManagedAccount(
            key="primary", label="الحساب الأساسي",
            client=FakeClient(True), is_primary=True,
        )
    }
    app.bot_controller = FakeBot()
    app.notifier = FakeNotifier()
    app._connection_state = {}
    app._connection_pending = []
    app._last_disconnect_at = ""
    app._last_reconnect_at = ""
    app._connection_monitor_ready = False
    return app


class TestConnectionMonitor(unittest.TestCase):
    def test_disconnect_and_reconnect_notify_once(self):
        app = bare_app()
        t0 = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)
        asyncio.run(app.check_connection_changes(t0))
        self.assertEqual(app.bot_controller.sent, [])
        app.accounts["primary"].client.connected = False
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=1)))
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=2)))
        self.assertEqual(app.bot_controller.sent, [])  # short drop: silent
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=5)))
        self.assertEqual(len(app.bot_controller.sent), 1)
        self.assertIn("انفصل", app.bot_controller.sent[0])
        app.accounts["primary"].client.connected = True
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=6)))
        self.assertEqual(len(app.bot_controller.sent), 2)
        self.assertIn("رجع الاتصال", app.bot_controller.sent[1])
        self.assertIn("الحسابات المتصلة: 1/1", app.connection_status_text())
        self.assertIn("آخر انقطاع", app.connection_status_text())
        self.assertIn("آخر رجوع", app.connection_status_text())

    def test_total_outage_summary_sent_when_network_returns(self):
        app = bare_app()
        t0 = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)
        asyncio.run(app.check_connection_changes(t0))
        app.accounts["primary"].client.connected = False
        app.bot_controller.consecutive_failures = 5
        app.bot_controller.online = False
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=1)))
        self.assertEqual(app.bot_controller.sent, [])
        self.assertEqual(app._connection_pending, [])  # short drop so far: silent
        app.accounts["primary"].client.connected = True
        app.bot_controller.consecutive_failures = 0
        app.bot_controller.online = True
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=9)))
        joined = "\n".join(app.bot_controller.sent)
        self.assertIn("رجع الاتصال", joined)  # one summary, no flap spam
        self.assertEqual(app._connection_pending, [])


if __name__ == "__main__":
    unittest.main()
