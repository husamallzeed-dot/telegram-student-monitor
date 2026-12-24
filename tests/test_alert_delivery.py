from __future__ import annotations

import asyncio
import unittest
from pathlib import Path

from config import Settings
from notifier import AlertNotifier

ROOT = Path(__file__).resolve().parent.parent


class FakeClient:
    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.sent: list[tuple[object, str]] = []

    def is_connected(self) -> bool:
        return self.connected

    async def send_message(self, target, text, **kwargs):
        self.sent.append((target, text))
        return object()


def make_notifier(**kw):
    settings = Settings(api_id=1, api_hash="test-only", **kw)
    primary, source = FakeClient(), FakeClient()
    return AlertNotifier(primary, settings), primary, source  # type: ignore[arg-type]


class TestAlertDelivery(unittest.TestCase):
    def test_bot_failure_never_goes_to_saved_messages(self) -> None:
        notifier, primary, source = make_notifier(
            alert_bot_token="test-token", alert_bot_chat_id="999"
        )
        calls = []

        async def fail_bot(text, reply_markup=None, chat_id=None):
            calls.append(chat_id)
            return False

        notifier._send_via_bot = fail_bot  # type: ignore[method-assign]
        ok = asyncio.run(notifier.send_alert("تنبيه", fallback_client=source))  # type: ignore[arg-type]
        self.assertFalse(ok)
        self.assertEqual(len(calls), 2)  # quick retries; durable outbox takes over
        self.assertEqual(primary.sent, [])
        self.assertEqual(source.sent, [])  # nothing in Saved Messages

    def test_owner_alert_goes_to_owner_chat_via_bot(self) -> None:
        notifier, primary, source = make_notifier(
            alert_bot_token="test-token", alert_bot_chat_id="stale-env-id"
        )
        notifier.set_alert_bot_chat_id("4242")  # primary account id wins
        seen = {}

        async def ok_bot(text, reply_markup=None, chat_id=None):
            seen["chat_id"] = chat_id or notifier.alert_bot_chat_id
            return True

        notifier._send_via_bot = ok_bot  # type: ignore[method-assign]
        ok = asyncio.run(notifier.send_alert("تنبيه", fallback_client=source))  # type: ignore[arg-type]
        self.assertTrue(ok)
        self.assertEqual(seen["chat_id"], "4242")
        self.assertEqual(primary.sent + source.sent, [])

    def test_no_bot_configured_means_no_saved_messages(self) -> None:
        notifier, primary, source = make_notifier()
        ok = asyncio.run(notifier.send_alert("تنبيه", fallback_client=source))  # type: ignore[arg-type]
        self.assertFalse(ok)
        self.assertEqual(primary.sent + source.sent, [])

    def test_client_alert_only_to_client(self) -> None:
        notifier, primary, source = make_notifier(
            alert_bot_token="test-token", alert_bot_chat_id="4242"
        )
        seen = {}

        async def ok_bot(text, reply_markup=None, chat_id=None):
            seen["chat_id"] = chat_id
            return True

        notifier._send_via_bot = ok_bot  # type: ignore[method-assign]
        ok = asyncio.run(notifier.send_alert_to_client(777, "تنبيه عميل"))
        self.assertTrue(ok)
        self.assertEqual(seen["chat_id"], "777")
        self.assertEqual(primary.sent + source.sent, [])

    def test_no_code_sends_alerts_to_me(self) -> None:
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn('send_message(\n                        "me"', main)
        self.assertIn("set_alert_bot_chat_id(str(me.id))", main)
        bot = (ROOT / "bot_control.py").read_text(encoding="utf-8")
        self.assertIn("لا في الرسائل المحفوظة", bot)


if __name__ == "__main__":
    unittest.main()
