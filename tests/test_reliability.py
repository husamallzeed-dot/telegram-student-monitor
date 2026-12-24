from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from bot_control import AlertBotController
from config import Settings
from main import ManagedAccount, StudentMonitorApp
from notifier import AlertNotifier

ROOT = Path(__file__).resolve().parent.parent


class FakeClient:
    def __init__(self, connected: bool, alive: bool = True) -> None:
        self.connected = connected
        self.alive = alive
        self.sent: list[tuple[object, str]] = []

    def is_connected(self) -> bool:
        return self.connected

    async def get_me(self):
        if not self.alive:
            raise ConnectionError("network down")
        return SimpleNamespace(id=1)

    async def disconnect(self) -> None:
        self.connected = False

    async def send_message(self, target, text, **kwargs):
        self.sent.append((target, text))
        return object()


class FakeStorage:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def list_all_accounts(self) -> list[dict]:
        return list(self.rows)

    def is_paused(self) -> bool:
        return False

    def is_subscription_active(self, owner_telegram_id: int = 0) -> bool:
        return True


def bare_app(rows: list[dict]) -> StudentMonitorApp:
    app = StudentMonitorApp.__new__(StudentMonitorApp)
    app.storage = FakeStorage(rows)
    app.accounts = {
        "primary": ManagedAccount(
            key="primary",
            label="الحساب الأساسي",
            client=FakeClient(True),  # type: ignore[arg-type]
            is_primary=True,
        )
    }
    app._account_retry_state = {}
    app._supervising_accounts = False
    app._connecting_accounts = set()
    return app


class TestMultiAccountReliability(unittest.TestCase):
    def test_snapshot_includes_saved_account_that_failed_to_load(self) -> None:
        app = bare_app(
            [{"id": 2, "label": "حساب 2", "enabled": 1, "session_path": "accounts/acc_2"}]
        )
        snapshot = app.accounts_status_snapshot()
        self.assertEqual([row["label"] for row in snapshot], ["الحساب الأساسي", "حساب 2"])
        self.assertTrue(snapshot[0]["connected"])
        self.assertFalse(snapshot[1]["connected"])

    def test_supervisor_reconnects_enabled_disconnected_account(self) -> None:
        row = {"id": 2, "label": "حساب 2", "enabled": 1, "session_path": "accounts/acc_2"}
        app = bare_app([row])
        calls: list[int] = []

        async def fake_connect(saved_row: dict):
            calls.append(int(saved_row["id"]))
            app.accounts["sec_2"] = ManagedAccount(
                key="sec_2",
                label="حساب 2",
                client=FakeClient(True),  # type: ignore[arg-type]
                is_primary=False,
                db_id=2,
            )
            return True, ""

        app._connect_secondary_row = fake_connect  # type: ignore[method-assign]
        asyncio.run(app._supervise_accounts())
        self.assertEqual(calls, [2])
        self.assertEqual(app.active_accounts_count(), 2)

    def test_dead_socket_is_probed_and_reconnected_after_network_returns(self) -> None:
        row = {"id": 2, "label": "حساب 2", "enabled": 1, "session_path": "accounts/acc_2"}
        app = bare_app([row])
        dead = FakeClient(True, alive=False)  # is_connected lies after a drop
        app.accounts["sec_2"] = ManagedAccount(
            key="sec_2",
            label="حساب 2",
            client=dead,  # type: ignore[arg-type]
            is_primary=False,
            db_id=2,
        )
        calls: list[int] = []

        async def fake_connect(saved_row: dict):
            calls.append(int(saved_row["id"]))
            app.accounts["sec_2"].client = FakeClient(True)  # type: ignore[assignment]
            return True, ""

        app._connect_secondary_row = fake_connect  # type: ignore[method-assign]
        # Weak network: first slow probes keep the account; the third
        # consecutive failure proves a dead socket and reconnects.
        app.accounts["sec_2"].probe_failures = 2
        asyncio.run(app._supervise_accounts())
        self.assertFalse(dead.connected)
        self.assertEqual(calls, [2])
        self.assertTrue(app.accounts["sec_2"].client.is_connected())

    def test_supervisor_skips_disabled_account(self) -> None:
        row = {"id": 2, "label": "حساب 2", "enabled": 0, "session_path": "accounts/acc_2"}
        app = bare_app([row])
        calls: list[int] = []

        async def fake_connect(saved_row: dict):
            calls.append(int(saved_row["id"]))
            return True, ""

        app._connect_secondary_row = fake_connect  # type: ignore[method-assign]
        asyncio.run(app._supervise_accounts())
        self.assertEqual(calls, [])

    def test_alert_falls_back_to_source_account_when_primary_down(self) -> None:
        settings = Settings(api_id=1, api_hash="test-only", allow_saved_messages_fallback=True)
        primary = FakeClient(False)
        source = FakeClient(True)
        notifier = AlertNotifier(primary, settings)  # type: ignore[arg-type]
        asyncio.run(
            notifier.send_alert("تنبيه", fallback_client=source)  # type: ignore[arg-type]
        )
        self.assertEqual(len(source.sent), 1)
        self.assertEqual(source.sent[0][0], "me")
        self.assertIn("بوت التنبيهات متعطل", source.sent[0][1])


