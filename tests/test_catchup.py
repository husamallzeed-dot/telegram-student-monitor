from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import main as main_module
from main import ManagedAccount, StudentMonitorApp
from matcher import MatchResult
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

    async def iter_messages(self, entity, limit=100, reverse=False, min_id=0, offset_date=None, max_id=0):
        msgs = [m for m in self.messages if m.id > (min_id or 0)]
        if max_id:
            msgs = [m for m in msgs if m.id < max_id]
        if offset_date is not None and not min_id:
            msgs = [m for m in msgs if m.date >= offset_date]
        msgs.sort(key=lambda m: m.id, reverse=not reverse)
        for m in msgs[:limit]:
            yield m


class FakeStorage:
    def __init__(self):
        self.state = {}
        self.checkpoints = {}

    def get_message_checkpoint(self, account_key, chat_id):
        return self.checkpoints.get((account_key, chat_id), 0)

    def set_message_checkpoint(self, account_key, chat_id, message_id, message_at=""):
        key = (account_key, chat_id)
        self.checkpoints[key] = max(self.checkpoints.get(key, 0), message_id)

    def has_message_checkpoints(self, account_key):
        return any(k[0] == account_key for k in self.checkpoints)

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
    app._last_catchup_at = ""
    app._last_missed_sent = None
    app._last_missed_waiting = 0
    app._last_disconnect_at = ""
    app._last_reconnect_at = ""
    app._connection_monitor_ready = False
    app._previous_alive_at = ""
    app._last_alive_at = ""
    app._startup_catchup_scheduled = False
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
        self.assertIn("طلبات فائتة أثناء التوقف", joined)
        self.assertIn("مدة التوقف", joined)
        self.assertIn(": 1", joined)
        self.assertEqual(app._catchup_pending, {})
        self.assertEqual(app._last_missed_count, 1)
        # Only messages from the outage window were scanned, flagged missed.
        self.assertEqual([p[0] for p in app.processed], [2, 3])  # time order: oldest missed first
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



    def test_phone_off_restart_scans_from_checkpoint_once(self):
        t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        msgs = [
            FakeMsg(3, "كلام عادي", t0 + timedelta(hours=2, minutes=5)),
            FakeMsg(2, "احد يسوي مشاريع", t0 + timedelta(hours=2)),
            FakeMsg(1, "احد يسوي مشاريع", t0 - timedelta(minutes=5)),
        ]
        app = bare_app(msgs)
        # Phone was off: no disconnect event, only durable last-alive +
        # per-chat checkpoint from before the stop.
        app.storage.state["bot_last_alive_at"] = t0.isoformat()
        app._previous_alive_at = t0.isoformat()
        app._last_alive_at = t0.isoformat()
        app.storage.checkpoints[("primary", -1001)] = 1
        asyncio.run(app.check_connection_changes(t0 + timedelta(hours=3)))
        joined = "\n".join(app.bot_controller.sent)
        self.assertIn("طلبات فائتة أثناء التوقف", joined)
        self.assertIn(": 1", joined)
        self.assertIn("3 ساعة", joined)
        self.assertEqual([p[0] for p in app.processed], [2, 3])  # time order: oldest missed first
        self.assertTrue(all(p[1] for p in app.processed))
        self.assertEqual(app.storage.checkpoints[("primary", -1001)], 3)
        self.assertEqual(app._catchup_pending, {})

        # Restart again with a newer request: only the new one is scanned.
        app2 = bare_app([FakeMsg(4, "احد يسوي مشاريع", t0 + timedelta(hours=4))] + msgs)
        app2.storage = app.storage
        app2._previous_alive_at = app.storage.state["bot_last_alive_at"]
        app2._last_alive_at = app2._previous_alive_at
        asyncio.run(app2.check_connection_changes(t0 + timedelta(hours=5)))
        self.assertEqual([p[0] for p in app2.processed], [4])
        self.assertEqual(app2.storage.checkpoints[("primary", -1001)], 4)

    def test_checkpoint_never_moves_back(self):
        with tempfile.TemporaryDirectory() as d:
            st = AlertStorage(Path(d) / "t.db")
            st.set_message_checkpoint("primary", -1001, 10, "2026-12-24T00:00:00+00:00")
            st.set_message_checkpoint("primary", -1001, 5, "2026-12-23T00:00:00+00:00")
            self.assertEqual(st.get_message_checkpoint("primary", -1001), 10)
            self.assertTrue(st.has_message_checkpoints("primary"))
            self.assertFalse(st.has_message_checkpoints("sec_9"))



