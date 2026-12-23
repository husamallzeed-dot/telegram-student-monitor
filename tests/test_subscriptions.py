from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from bot_control import AlertBotController, PendingFlow
from config import Settings
from main import ManagedAccount, StudentMonitorApp
from notifier import AlertNotifier
from storage import AlertStorage


class FakeClient:
    def __init__(self, connected=True):
        self.connected = connected

    def is_connected(self):
        return self.connected

    async def disconnect(self):
        self.connected = False


def make_app(tmp: str) -> StudentMonitorApp:
    settings = Settings(
        api_id=1,
        api_hash="test-only",
        alert_bot_token="test-token",
        alert_bot_chat_id="999",
        db_path=Path(tmp) / "monitor.db",
        keywords_file=Path(__file__).resolve().parent.parent / "keywords.json",
    )
    return StudentMonitorApp(settings)


class TestSubscriptions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = AlertStorage(Path(self.tmp.name) / "db.sqlite")

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_activation_expiry_stop_and_renewal_extends(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.storage.ensure_client(111, "client", "عميل")
        self.assertFalse(self.storage.is_subscription_active(111, now))
        expires = self.storage.activate_client(111, 30, now=now)
        self.assertEqual(expires, now + timedelta(days=30))
        self.assertTrue(self.storage.is_subscription_active(111, now + timedelta(days=29)))
        self.assertFalse(self.storage.is_subscription_active(111, now + timedelta(days=31)))
        # Renewal while active extends from current expiry, not from now.
        expires2 = self.storage.activate_client(111, 30, now=now + timedelta(days=10))
        self.assertEqual(expires2, now + timedelta(days=60))
        self.storage.stop_client(111)
        self.assertFalse(self.storage.is_subscription_active(111, now + timedelta(days=11)))
        # Reactivation after stop starts from now.
        expires3 = self.storage.activate_client(111, 7, now=now + timedelta(days=20))
        self.assertEqual(expires3, now + timedelta(days=27))

    def test_alert_dedup_stats_and_excluded_are_isolated_per_client(self):
        for owner in (0, 111, 222):
            self.assertFalse(self.storage.is_duplicate("احتاج مشروع برمجة", 24, owner))
            self.storage.record_alert(
                chat_id=-1001, chat_title="مجموعة", sender_id=5, sender_name="طالب",
                sender_username=None, message_id=1, message_link=None,
                categories=["برمجة"], keywords=["مشروع"], confidence="عالية",
                message_text="احتاج مشروع برمجة", owner_telegram_id=owner,
            )
            self.assertTrue(self.storage.is_duplicate("احتاج مشروع برمجة", 24, owner))
            self.assertEqual(self.storage.get_stats(owner)["total"], 1)
        self.storage.add_excluded_chat(-1001, "مجموعة", owner_telegram_id=111)
        self.assertIn(-1001, self.storage.get_excluded_chat_ids(111))
        self.assertNotIn(-1001, self.storage.get_excluded_chat_ids(222))
        self.assertNotIn(-1001, self.storage.get_excluded_chat_ids(0))
        alert = self.storage.get_recent_alerts(owner_telegram_id=111)[0]
        self.assertFalse(self.storage.mark_alert_handled(alert["id"], True, 222))
        self.assertTrue(self.storage.mark_alert_handled(alert["id"], True, 111))

    def test_accounts_are_scoped_to_client(self):
        self.storage.add_account(label="مالك", phone="+1", session_path="a1", user_id=1,
                                 username="", display_name="مالك", owner_telegram_id=0)
        self.storage.add_account(label="عميل", phone="+2", session_path="a2", user_id=2,
                                 username="", display_name="عميل", owner_telegram_id=111)
        self.assertEqual([r["label"] for r in self.storage.list_accounts_for_owner(0)], ["مالك"])
        self.assertEqual([r["label"] for r in self.storage.list_accounts_for_owner(111)], ["عميل"])
        self.assertEqual(self.storage.list_accounts_for_owner(222), [])

    def test_monitoring_allowed_requires_active_subscription(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            try:
                acc = ManagedAccount(key="sec_1", label="عميل", client=FakeClient(),  # type: ignore[arg-type]
                                     is_primary=False, owner_telegram_id=111)
                self.assertFalse(app.monitoring_allowed(acc))
                app.storage.activate_client(111, 30)
                self.assertTrue(app.monitoring_allowed(acc))
                app.set_paused_for(111, True)
                self.assertFalse(app.monitoring_allowed(acc))
                owner_acc = ManagedAccount(key="primary", label="أساسي", client=FakeClient(),  # type: ignore[arg-type]
                                           is_primary=True, owner_telegram_id=0)
                self.assertTrue(app.monitoring_allowed(owner_acc))
            finally:
                app.storage.close()

    def test_client_matcher_keywords_do_not_affect_owner_or_other_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            try:
                # Point client keyword files into tmp by monkeypatching ROOT usage:
                # get_matcher copies base keywords; adding a word must stay local.
                m1 = app.get_matcher(111)
                self.assertTrue(m1.add_keyword("كلمةعميلخاصة", category="مخصصة"))
                self.assertNotIn("كلمةعميلخاصة", str(app.matcher.categories))
                m2 = app.get_matcher(222)
                self.assertNotIn("كلمةعميلخاصة", str(m2.categories))
            finally:
                app.storage.close()
                # Clean generated client keyword files from repo accounts dir
                root = Path(__file__).resolve().parent.parent / "accounts"
                for cid in (111, 222):
                    f = root / f"client_{cid}_keywords.json"
                    if f.exists():
                        f.unlink()

    def test_pending_flows_are_separate_per_chat(self):
        app = SimpleNamespace(settings=SimpleNamespace(alert_bot_token="t", alert_bot_chat_id="999"))
        ctl = AlertBotController(app)  # type: ignore[arg-type]
        ctl._set_pending("111", PendingFlow(step="acc_phone"))
        ctl._set_pending("222", PendingFlow(step="c_add_kw"))
        ctl._pending = PendingFlow(step="add_kw")
        self.assertEqual(ctl._get_pending("111").step, "acc_phone")
        self.assertEqual(ctl._get_pending("222").step, "c_add_kw")
        self.assertEqual(ctl._pending.step, "add_kw")
        asyncio.run(ctl._clear_pending("111"))
        self.assertIsNone(ctl._get_pending("111"))
        self.assertIsNotNone(ctl._get_pending("222"))

    def test_client_cannot_use_owner_callbacks_or_other_client_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            try:
                ctl = AlertBotController(app)
                ctl.set_owner_chat_id("999")
                sent = []

                async def fake_send(text, *, reply_markup=None, chat_id=None):
                    sent.append((str(chat_id), text))
                    return {"ok": True}

                async def fake_answer(cb_id, text="", show_alert=False):
                    sent.append(("cb", text))

                ctl.send = fake_send  # type: ignore[method-assign]
                ctl.answer_cb = fake_answer  # type: ignore[method-assign]
                # Owner-only callback from a client is rejected.
                asyncio.run(ctl._handle_callback({
                    "id": "1", "data": "clients",
                    "from": {"id": 111, "first_name": "عميل"},
                    "message": {"message_id": 1, "chat": {"id": 111}},
                }))
                self.assertTrue(any("غير متاح" in t for _, t in sent))
                # Other client's alert button is rejected.
                alert_id = app.storage.record_alert(
                    chat_id=-1, chat_title="g", sender_id=1, sender_name="s",
                    sender_username=None, message_id=1, message_link=None,
                    categories=[], keywords=[], confidence="", message_text="x",
                    owner_telegram_id=222,
                )
                asyncio.run(ctl._handle_callback({
                    "id": "2", "data": f"done:{alert_id}:-1",
                    "from": {"id": 111, "first_name": "عميل"},
                    "message": {"message_id": 2, "chat": {"id": 111}},
                }))
                self.assertFalse(app.storage.get_alert(alert_id)["handled"])
            finally:
                app.storage.close()

    def test_non_owner_start_variants_show_client_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            try:
                ctl = AlertBotController(app)
                ctl.set_owner_chat_id("999")
                sent = []

                async def fake_send(text, *, reply_markup=None, chat_id=None):
                    sent.append((str(chat_id), text, reply_markup))
                    return {"ok": True}

                ctl.send = fake_send  # type: ignore[method-assign]
                for text in ("/start", "/start@student_monitor_bot", "./start"):
                    asyncio.run(ctl._handle_message({
                        "message_id": 1,
                        "text": text,
                        "chat": {"id": 111, "type": "private"},
                        "from": {"id": 111, "first_name": "عميل"},
                    }))
                self.assertEqual([c for c, _, _ in sent], ["111", "111", "111"])
                self.assertTrue(all("حسابك" in t for _, t, _ in sent))
                self.assertTrue(all(m and m.get("inline_keyboard") for _, _, m in sent))
                self.assertIsNotNone(app.storage.get_client(111))
            finally:
                app.storage.close()

    def test_client_alert_goes_only_to_client_chat(self):
        settings = Settings(api_id=1, api_hash="test", alert_bot_token="tok",
                            alert_bot_chat_id="999")
        notifier = AlertNotifier(FakeClient(), settings)  # type: ignore[arg-type]
        calls = []

        async def fake_send_via_bot(text, *, reply_markup=None, chat_id=None):
            calls.append(str(chat_id))
            return True

        notifier._send_via_bot = fake_send_via_bot  # type: ignore[method-assign]
        ok = asyncio.run(notifier.send_alert_to_client(111, "تنبيه"))
        self.assertTrue(ok)
        self.assertEqual(calls, ["111"])


if __name__ == "__main__":
    unittest.main()