class TestBotPollingRecovery(unittest.TestCase):
    def test_dead_http_pool_is_dropped_and_next_poll_recovers(self) -> None:
        controller = AlertBotController.__new__(AlertBotController)
        controller.token = "test-only"
        controller.base_url = "https://example.invalid/bot"
        controller.consecutive_failures = 0
        controller.last_success_monotonic = 0.0

        class DeadHttp:
            closed = False

            async def post(self, *args, **kwargs):
                raise ConnectionError("network down")

            async def aclose(self):
                self.closed = True

        class GoodHttp:
            async def post(self, *args, **kwargs):
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {"ok": True, "result": []},
                )

        dead = DeadHttp()
        controller._http = dead  # type: ignore[assignment]
        self.assertIsNone(asyncio.run(controller._api("getUpdates", {})))
        self.assertTrue(dead.closed)
        self.assertIsNone(controller._http)
        self.assertEqual(controller.consecutive_failures, 1)

        controller._http = GoodHttp()  # type: ignore[assignment]
        self.assertIsNotNone(asyncio.run(controller._api("getUpdates", {})))
        self.assertEqual(controller.consecutive_failures, 0)
        self.assertGreater(controller.last_success_monotonic, 0)


class TestWatchdogScripts(unittest.TestCase):
    def test_run_forever_has_lock_and_backoff(self) -> None:
        text = (ROOT / "run_forever.sh").read_text(encoding="utf-8")
        self.assertIn("flock -n", text)
        self.assertIn("RESTART_DELAY", text)
        self.assertIn("termux-wake-lock", text)
        self.assertIn("renew_wake_lock", text)
        self.assertIn("WAKE_LOCK_INTERVAL", text)
        self.assertIn("wake_lock.txt", text)

    def test_boot_scripts_do_not_kill_healthy_session(self) -> None:
        for name in ("setup_termux.sh", "update_termux.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            boot = text.split("start-student-monitor.sh", 1)[1]
            self.assertIn("tmux has-session -t monitor", boot, name)

    def test_check_status_reads_heartbeat(self) -> None:
        text = (ROOT / "check_status.sh").read_text(encoding="utf-8")
        self.assertIn("heartbeat.json", text)
        self.assertIn("الحسابات النشطة", text)
        self.assertIn("نسخة الكود الشغالة", text)
        self.assertIn("Wake Lock", text)
        self.assertIn("غير مقيدة", text)

    def test_stale_heartbeat_restarts_stuck_child(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            shutil.copy(ROOT / "run_forever.sh", app_dir / "run_forever.sh")
            (app_dir / "main.py").write_text(
                "from pathlib import Path\n"
                "import time\n"
                "p = Path(__file__).with_name('starts.txt')\n"
                "p.write_text((p.read_text() if p.exists() else '') + 'x')\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            env = {
                **os.environ,
                "HEARTBEAT_STALE_SECONDS": "1",
                "STARTUP_GRACE_SECONDS": "1",
                "CHECK_INTERVAL": "1",
            }
            proc = subprocess.Popen(
                ["bash", str(app_dir / "run_forever.sh")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            try:
                deadline = time.time() + 12
                starts = ""
                while time.time() < deadline:
                    starts_file = app_dir / "starts.txt"
                    starts = starts_file.read_text() if starts_file.exists() else ""
                    if len(starts) >= 2:
                        break
                    time.sleep(0.2)
                self.assertGreaterEqual(len(starts), 2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def test_child_does_not_inherit_flock_fd(self) -> None:
        text = (ROOT / "run_forever.sh").read_text(encoding="utf-8")
        self.assertIn('"$APP_DIR/main.py" >> "$APP_DIR/logs/main.log" 2>&1 9>&-', text)
        self.assertIn("APP_VERSION", text)

    def test_update_proves_new_process_and_version(self) -> None:
        text = (ROOT / "update_termux.sh").read_text(encoding="utf-8")
        self.assertIn("OLD_PID", text)
        self.assertIn("EXPECTED_VERSION", text)
        self.assertIn("stop_app_processes", text)
        self.assertIn("تشغيل الإصلاح التلقائي botfix", text)

    def test_owner_never_auto_detected_from_latest_message(self) -> None:
        setup = (ROOT / "setup_and_test.py").read_text(encoding="utf-8")
        self.assertNotIn("/getUpdates", setup)
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("effective_chat_id = str(me.id)", main)

    def test_botupdate_short_command_installed(self) -> None:
        for name in ("setup_termux.sh", "update_termux.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("install_botupdate_command", text, name)
            self.assertIn('"$prefix/bin/botupdate"', text, name)
            self.assertIn("BOTUPDATE_RUNNING", text, name)
            self.assertIn("git pull --ff-only origin main", text, name)
            self.assertIn("bash ./update_termux.sh", text, name)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("botupdate", readme)


if __name__ == "__main__":
    unittest.main()