class SlowChatClient(FakeClient):
    """Two chats: a slow one with an old request, a fast one with a fresh."""

    def __init__(self, slow_msgs, fast_msgs, delay=0.6):
        super().__init__([])
        self.slow_msgs = slow_msgs
        self.fast_msgs = fast_msgs
        self.delay = delay

    async def iter_dialogs(self):
        yield SimpleNamespace(
            id=-1001, is_group=True, is_channel=False,
            entity=SimpleNamespace(title="بطيئة", username=None, slow=True),
        )
        yield SimpleNamespace(
            id=-1002, is_group=True, is_channel=False,
            entity=SimpleNamespace(title="سريعة", username=None, slow=False),
        )

    async def iter_messages(self, entity, limit=100, reverse=False, min_id=0, offset_date=None, max_id=0):
        if getattr(entity, "slow", False):
            await asyncio.sleep(self.delay)
            msgs = list(self.slow_msgs)
        else:
            msgs = list(self.fast_msgs)
        msgs = [m for m in msgs if m.id > (min_id or 0)]
        if max_id:
            msgs = [m for m in msgs if m.id < max_id]
        msgs.sort(key=lambda m: m.id, reverse=not reverse)
        for m in msgs[:limit]:
            yield m


class TestCatchupSpeedOrder(unittest.TestCase):
    def test_missed_sent_in_time_order_oldest_to_latest(self):
        now = datetime.now(timezone.utc)
        msgs = [
            FakeMsg(5, "احد يسوي مشاريع", now - timedelta(minutes=5)),
            FakeMsg(4, "احد يسوي مشاريع", now - timedelta(minutes=30)),
            FakeMsg(3, "احد يسوي مشاريع", now - timedelta(hours=5)),
            FakeMsg(2, "احد يسوي مشاريع", now - timedelta(hours=9)),
            FakeMsg(1, "احد يسوي مشاريع", now - timedelta(hours=20)),
        ]
        for m in msgs:
            m.chat_id = -1001
        app = bare_app(msgs)
        sent, done = asyncio.run(
            app.catch_up_account(app.accounts["primary"], now - timedelta(days=1))
        )
        self.assertTrue(done)
        self.assertEqual(sent, 5)
        # Chronological: first after disconnect -> latest current.
        self.assertEqual([p[0] for p in app.processed], [1, 2, 3, 4, 5])

    def test_parallel_chats_sent_in_time_order(self):
        import time as _time

        now = datetime.now(timezone.utc)
        slow = [FakeMsg(1, "احد يسوي مشاريع", now - timedelta(hours=6))]
        fast = [FakeMsg(9, "احد يسوي مشاريع", now - timedelta(minutes=2))]
        slow[0].chat_id = -1001
        fast[0].chat_id = -1002
        app = bare_app([])
        app.accounts["primary"].client = SlowChatClient(slow, fast, delay=0.8)
        started = _time.monotonic()
        sent, done = asyncio.run(
            app.catch_up_account(app.accounts["primary"], now - timedelta(days=1))
        )
        elapsed = _time.monotonic() - started
        self.assertTrue(done)
        self.assertEqual(sent, 2)
        # Oldest first even across chats; scan stays parallel.
        self.assertEqual([p[0] for p in app.processed], [1, 9])
        self.assertLess(elapsed, 1.6)


class TestMissedFirstPriority(unittest.TestCase):
    def test_missed_alert_before_status_summary(self):
        t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        msgs = [FakeMsg(3, "احد يسوي مشاريع", t0 + timedelta(minutes=4))]
        app = bare_app(msgs)
        orig = app._process_incoming

        async def marking(acc, event, missed=False):
            ok = await orig(acc, event, missed=missed)
            if ok:
                app.bot_controller.sent.append("MISSED-ALERT")
            return ok

        app._process_incoming = marking
        asyncio.run(app.check_connection_changes(t0))
        app.accounts["primary"].client.connected = False
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=1)))
        app.accounts["primary"].client.connected = True
        asyncio.run(app.check_connection_changes(t0 + timedelta(minutes=5)))
        sent = app.bot_controller.sent
        self.assertIn("MISSED-ALERT", sent)
        status_idx = next(i for i, x in enumerate(sent) if "رجع الاتصال" in x)
        self.assertLess(sent.index("MISSED-ALERT"), status_idx)

    def test_update_check_deferred_while_catchup_pending(self):
        app = bare_app([])
        app._connection_monitor_ready = True
        app._connection_check_task = None
        app._catchup_pending = {"primary": {"since": "2026-12-24T00:00:00+00:00", "reason": "offline"}}
        self.assertTrue(app._catchup_priority_active())
        asyncio.run(app.maybe_check_for_update())
        # Deferred without consuming the 30-minute throttle or notifying.
        self.assertEqual(getattr(app, "_last_update_check_monotonic", 0.0), 0.0)
        self.assertEqual(app.bot_controller.sent, [])
        # Pending for a disconnected account does not block forever.
        app.accounts["primary"].client.connected = False
        self.assertFalse(app._catchup_priority_active())

    def test_missed_ordered_and_scan_stays_fast(self):
        import time as _time

        now = datetime.now(timezone.utc)
        slow = [FakeMsg(1, "احد يسوي مشاريع", now - timedelta(hours=6))]
        fast = [FakeMsg(9, "احد يسوي مشاريع", now - timedelta(minutes=2))]
        slow[0].chat_id = -1001
        fast[0].chat_id = -1002
        app = bare_app([])
        app.accounts["primary"].client = SlowChatClient(slow, fast, delay=0.8)
        stamps = []
        orig = app._process_incoming

        async def timed(acc, event, missed=False):
            stamps.append(_time.monotonic())
            return await orig(acc, event, missed=missed)

        app._process_incoming = timed
        started = _time.monotonic()
        sent, done = asyncio.run(
            app.catch_up_account(app.accounts["primary"], now - timedelta(days=1))
        )
        self.assertTrue(done)
        self.assertEqual(sent, 2)
        self.assertEqual([p[0] for p in app.processed], [1, 9])
        self.assertLess(stamps[-1] - started, 1.6)  # parallel scan


class TestCatchupRegression(unittest.TestCase):
    def test_checkpoint_jumped_ahead_does_not_hide_missed(self):
        """Outage request, then a newer live message checkpoints past it;
        on return the missed request below the checkpoint still arrives."""
        t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        msgs = [
            FakeMsg(3, "كلام عادي", t0 + timedelta(minutes=6)),
            FakeMsg(2, "احد يسوي مشاريع", t0 + timedelta(minutes=3)),  # during outage
            FakeMsg(1, "احد يسوي مشاريع", t0 - timedelta(minutes=30)),  # before
        ]
        app = bare_app(msgs)
        app.storage.checkpoints[("primary", -1001)] = 3  # jumped ahead live
        sent, done = asyncio.run(
            app.catch_up_account(app.accounts["primary"], t0 + timedelta(minutes=1))
        )
        self.assertTrue(done)
        self.assertEqual(sent, 1)
        self.assertIn(2, [p[0] for p in app.processed])
        self.assertNotIn(1, [p[0] for p in app.processed])

    def test_cap_hit_does_not_advance_checkpoint(self):
        now = datetime.now(timezone.utc)
        msgs = [FakeMsg(i, "احد يسوي مشاريع", now - timedelta(minutes=i)) for i in (3, 2, 1)]
        app = bare_app(msgs)
        old = main_module.CATCHUP_MAX_MESSAGES_PER_CHAT
        main_module.CATCHUP_MAX_MESSAGES_PER_CHAT = 2
        try:
            sent, done = asyncio.run(
                app.catch_up_account(app.accounts["primary"], now - timedelta(days=1))
            )
        finally:
            main_module.CATCHUP_MAX_MESSAGES_PER_CHAT = old
        self.assertFalse(done)
        self.assertEqual(sent, 2)
        # Unscanned older message must not be checkpointed past.
        self.assertEqual(app.storage.checkpoints.get(("primary", -1001), 0), 0)

    def test_incomplete_catchup_stays_pending_and_retries_later(self):
        t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        app = bare_app([])
        app._catchup_pending = {"primary": {"since": t0.isoformat(), "reason": "offline"}}
        calls = []

        async def incomplete(acc, since, reason="offline"):
            calls.append(1)
            return 0, False

        app.catch_up_account = incomplete
        targets = {"primary": ("الحساب الأساسي", True)}
        asyncio.run(app._run_pending_catchups(targets, t0 + timedelta(minutes=5)))
        self.assertIn("primary", app._catchup_pending)
        self.assertTrue(app._catchup_pending["primary"].get("retry_after"))
        self.assertEqual(app._last_missed_sent, 0)
        self.assertEqual(app._last_missed_waiting, 1)
        # Immediate re-check does not hammer; after the delay it retries.
        asyncio.run(app._run_pending_catchups(targets, t0 + timedelta(minutes=5, seconds=30)))
        self.assertEqual(len(calls), 1)
        asyncio.run(app._run_pending_catchups(targets, t0 + timedelta(minutes=7)))
        self.assertEqual(len(calls), 2)

    def test_status_shows_last_catchup_sent_and_waiting(self):
        app = bare_app([])
        app._last_catchup_at = "2026-12-24T00:00:00+00:00"
        app._last_missed_sent = 2
        app._catchup_pending = {"primary": {"since": "2026-12-24T00:00:00+00:00"}}
        text = app.connection_status_text()
        self.assertIn("آخر مسح تعويضي", text)
        self.assertIn("طلبات فائتة أُرسلت في آخر مسح: 2", text)
        self.assertIn("المنتظر للمسح/الإرسال: 1", text)

    def test_missed_same_text_not_swallowed_by_text_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            app = StudentMonitorApp.__new__(StudentMonitorApp)
            app.storage = AlertStorage(Path(d) / "t.db")
            app.settings = SimpleNamespace(
                ignore_self=True, ignore_bots=True, alert_target=None)
            app.me_id = 999
            app.monitoring_allowed = lambda acc: True
            app._should_monitor_chat = lambda *a, **k: True
            app.get_min_message_length = lambda: 10
            app.get_dedup_hours = lambda: 48
            app.get_strictness_for = lambda owner=0: "balanced"
            app.get_smart_options = lambda owner=0: SimpleNamespace(show_reason=False)
            app.get_matcher = lambda owner=0: SimpleNamespace(match=lambda *a, **k: MatchResult(
                matched=True, score=9, confidence="عالية", categories=["مشاريع"]))
            sent = []

            async def send_alert(html_text, reply_markup=None, fallback_client=None):
                sent.append(html_text)
                return True

            app.notifier = SimpleNamespace(
                send_alert=send_alert, alert_bot_chat_id="999", last_error_kind="")
            app.total_match_ms = 0.0
            app.messages_scanned = 0
            app.last_message_monotonic = 0.0
            app.last_alert_process_ms = None
            app.last_alert_latency_ms = None
            acc = ManagedAccount(key="primary", label="x", client=FakeClient([]),
                                 is_primary=True, user_id=999)
            # Identical text already alerted earlier (different message).
            app.storage.record_alert(
                chat_id=-1001, chat_title="g", sender_id=42, sender_name="x",
                sender_username=None, message_id=1, message_link=None,
                categories=[], keywords=[], confidence="عالية",
                message_text="احد يسوي مشاريع")

            def event(mid):
                async def no_entity():
                    return None
                return SimpleNamespace(
                    raw_text="احد يسوي مشاريع", chat_id=-1001, sender_id=42,
                    id=mid, date=datetime.now(timezone.utc), is_group=True,
                    is_channel=False, sender=None,
                    chat=SimpleNamespace(title="مجموعة", username=None),
                    get_sender=no_entity, get_chat=no_entity)

            # Live copy: text dedup still suppresses the repeat.
            self.assertFalse(asyncio.run(app._process_incoming(acc, event(2))))
            # Missed distinct message during outage: must arrive.
            self.assertTrue(asyncio.run(app._process_incoming(acc, event(3), missed=True)))
            self.assertEqual(len(sent), 1)
            self.assertIn("وصلت أثناء الانقطاع", sent[0])
            # Exact same missed message again: no duplicate.
            self.assertFalse(asyncio.run(app._process_incoming(acc, event(3), missed=True)))
            self.assertEqual(len(sent), 1)
            app.storage.close()

if __name__ == "__main__":
    unittest.main()
