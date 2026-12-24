from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from telethon import TelegramClient, events, utils
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl.types import Channel, User

from ai_classifier import classify_external
from bot_control import AlertBotController, main_menu_markup
from config import Settings, load_settings
from matcher import (
    STRICTNESS_LABELS,
    VALID_SENSITIVITY,
    VALID_STRICTNESS,
    MatchOptions,
    MatchResult,
    StudentLeadMatcher,
    clear_service_request,
    detect_links,
)
from notifier import AlertNotifier, build_alert_markup, format_alert_html
from storage import AlertStorage
from ui import (
    YEMEN_TZ,
    TermuxColorFormatter,
    brand_header,
    bold,
    emerald,
    muted,
    progress_bar,
    render_startup_banner,
    teal,
)

logger = logging.getLogger("student_monitor")
ROOT = Path(__file__).resolve().parent
# Live messages are the top priority and travel in their own lane:
# catch-up scans/sends in the background, bounded, and yields to any
# live alert in flight. Missed requests go out in time order, from
# the first after the disconnect to the latest. Per-chat checkpoints
# + message dedup make this resumable, no duplicates.
CATCHUP_WINDOW = timedelta(days=7)
CATCHUP_MAX_DIALOGS = 1000
CATCHUP_MAX_MESSAGES_PER_CHAT = 20000
CATCHUP_PAGE_SIZE = 100
CATCHUP_TIMEOUT_SECONDS = 600
CATCHUP_PARALLEL_CHATS = 2
CATCHUP_PARALLEL_ACCOUNTS = 1
CATCHUP_RECENT_WINDOW = timedelta(hours=2)
# Disconnect detection can lag the real drop on a weak network.
CATCHUP_OVERLAP = timedelta(minutes=5)
CATCHUP_RETRY_AFTER = timedelta(seconds=60)
# No reorder delay: the first missed request found goes out at once.
# The priority queue still puts the freshest arrived request first.
CATCHUP_REORDER_SECONDS = 0.0
# Weak-network flapping must not spam "انفصل/رجع الاتصال": only a stop
# this long is worth a notice. Short drops recover silently + catch up.
CONNECTION_NOTICE_AFTER = timedelta(minutes=3)
# A probe failure alone does not prove a dead socket on a weak network.
PROBE_FAILURES_BEFORE_DISCONNECT = 3
PROBE_INTERVAL_SECONDS = 60

# --- Startup heartbeat ---------------------------------------------------
# Written the instant the process starts and refreshed by a daemon thread
# every few seconds, INDEPENDENT of account connection. On weak internet
# client.start()/loading 6 accounts can take minutes; without this the
# supervisor saw a stale heartbeat and killed the new process mid-start,
# so botupdate verification never passed.
_HEARTBEAT_LOCK = threading.Lock()
_HEARTBEAT_PHASE = "starting"
_HEARTBEAT_LAST_PAYLOAD: dict[str, object] = {}
_HEARTBEAT_THREAD_STARTED = False
_HEARTBEAT_PHASE_SINCE = time.monotonic()
_LAST_FULL_HEARTBEAT = 0.0


def _heartbeat_payload(phase: str) -> dict[str, object]:
    payload = dict(_HEARTBEAT_LAST_PAYLOAD)
    payload.update({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "version": os.getenv("APP_VERSION", "").strip() or payload.get("version") or "unknown",
        "phase": phase,
    })
    payload.setdefault("owner_chat_id", "")
    payload.setdefault("paused", False)
    payload.setdefault("accounts_active", 0)
    payload.setdefault("accounts", [])
    payload["phase_age_seconds"] = round(time.monotonic() - _HEARTBEAT_PHASE_SINCE, 1)
    return payload


def write_startup_heartbeat(phase: str | None = None) -> None:
    global _HEARTBEAT_PHASE, _HEARTBEAT_PHASE_SINCE
    try:
        with _HEARTBEAT_LOCK:
            if phase and phase != _HEARTBEAT_PHASE:
                _HEARTBEAT_PHASE = phase
                _HEARTBEAT_PHASE_SINCE = time.monotonic()
            payload = _heartbeat_payload(_HEARTBEAT_PHASE)
            logs_dir = ROOT / "logs"
            logs_dir.mkdir(exist_ok=True)
            tmp = logs_dir / f"heartbeat.json.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(logs_dir / "heartbeat.json")
    except Exception:
        pass  # heartbeat must never kill startup


def set_heartbeat_phase(phase: str) -> None:
    write_startup_heartbeat(phase)


def start_heartbeat_thread() -> None:
    global _HEARTBEAT_THREAD_STARTED
    if _HEARTBEAT_THREAD_STARTED:
        return
    _HEARTBEAT_THREAD_STARTED = True
    write_startup_heartbeat("starting")

    def _loop() -> None:
        while True:
            time.sleep(5)
            # Refresh freely while starting/connecting (weak internet,
            # many accounts) but not forever, and never mask a wedged
            # running process: if the app watchdog stops writing full
            # heartbeats, let this go stale so the supervisor restarts it.
            phase_age = time.monotonic() - _HEARTBEAT_PHASE_SINCE
            if _HEARTBEAT_PHASE == "running" and _LAST_FULL_HEARTBEAT and time.monotonic() - _LAST_FULL_HEARTBEAT > 120:
                continue
            if _HEARTBEAT_PHASE in ("starting", "connecting", "loading_accounts") and phase_age > 600:
                continue
            if _HEARTBEAT_PHASE == "failed":
                continue
            write_startup_heartbeat()

    threading.Thread(target=_loop, name="heartbeat", daemon=True).start()


def save_last_error(exc: BaseException) -> str:
    """Persist the real startup traceback; return its one-line summary."""
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    summary = f"{type(exc).__name__}: {exc}"[:300]
    try:
        logs_dir = ROOT / "logs"
        logs_dir.mkdir(exist_ok=True)
        (logs_dir / "last_error.txt").write_text(
            f"{datetime.now(timezone.utc).isoformat()}\n{summary}\n\n{text}",
            encoding="utf-8",
        )
    except Exception:
        pass
    return summary


def last_error_summary(max_age_seconds: float = 3600) -> str:
    try:
        path = ROOT / "logs" / "last_error.txt"
        if time.time() - path.stat().st_mtime > max_age_seconds:
            return ""
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        return lines[1][:300] if len(lines) > 1 else ""
    except Exception:
        return ""


def setup_logging(level_name: str) -> None:
    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)
    level = getattr(logging, level_name.upper(), logging.INFO)

    console = logging.StreamHandler()
    console.setFormatter(TermuxColorFormatter())

    file_formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        logs_dir / "monitor.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(file_formatter)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)

    # Prevent httpx from logging full Bot API URLs (which contain the bot token)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def build_message_link(chat, message_id: int) -> str | None:
    username = getattr(chat, "username", None)
    if username:
        return f"https://t.me/{username}/{message_id}"
    if isinstance(chat, Channel) and chat.id:
        return f"https://t.me/c/{chat.id}/{message_id}"
    return None


def get_sender_info(sender) -> tuple[int | None, str, str | None, bool]:
    if isinstance(sender, User):
        name = " ".join(part for part in (sender.first_name, sender.last_name) if part).strip()
        return sender.id, (name or "مستخدم"), sender.username, bool(sender.bot)
    if sender is not None:
        title = getattr(sender, "title", None) or "قناة/مجموعة"
        return getattr(sender, "id", None), title, getattr(sender, "username", None), False
    return None, "مستخدم غير معروف", None, False


def update_available(local_sha: str, remote_sha: str) -> bool:
    """True only when both SHAs are known and differ (never guess)."""
    local_sha = (local_sha or "").strip().lower()
    remote_sha = (remote_sha or "").strip().lower()
    return bool(local_sha and remote_sha and local_sha != remote_sha)


def parse_ls_remote(output: str) -> str:
    """Extract the main-branch SHA from `git ls-remote` output."""
    for line in (output or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].endswith("refs/heads/main"):
            return parts[0].strip()
    return ""


HELP_TEXT = """<b>أوامر الإدارة</b>
(تُرسل فقط داخل <b>الرسائل المحفوظة</b> ولا يراها أي شخص)

• <code>.status</code> — عرض حالة المراقبة وإحصائيات اليوم والإجمالي
• <code>.pause</code> — إيقاف المراقبة مؤقتًا
• <code>.resume</code> — استئناف المراقبة
• <code>.groups</code> — عرض قائمة المجموعات في حسابك مع أرقام الـ ID
• <code>.keywords</code> — عرض التصنيفات والكلمات المفتاحية الحالية
• <code>.add كلمة</code> — إضافة كلمة لتصنيف "مخصصة"
• <code>.add مشاريع: كلمة</code> — إضافة كلمة لتصنيف محدد
• <code>.del كلمة</code> — حذف كلمة مفتاحية
• <code>.exclude عبارة</code> — استبعاد عبارة (لإعلانات المنافسين)
• <code>.unexclude عبارة</code> — إزالة عبارة من الاستبعاد
• <code>.reload</code> — إعادة تحميل ملف keywords.json
• <code>.test نص الرسالة</code> — اختبار الفلتر على رسالة معينة"""


@dataclass
class ManagedAccount:
    key: str
    label: str
    client: TelegramClient
    is_primary: bool
    db_id: int | None = None
    user_id: int | None = None
    username: str = ""
    display_name: str = ""
    enabled: bool = True
    owner_telegram_id: int = 0
    messages_scanned: int = 0
    alerts_caught: int = 0
    last_message_monotonic: float = 0.0
    handler_registered: bool = False
    last_error: str = ""
    reconnect_attempts: int = 0
    next_reconnect_monotonic: float = 0.0
    last_probe_monotonic: float = 0.0
    probe_failures: int = 0


class StudentMonitorApp:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.storage = AlertStorage(settings.db_path)
        ignore_comp = self.storage.get_bool_state(
            "ignore_competitor_ads", settings.ignore_competitor_ads
        )
        saved_strictness = self.storage.get_state("filter_strictness", "").strip().lower()
        effective_strictness = (
            saved_strictness
            if saved_strictness in VALID_STRICTNESS
            else settings.filter_strictness
        )
        self.matcher = StudentLeadMatcher(
            keywords_file=settings.keywords_file,
            ignore_competitor_ads=ignore_comp,
            strictness=effective_strictness,
        )
        session = (
            StringSession(settings.session_string)
            if settings.session_string
            else settings.session_name
        )
        self.client = TelegramClient(
            session,
            settings.api_id,
            settings.api_hash,
            connection_retries=10,
            request_retries=5,
            retry_delay=1,
            auto_reconnect=True,
            timeout=20,
            flood_sleep_threshold=30,
            entity_cache_limit=1000,
        )
        self.notifier = AlertNotifier(self.client, settings)
        self.bot_controller: AlertBotController | None = (
            AlertBotController(self) if settings.has_alert_bot_token else None
        )
        self.accounts: dict[str, ManagedAccount] = {}
        self.me_id: int | None = None
        self.account_warnings: list[str] = []
        self._account_retry_state: dict[str, tuple[int, float]] = {}
        self._supervising_accounts = False
        self._connecting_accounts: set[str] = set()
        self._client_matchers: dict[int, StudentLeadMatcher] = {}
        self._connection_state: dict[str, dict[str, object]] = {}
        self._connection_pending: list[str] = []
        self._last_disconnect_at = ""
        self._last_reconnect_at = ""
        self._connection_monitor_ready = False
        self._catchup_pending: dict[str, dict[str, str]] = {}
        self._catchup_running: set[str] = set()
        self._last_missed_count: int | None = None
        self._last_catchup_at = ""
        self._last_missed_sent: int | None = None
        self._last_missed_waiting = 0
        self._previous_alive_at = ""
        self._last_alive_at = ""
        self._startup_catchup_scheduled = False
        self._flushing_pending_alerts = False
        self._live_inflight = 0
        self._live_tasks: set[asyncio.Task] = set()
        self._message_claims: set[tuple[int, int, int]] = set()
        self._connection_check_task: asyncio.Task | None = None
        self._update_check_task: asyncio.Task | None = None
        self._deferred_notices: list[str] = []
        self.phase = "starting"
        self._after_catchup_task: asyncio.Task | None = None
        self._load_connection_monitor()

        # Runtime activity metrics
        self.started_monotonic = time.monotonic()
        self.last_message_monotonic = 0.0
        self.messages_scanned = 0
        self.total_match_ms = 0.0
        self.last_alert_latency_ms: float | None = None
        self.last_alert_process_ms: float | None = None

    # --- Dynamic settings backed by SQLite state with .env defaults ---
    def get_monitor_channels(self) -> bool:
        return self.storage.get_bool_state("monitor_channels", self.settings.monitor_channels)

    def get_min_message_length(self) -> int:
        return max(1, self.storage.get_int_state("min_message_length", self.settings.min_message_length))

    def get_dedup_hours(self) -> int:
        return max(1, self.storage.get_int_state("dedup_hours", self.settings.dedup_hours))

    def get_strictness(self) -> str:
        val = self.storage.get_state("filter_strictness", "").strip().lower()
        if val in VALID_STRICTNESS:
            return val
        return self.matcher.strictness

    def set_strictness(self, mode: str) -> bool:
        if not self.matcher.set_strictness(mode):
            return False
        self.storage.set_state("filter_strictness", mode)
        return True

    # --- Per-client settings / matcher isolation (owner id 0 = operator) ---
    def _client_key(self, owner_telegram_id: int, name: str) -> str:
        return f"client:{int(owner_telegram_id)}:{name}"

    def is_paused_for(self, owner_telegram_id: int = 0) -> bool:
        if int(owner_telegram_id) == 0:
            return self.storage.is_paused()
        return self.storage.get_bool_state(self._client_key(owner_telegram_id, "paused"), False)

    def set_paused_for(self, owner_telegram_id: int, paused: bool) -> None:
        if int(owner_telegram_id) == 0:
            self.storage.set_paused(paused)
        else:
            self.storage.set_bool_state(self._client_key(owner_telegram_id, "paused"), paused)

    def get_smart_options(self, owner_telegram_id: int = 0) -> MatchOptions:
        owner = int(owner_telegram_id)
        # One-time precise-default migration: old installs had links on and
        # balanced sensitivity, which produced unwanted alerts.
        if not self.storage.get_bool_state(self._client_key(owner, "precise_defaults_v1"), False):
            self.storage.set_bool_state(self._client_key(owner, "whatsapp_links"), False)
            self.storage.set_bool_state(self._client_key(owner, "telegram_invite_links"), False)
            self.storage.set_state(self._client_key(owner, "smart_sensitivity"), "conservative")
            if owner == 0:
                self.storage.set_state("filter_strictness", "strict")
                self.matcher.set_strictness("strict")
            else:
                self.storage.set_state(self._client_key(owner, "strictness"), "strict")
            self.storage.set_bool_state(self._client_key(owner, "precise_defaults_v1"), True)
        sensitivity = self.storage.get_state(
            self._client_key(owner, "smart_sensitivity"), "conservative"
        ).strip().lower()
        pos_fb, neg_fb = self.storage.feedback_texts(owner)
        return MatchOptions(
            smart_enabled=self.storage.get_bool_state(
                self._client_key(owner, "smart_enabled"), True
            ),
            whatsapp_links=self.storage.get_bool_state(
                self._client_key(owner, "whatsapp_links"), False
            ),
            telegram_invite_links=self.storage.get_bool_state(
                self._client_key(owner, "telegram_invite_links"), False
            ),
            sensitivity=sensitivity if sensitivity in VALID_SENSITIVITY else "conservative",
            show_reason=self.storage.get_bool_state(
                self._client_key(owner, "show_match_reason"), True
            ),
            ai_enabled=self.storage.get_bool_state(
                self._client_key(owner, "ai_enabled"), True
            ),
            external_ai_enabled=self.storage.get_bool_state(
                self._client_key(owner, "external_ai_enabled"), False
            ),
            positive_feedback=tuple(pos_fb),
            negative_feedback=tuple(neg_fb),
        ).normalized()

    def set_smart_option(self, owner_telegram_id: int, name: str, value: object) -> MatchOptions:
        owner = int(owner_telegram_id)
        if name == "smart_sensitivity":
            if str(value) not in VALID_SENSITIVITY:
                raise ValueError("حساسية غير صالحة")
            self.storage.set_state(self._client_key(owner, name), str(value))
        elif name in {"smart_enabled", "whatsapp_links", "telegram_invite_links", "show_match_reason", "ai_enabled", "external_ai_enabled"}:
            self.storage.set_bool_state(self._client_key(owner, name), bool(value))
        else:
            raise ValueError("إعداد غير معروف")
        opts = self.get_smart_options(owner)
        self.get_matcher(owner).options = opts
        return opts

    def get_matcher(self, owner_telegram_id: int = 0) -> StudentLeadMatcher:
        owner = int(owner_telegram_id)
        if owner == 0:
            self.matcher.options = self.get_smart_options(0)
            return self.matcher
        cached = self._client_matchers.get(owner)
        if cached is not None:
            cached.options = self.get_smart_options(owner)
            return cached
        accounts_dir = ROOT / "accounts"
        accounts_dir.mkdir(exist_ok=True)
        try:
            os.chmod(accounts_dir, 0o700)
        except OSError:
            pass
        kw_file = accounts_dir / f"client_{owner}_keywords.json"
        if not kw_file.exists():
            base = Path(self.settings.keywords_file)
            if not base.is_absolute():
                base = ROOT / base
            if base.exists():
                shutil.copyfile(base, kw_file)
            else:
                kw_file.write_text('{"categories": {}, "exclude_words": []}\n', encoding="utf-8")
            try:
                os.chmod(kw_file, 0o600)
            except OSError:
                pass
        strict = self.storage.get_state(self._client_key(owner, "strictness"), "strict").lower()
        if strict not in VALID_STRICTNESS:
            strict = "strict"
        matcher = StudentLeadMatcher(
            keywords_file=kw_file,
            ignore_competitor_ads=self.storage.get_bool_state(
                self._client_key(owner, "ignore_competitor_ads"), True
            ),
            strictness=strict,
            options=self.get_smart_options(owner),
        )
        self._client_matchers[owner] = matcher
        return matcher

    def get_strictness_for(self, owner_telegram_id: int = 0) -> str:
        return self.get_matcher(owner_telegram_id).strictness

    def set_strictness_for(self, owner_telegram_id: int, mode: str) -> bool:
        if not self.get_matcher(owner_telegram_id).set_strictness(mode):
            return False
        if int(owner_telegram_id) == 0:
            self.storage.set_state("filter_strictness", mode)
        else:
            self.storage.set_state(self._client_key(owner_telegram_id, "strictness"), mode)
        return True

    def monitoring_allowed(self, acc: ManagedAccount) -> bool:
        if not acc.enabled or self.is_paused_for(acc.owner_telegram_id):
            return False
        return self.storage.is_subscription_active(acc.owner_telegram_id)

    def active_accounts_count(self) -> int:
        return sum(
            1 for a in self.accounts.values() if a.enabled and a.client.is_connected()
        )

    # --- Connection follow-up: notify owner on drop / return, no spam ---
    @staticmethod
    def _parse_iso(value: object) -> datetime | None:
        try:
            dt = datetime.fromisoformat(str(value or ""))
        except Exception:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    @staticmethod
    def _format_stop_duration(since: datetime, until: datetime) -> str:
        seconds = max(0, int((until - since).total_seconds()))
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        parts = []
        if days:
            parts.append(f"{days} يوم")
        if hours:
            parts.append(f"{hours} ساعة")
        if minutes or not parts:
            parts.append(f"{minutes} دقيقة")
        return " و".join(parts[:2])

    def _load_connection_monitor(self) -> None:
        # Previous heartbeat survives phone-off/process-kill; it is the
        # start of the stop window when no disconnect was ever observed.
        self._previous_alive_at = self.storage.get_state("bot_last_alive_at", "")
        self._last_alive_at = self._previous_alive_at
        try:
            raw = self.storage.get_state("connection_monitor_v1", "")
            data = json.loads(raw) if raw else {}
            if isinstance(data, dict):
                self._connection_pending = [str(x) for x in data.get("pending", [])][-20:]
                self._last_disconnect_at = str(data.get("last_disconnect_at", ""))
                self._last_reconnect_at = str(data.get("last_reconnect_at", ""))
                pending = data.get("catchup_pending", {})
                if isinstance(pending, dict):
                    for key, value in pending.items():
                        if isinstance(value, dict) and value.get("since"):
                            self._catchup_pending[str(key)] = {
                                "since": str(value["since"]),
                                "reason": str(value.get("reason") or "offline"),
                                "retry_after": str(value.get("retry_after") or ""),
                            }
                        elif value:  # legacy format: key -> since iso
                            self._catchup_pending[str(key)] = {
                                "since": str(value), "reason": "offline"
                            }
                missed = data.get("last_missed_count")
                self._last_missed_count = int(missed) if isinstance(missed, int) else None
                self._last_catchup_at = str(data.get("last_catchup_at") or "")
                sent = data.get("last_missed_sent", missed)
                self._last_missed_sent = int(sent) if isinstance(sent, int) else None
                waiting = data.get("last_missed_waiting", 0)
                self._last_missed_waiting = int(waiting) if isinstance(waiting, int) else 0
        except Exception:
            pass

    def _save_connection_monitor(self) -> None:
        try:
            if self._last_alive_at:
                self.storage.set_state("bot_last_alive_at", self._last_alive_at)
            self.storage.set_state(
                "connection_monitor_v1",
                json.dumps(
                    {
                        "pending": self._connection_pending[-20:],
                        "last_disconnect_at": self._last_disconnect_at,
                        "last_reconnect_at": self._last_reconnect_at,
                        "catchup_pending": self._catchup_pending,
                        "last_missed_count": self._last_missed_count,
                        "last_catchup_at": getattr(self, "_last_catchup_at", ""),
                        "last_missed_sent": getattr(self, "_last_missed_sent", None),
                        "last_missed_waiting": getattr(self, "_last_missed_waiting", 0),
                    },
                    ensure_ascii=False,
                ),
            )
        except Exception:
            pass

    def _schedule_catchup(self, key: str, since: datetime, reason: str) -> None:
        if key == "alert_bot":
            return
        existing = self._catchup_pending.get(key)
        existing_since = self._parse_iso(existing.get("since")) if existing else None
        if existing_since is None or since < existing_since:
            self._catchup_pending[key] = {"since": since.isoformat(), "reason": reason}
        elif existing is not None and reason == "startup":
            existing["reason"] = "startup"

    def _mark_checkpoint(self, acc: ManagedAccount, event) -> None:
        try:
            chat_id = int(getattr(event, "chat_id", 0) or 0)
            message_id = int(getattr(event, "id", 0) or 0)
            date = getattr(event, "date", None)
            self.storage.set_message_checkpoint(
                acc.key, chat_id, message_id,
                date.isoformat() if isinstance(date, datetime) else "",
            )
        except Exception:
            pass

    @staticmethod
    def _connection_time(value: str) -> str:
        try:
            dt = datetime.fromisoformat(value)
            return dt.astimezone(YEMEN_TZ).strftime("%Y-%m-%d %I:%M %p")
        except Exception:
            return value or "غير معروف"

    def _connection_targets(self) -> dict[str, tuple[str, bool]]:
        targets: dict[str, tuple[str, bool]] = {}
        for item in self.accounts_status_snapshot():
            if not item.get("enabled") or not item.get("subscription_active", True):
                continue
            targets[str(item["key"])] = (str(item["label"]), bool(item["connected"]))
        if self.bot_controller is not None:
            failures = int(getattr(self.bot_controller, "consecutive_failures", 0) or 0)
            last_ok = float(getattr(self.bot_controller, "last_success_monotonic", 0) or 0)
            stale = bool(last_ok and time.monotonic() - last_ok > 180)
            targets["alert_bot"] = ("بوت التنبيهات", failures < 3 and not stale)
        return targets

    def connection_status_text(self) -> str:
        targets = self._connection_targets()
        account_targets = {k: v for k, v in targets.items() if k != "alert_bot"}
        connected = sum(1 for _, ok in account_targets.values() if ok)
        lines = [f"الحسابات المتصلة: {connected}/{len(account_targets)}"]
        if "alert_bot" in targets:
            lines.append("بوت التنبيهات: " + ("متصل" if targets["alert_bot"][1] else "منفصل"))
        if self._last_disconnect_at:
            lines.append(f"آخر انقطاع: {self._connection_time(self._last_disconnect_at)}")
        if self._last_reconnect_at:
            lines.append(f"آخر رجوع: {self._connection_time(self._last_reconnect_at)}")
        last_at = getattr(self, "_last_catchup_at", "")
        last_sent = getattr(self, "_last_missed_sent", None)
        if last_sent is None:
            last_sent = self._last_missed_count
        if last_at:
            lines.append(f"آخر مسح تعويضي: {self._connection_time(last_at)}")
        if last_sent is not None:
            lines.append(f"طلبات فائتة أُرسلت في آخر مسح: {last_sent}")
        pending_alerts = 0
        try:
            if hasattr(self.storage, "pending_alert_count"):
                pending_alerts = int(self.storage.pending_alert_count())
        except Exception:
            pending_alerts = 0
        waiting = len(getattr(self, "_catchup_pending", {}) or {}) + pending_alerts
        err = last_error_summary()
        if err and getattr(self, "phase", "") != "running":
            lines.append(f"آخر خطأ بدء: {err} — اكتب botfix في Termux")
        if last_at or waiting:
            lines.append(f"المنتظر للمسح/الإرسال: {waiting}")
        return "\n".join(lines)

    def device_health_text(self) -> str:
        """Boot / Wake Lock / battery readiness, with clear warnings.

        Battery exemption cannot be read from inside Termux, so it is
        reported as unverified with the exact setting to check instead
        of pretending it is fine.
        """
        lines: list[str] = []
        boot_script = Path.home() / ".termux" / "boot" / "start-student-monitor.sh"
        if boot_script.exists() and os.access(boot_script, os.X_OK):
            lines.append("التشغيل بعد إعادة تشغيل الجوال (Boot): جاهز ✅")
        elif boot_script.exists():
            lines.append("⚠️ سكربت Boot موجود لكنه غير قابل للتنفيذ — اكتب botupdate لإصلاحه.")
        else:
            lines.append("⚠️ سكربت Boot غير موجود — اكتب botupdate، وافتح Termux:Boot مرة واحدة.")
        wake_file = ROOT / "logs" / "wake_lock.txt"
        try:
            ts_text, wake_status = wake_file.read_text(encoding="utf-8").split(maxsplit=1)
            wake_age = int(time.time() - int(ts_text))
            if wake_status.strip() == "active" and wake_age <= 180:
                lines.append(f"منع النوم مع قفل الشاشة (Wake Lock): مفعّل ✅ (آخر تجديد قبل {wake_age} ثانية)")
            elif wake_status.strip() == "active":
                lines.append(f"⚠️ Wake Lock قديم (آخر تجديد قبل {wake_age} ثانية) — قد يتوقف مع قفل الشاشة.")
            else:
                lines.append("⚠️ Wake Lock غير مفعّل — قد يتوقف البوت مع قفل الشاشة.")
        except Exception:
            lines.append("⚠️ لا يوجد سجل Wake Lock بعد — قد يتوقف البوت مع قفل الشاشة.")
        revive_file = ROOT / "logs" / "revive_job.txt"
        try:
            _ts, revive_status = revive_file.read_text(encoding="utf-8").split(maxsplit=1)
            if revive_status.strip() == "active":
                lines.append("إحياء تلقائي إذا قتل الجوال Termux مع قفل الشاشة: مفعّل ✅ (فحص كل 15 دقيقة)")
            elif revive_status.strip() == "failed":
                lines.append("⚠️ الإحياء التلقائي فشل جدولة — افتح تطبيق Termux:API مرة واحدة ثم اكتب botupdate.")
            else:
                lines.append(
                    "⚠️ الإحياء التلقائي غير مفعّل: ثبّت تطبيق Termux:API من نفس مصدر Termux "
                    "وافتحه مرة واحدة، ثم اكتب botupdate."
                )
        except Exception:
            lines.append("⚠️ لا يوجد سجل إحياء تلقائي بعد — اكتب botupdate.")
        lines.append(
            "⚠️ البطارية لا أقدر أتحقق منها من داخل Termux: خلّ بطارية Termux وTermux:Boot وTermux:API "
            "على «غير مقيدة»، واسمح بالتشغيل في الخلفية/البدء التلقائي، وثبّت Termux في "
            "التطبيقات الحديثة (قفل) ولا تغلقه منها."
        )
        return "\n".join(lines)

    def auto_update_enabled(self) -> bool:
        """Auto-update is ON by default; owner toggles it from the bot."""
        return self.storage.get_bool_state("auto_update_enabled", True)

    def _catchup_priority_active(self) -> bool:
        """True while missed requests must go out before any other notice.

        Covers startup (first connection check not done yet), a running
        connection check (it may be about to schedule/run catch-up), a
        running catch-up scan, and pending catch-up for a connected
        account. Pending catch-up for a still-disconnected account does
        not block forever: its requests cannot be fetched yet anyway.
        """
        if getattr(self, "_catchup_running", None):
            return True
        task = getattr(self, "_connection_check_task", None)
        if task is not None and not task.done():
            return True
        if not getattr(self, "_connection_monitor_ready", False):
            return True
        now = datetime.now(timezone.utc)
        for key, info in (getattr(self, "_catchup_pending", {}) or {}).items():
            acc = self.accounts.get(key)
            if acc is None or not acc.enabled or not acc.client.is_connected():
                continue
            retry_after = self._parse_iso(info.get("retry_after")) if isinstance(info, dict) else None
            if retry_after is None or retry_after <= now:
                return True
        return False

    async def _wait_catchup_priority_clear(self) -> None:
        while self._catchup_priority_active():
            await asyncio.sleep(0.5)

    async def maybe_report_auto_update(self) -> None:
        """Notify the owner about a finished auto-update, once."""
        result_file = ROOT / "logs" / "auto_update_result.json"
        try:
            if not result_file.exists():
                return
            data = json.loads(result_file.read_text(encoding="utf-8"))
        except Exception:
            return
        status = str(data.get("status") or "")
        accounts = str(data.get("accounts_connected") or "")
        if status == "success":
            text = "✅ <b>تم تحديث البوت تلقائيًا</b> وإعادة تشغيله."
            if accounts:
                text += f"\nالحسابات المتصلة: {accounts}"
        elif status == "rolled_back":
            text = "⚠️ <b>فشل التحديث الجديد</b>، ورجع البوت تلقائيًا للإصدار السابق ويعمل."
            # Do not retry the same broken version in a loop.
            self.storage.set_state("auto_update_failed_sha", str(data.get("to_sha") or ""))
        elif status == "failed":
            text = "❌ <b>فشل التحديث والرجوع</b> — افحص Termux واكتب: <code>botupdate</code>"
            self.storage.set_state("auto_update_failed_sha", str(data.get("to_sha") or ""))
        else:
            return
        if await self._send_connection_notice(text):
            try:
                result_file.unlink()
            except OSError:
                pass

    async def maybe_check_for_update(self) -> None:
        """Check GitHub every ~30min; auto-update safely when enabled.

        Offline (ls-remote fails) means: do nothing, retry next check.
        A version that already failed once is never retried automatically.
        Missed requests first: while catch-up is pending/running, defer
        the update check (and its notices/restart) without consuming
        the 30-minute throttle, so it runs right after catch-up.
        """
        if self._catchup_priority_active():
            return
        await self.maybe_report_auto_update()
        now = time.monotonic()
        if now - getattr(self, "_last_update_check_monotonic", 0.0) < 30 * 60:
            return
        self._last_update_check_monotonic = now
        try:
            local = await asyncio.to_thread(
                subprocess.run,
                ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=15,
            )
            remote = await asyncio.to_thread(
                subprocess.run,
                ["git", "-C", str(ROOT), "ls-remote", "origin", "refs/heads/main"],
                capture_output=True, text=True, timeout=30,
            )
        except Exception:
            return
        local_sha = (local.stdout or "").strip()
        remote_sha = parse_ls_remote(remote.stdout or "")
        if not update_available(local_sha, remote_sha):
            return
        if self.storage.get_state("auto_update_failed_sha") == remote_sha:
            return
        if not self.auto_update_enabled():
            if self.storage.get_state("update_notified_sha") == remote_sha:
                return
            self.storage.set_state("update_notified_sha", remote_sha)
            await self._send_connection_notice(
                "🔄 <b>فيه تحديث جديد للبوت</b>\n"
                "التحديث التلقائي معطّل — اكتب في Termux: <code>botupdate</code>"
            )
            return
        if getattr(self, "_auto_update_started_sha", "") == remote_sha:
            return
        self._auto_update_started_sha = remote_sha
        await self._send_connection_notice(
            "🔄 <b>يحدّث البوت نفسه الآن…</b>\n"
            "نسخة احتياطية ثم تحديث وإعادة تشغيل، وإذا فشل يرجع للإصدار السابق وحده."
        )
        try:
            log_path = ROOT / "logs" / "auto_update.log"
            log_path.parent.mkdir(exist_ok=True)
            with log_path.open("ab") as log_fh:
                subprocess.Popen(
                    ["bash", str(ROOT / "auto_update.sh"), local_sha, remote_sha],
                    cwd=str(ROOT),
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except Exception as exc:
            logger.warning("تعذر بدء التحديث التلقائي: %s", exc)

    async def flush_pending_alerts(self, force_due: bool = False) -> int:
        """Send queued alerts in time order, oldest missed first.

        Stops at the first network failure so later alerts never jump
        ahead of an earlier missed request. force_due (startup/
        reconnect) retries a deferred queue at once."""
        if getattr(self, "_flushing_pending_alerts", False):
            return 0
        due_fn = getattr(self.storage, "due_pending_alerts", None)
        if due_fn is None:
            return 0
        self._flushing_pending_alerts = True
        sent = 0
        try:
            if force_due and hasattr(self.storage, "make_pending_alerts_due"):
                self.storage.make_pending_alerts_due()
            stop = False
            while not stop:
                batch = due_fn(limit=50)
                if not batch:
                    break
                for item in batch:
                    ok = await self.notifier.send_bot_message(
                        item["html_text"],
                        reply_markup=item.get("reply_markup"),
                        chat_id=item["target_chat_id"],
                    )
                    if ok:
                        self.storage.delete_pending_alert(int(item["id"]))
                        sent += 1
                        continue
                    if getattr(self.notifier, "last_error_kind", "") == "permanent":
                        logger.warning("حذف تنبيه معلّق غير قابل للإرسال: %s", item["dedupe_key"])
                        self.storage.delete_pending_alert(int(item["id"]))
                        dedupe_key = str(item.get("dedupe_key") or "")
                        if dedupe_key.startswith("alert:"):
                            try:
                                self.storage.delete_alert(int(dedupe_key.split(":", 1)[1]))
                            except Exception:
                                pass
                        continue
                    attempts = int(item.get("attempts") or 0)
                    delay = min(120.0, 5.0 * (2 ** min(attempts, 4)))
                    self.storage.defer_pending_alert(int(item["id"]), delay, "network")
                    stop = True
                    break
        except Exception as exc:
            logger.warning("تعذر إرسال التنبيهات المعلّقة: %s", exc)
        finally:
            self._flushing_pending_alerts = False
        self._live_inflight = 0
        self._live_tasks: set[asyncio.Task] = set()
        self._message_claims: set[tuple[int, int, int]] = set()
        return sent

    async def _send_connection_notice(self, text: str) -> bool:
        if self.bot_controller is not None:
            try:
                if await self.bot_controller.send(text):
                    return True
            except Exception:
                pass
        try:
            fallback = next(
                (a.client for a in self.accounts.values() if a.client.is_connected()), None
            )
            return await self.notifier.send_alert(text, fallback_client=fallback)
        except Exception:
            return False


    async def catch_up_account(
        self, acc: ManagedAccount, since: datetime, reason: str = "offline"
    ) -> tuple[int, bool]:
        """Fast parallel catch-up, sent in chronological order.

        Chats scan in parallel (bounded); every missed message found is
        then sent in time order, from the first message after the
        disconnect to the latest current message. A chat's checkpoint
        advances only after that chat is fully scanned and every message
        handled (alert sent/queued, or a final rejection), so a crash
        mid-scan rescans safely; exact message dedup prevents any
        duplicate alert.

        The fetch window is the BROADER of (messages after the chat
        checkpoint) and (messages since the disconnect, plus a small
        overlap for late disconnect detection). A checkpoint that
        jumped ahead on a newer live message must never hide an older
        missed request below it.
        """
        if acc.key in self._catchup_running:
            return 0, False
        if not acc.client.is_connected():
            return 0, False
        try:
            if not self.monitoring_allowed(acc):
                return 0, False
        except Exception:
            return 0, False
        if not hasattr(acc.client, "iter_dialogs") or not hasattr(acc.client, "iter_messages"):
            return 0, True
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        floor = now - CATCHUP_WINDOW
        if since < floor:
            since = floor
        scan_since = max(floor, since - CATCHUP_OVERLAP)
        self._catchup_running.add(acc.key)
        sent = 0
        completed = True

        async def _no_entity():
            return None

        # Per-chat bookkeeping: checkpoint only when fully done + all ok.
        chat_state: dict[int, dict] = {}
        found: list[tuple[datetime, int, int, object]] = []

        def _maybe_checkpoint(chat_id: int) -> None:
            st = chat_state.get(chat_id)
            if not st or st["checkpointed"]:
                return
            if st["fetch_done"] and st["processed"] >= st["fetched"]:
                if st["all_ok"] and st.get("fetch_complete", True) and st["max_event"] is not None:
                    self._mark_checkpoint(acc, st["max_event"])
                st["checkpointed"] = True

        async def _scan_chat(dialog) -> None:
            nonlocal completed
            chat_id = getattr(dialog, "id", None)
            checkpoint = 0
            try:
                checkpoint = self.storage.get_message_checkpoint(acc.key, int(chat_id))
            except Exception:
                checkpoint = 0
            st = chat_state.setdefault(int(chat_id), {
                "fetched": 0, "processed": 0, "all_ok": True,
                "fetch_done": False, "fetch_complete": True,
                "checkpointed": False, "max_event": None,
            })
            try:
                max_id = 0
                while st["fetched"] < CATCHUP_MAX_MESSAGES_PER_CHAT:
                    kwargs: dict[str, object] = {
                        "limit": CATCHUP_PAGE_SIZE,
                        "reverse": False,  # newest first: stop paging at the boundary
                    }
                    # No min_id: a jumped-ahead checkpoint would hide
                    # older missed messages. The date/id boundary below
                    # stops paging instead.
                    if max_id:
                        kwargs["max_id"] = max_id
                    page = 0
                    reached_boundary = False
                    async for msg in acc.client.iter_messages(dialog.entity, **kwargs):
                        msg_date = getattr(msg, "date", None)
                        if msg_date is None:
                            continue
                        if msg_date.tzinfo is None:
                            msg_date = msg_date.replace(tzinfo=timezone.utc)
                        msg_id = int(getattr(msg, "id", 0) or 0)
                        if msg_date <= scan_since and (not checkpoint or msg_id <= checkpoint):
                            reached_boundary = True
                            break
                        if st["fetched"] >= CATCHUP_MAX_MESSAGES_PER_CHAT:
                            # One message past the cap proves unscanned
                            # older messages remain: no checkpoint past them.
                            st["fetch_complete"] = False
                            completed = False
                            reached_boundary = True
                            break
                        page += 1
                        max_id = int(getattr(msg, "id", 0) or 0)
                        event = SimpleNamespace(
                            raw_text=(getattr(msg, "message", None) or getattr(msg, "text", None) or ""),
                            chat_id=getattr(msg, "chat_id", None) or chat_id,
                            sender_id=getattr(msg, "sender_id", None),
                            id=getattr(msg, "id", 0),
                            date=msg_date,
                            is_group=bool(getattr(dialog, "is_group", False)),
                            is_channel=bool(getattr(dialog, "is_channel", False)),
                            sender=getattr(msg, "sender", None),
                            chat=dialog.entity,
                            get_sender=getattr(msg, "get_sender", None) if callable(getattr(msg, "get_sender", None)) else _no_entity,
                            get_chat=getattr(msg, "get_chat", None) if callable(getattr(msg, "get_chat", None)) else _no_entity,
                        )
                        # Checkpoint handled per-chat after full scan.
                        event._defer_checkpoint = True
                        if st["max_event"] is None or event.id > st["max_event"].id:
                            st["max_event"] = event
                        st["fetched"] += 1
                        found.append((msg_date, int(chat_id), msg_id, event))
                    if reached_boundary or page < CATCHUP_PAGE_SIZE:
                        break
                else:
                    completed = False  # cap hit: do not checkpoint past unscanned older messages
                    st["fetch_complete"] = False
            except FloodWaitError as exc:
                logger.warning("FloodWait أثناء المسح التعويضي %s: %ds", acc.label, exc.seconds)
                st["all_ok"] = False
                st["fetch_complete"] = False
                completed = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("تعذر مسح مجموعة في الحساب %s: %s", acc.label, exc)
                st["all_ok"] = False
                st["fetch_complete"] = False
                completed = False
            finally:
                st["fetch_done"] = True
                _maybe_checkpoint(int(chat_id))

        async def _produce(dialogs) -> None:
            sem = asyncio.Semaphore(CATCHUP_PARALLEL_CHATS)

            async def _guarded(dialog):
                async with sem:
                    await _scan_chat(dialog)

            await asyncio.gather(*(_guarded(d) for d in dialogs))

        try:
            dialogs = []
            async for dialog in acc.client.iter_dialogs():
                if not (getattr(dialog, "is_group", False) or getattr(dialog, "is_channel", False)):
                    continue
                if len(dialogs) >= CATCHUP_MAX_DIALOGS:
                    completed = False
                    break
                chat_id = getattr(dialog, "id", None)
                is_broadcast = bool(getattr(dialog, "is_channel", False) and not getattr(dialog, "is_group", False))
                if not self._should_monitor_chat(chat_id, is_channel=is_broadcast, owner_telegram_id=acc.owner_telegram_id):
                    continue
                dialogs.append(dialog)

            await _produce(dialogs)
            # Chronological: first missed message -> latest current one.
            found.sort(key=lambda x: (x[0], x[1], x[2]))
            for _date, chat_id, _msg_id, event in found:
                # Live lane first: a current request never waits behind
                # the missed backlog, however long the scan was.
                while getattr(self, "_live_inflight", 0) > 0:
                    await asyncio.sleep(0.05)
                if await self._process_incoming(acc, event, missed=True):
                    sent += 1
                st = chat_state.get(chat_id)
                if st is not None:
                    st["processed"] += 1
                    if not getattr(event, "_checkpoint_ok", True):
                        st["all_ok"] = False
                        completed = False
                    _maybe_checkpoint(chat_id)
                await asyncio.sleep(0)  # let live updates run between sends
            return sent, completed
        except FloodWaitError as exc:
            logger.warning("FloodWait أثناء المسح التعويضي %s: %ds", acc.label, exc.seconds)
            return sent, False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("تعذر المسح التعويضي للحساب %s: %s", acc.label, exc)
            return sent, False
        finally:
            self._catchup_running.discard(acc.key)

    async def _run_pending_catchups(
        self, targets: dict[str, tuple[str, bool]], now: datetime | None = None
    ) -> list[str]:
        """Scan recovered accounts in parallel; return summary lines."""
        now = now or datetime.now(timezone.utc)
        jobs = []
        for key, info in list(self._catchup_pending.items()):
            acc = self.accounts.get(key)
            if acc is None or not targets.get(key, ("", False))[1]:
                continue
            retry_after = self._parse_iso(info.get("retry_after")) if isinstance(info, dict) else None
            if retry_after is not None and retry_after > now:
                continue  # incomplete scan retries shortly, not every check
            since = self._parse_iso(info.get("since") if isinstance(info, dict) else info)
            if since is None:
                self._catchup_pending.pop(key, None)
                continue
            reason = str(info.get("reason") or "offline") if isinstance(info, dict) else "offline"
            jobs.append((key, acc, since, reason))

        sem = asyncio.Semaphore(CATCHUP_PARALLEL_ACCOUNTS)

        async def _one(key, acc, since, reason):
            async with sem:
                try:
                    sent, completed = await asyncio.wait_for(
                        self.catch_up_account(acc, since, reason),
                        timeout=CATCHUP_TIMEOUT_SECONDS,
                    )
                except asyncio.TimeoutError:
                    sent, completed = 0, False
                return key, acc, since, reason, sent, completed

        lines: list[str] = []
        total_sent = 0
        for key, acc, since, reason, sent, completed in await asyncio.gather(
            *(_one(*job) for job in jobs)
        ):
            total_sent += sent
            if completed:
                self._catchup_pending.pop(key, None)
                duration = self._format_stop_duration(since, now)
                # A short stop with nothing missed needs no noise.
                if sent or (now - since) >= CONNECTION_NOTICE_AFTER:
                    lines.append(
                        f"📥 طلبات فائتة أثناء التوقف ({html.escape(acc.label)}): {sent}"
                        f" — مدة التوقف: {duration}"
                    )
            else:
                # Keep the pending window; retry on a later return/check
                # without re-sending what already arrived (exact dedup).
                info = self._catchup_pending.get(key)
                if isinstance(info, dict):
                    info["retry_after"] = (now + CATCHUP_RETRY_AFTER).isoformat()
        if jobs:
            self._last_catchup_at = now.isoformat()
            self._last_missed_sent = total_sent
            self._last_missed_count = total_sent
            pending_alerts = 0
            try:
                if hasattr(self.storage, "pending_alert_count"):
                    pending_alerts = int(self.storage.pending_alert_count())
            except Exception:
                pending_alerts = 0
            self._last_missed_waiting = len(self._catchup_pending) + pending_alerts
        return lines

    async def check_connection_changes(self, now: datetime | None = None) -> None:
        if not hasattr(self, "_catchup_pending"):
            self._catchup_pending = {}
            self._catchup_running = set()
            self._last_missed_count = None
        if not hasattr(self, "_previous_alive_at"):
            self._previous_alive_at = self.storage.get_state("bot_last_alive_at", "")
            self._last_alive_at = self._previous_alive_at
            self._startup_catchup_scheduled = False
        now = now or datetime.now(timezone.utc)
        now_iso = now.isoformat()
        targets = self._connection_targets()
        events: list[str] = []
        reconnected = False
        first = not self._connection_monitor_ready
        if first and not self._startup_catchup_scheduled:
            # Phone-off / process-kill leaves no disconnect event. The
            # durable last-alive time + per-chat checkpoints are the
            # evidence: schedule a startup scan for every account.
            self._startup_catchup_scheduled = True
            previous_alive = self._parse_iso(self._previous_alive_at)
            last_disconnect = self._parse_iso(self._last_disconnect_at)
            for key in targets:
                if key == "alert_bot":
                    continue
                has_checkpoints = False
                try:
                    has_checkpoints = self.storage.has_message_checkpoints(key)
                except Exception:
                    pass
                if key in self._catchup_pending:
                    info = self._catchup_pending[key]
                    since = self._parse_iso(info.get("since") if isinstance(info, dict) else info)
                    if since is not None:
                        self._schedule_catchup(key, since, "startup")
                elif previous_alive is not None:
                    self._schedule_catchup(key, previous_alive, "startup")
                elif last_disconnect is not None:
                    self._schedule_catchup(key, last_disconnect, "startup")
                elif has_checkpoints:
                    self._schedule_catchup(key, now - CATCHUP_WINDOW, "startup")
            if self._catchup_pending:
                # Persist before scanning: another crash must not lose it.
                self._save_connection_monitor()
        for key, (label, connected) in targets.items():
            previous = self._connection_state.get(key)
            if previous is None:
                self._connection_state[key] = {
                    "label": label,
                    "connected": connected,
                    "since": "" if connected else now_iso,
                    "notified": False,
                }
                if not first and not connected:
                    self._last_disconnect_at = now_iso
                    self._schedule_catchup(key, now, "offline")
                continue
            was = bool(previous.get("connected"))
            previous["label"] = label
            if was and not connected:
                previous["connected"] = False
                previous["since"] = now_iso
                previous["notified"] = False
                self._last_disconnect_at = now_iso
                self._schedule_catchup(key, now, "offline")
                # No notice yet: weak-network drops usually recover alone.
            elif not connected:
                since_dt = self._parse_iso(str(previous.get("since") or ""))
                if (
                    not previous.get("notified")
                    and since_dt is not None
                    and now - since_dt >= CONNECTION_NOTICE_AFTER
                ):
                    previous["notified"] = True
                    events.append(
                        f"🔴 انفصل من {self._format_stop_duration(since_dt, now)}: "
                        f"{html.escape(label)} — {self._connection_time(str(previous.get('since') or now_iso))}"
                    )
            elif not was and connected:
                since = str(previous.get("since") or "")
                since_dt = self._parse_iso(since)
                long_stop = bool(
                    previous.get("notified")
                    or (since_dt is not None and now - since_dt >= CONNECTION_NOTICE_AFTER)
                )
                previous["connected"] = True
                previous["since"] = ""
                previous["notified"] = False
                reconnected = True
                self._last_reconnect_at = now_iso
                if long_stop:
                    detail = f" (انفصل {self._connection_time(since)})" if since else ""
                    events.append(
                        f"🟢 رجع الاتصال: {html.escape(label)} — {self._connection_time(now_iso)}{detail}"
                    )
        self._connection_monitor_ready = True
        # Persist pending catch-up BEFORE scanning: a crash/update
        # mid-scan must not lose the missed window.
        self._save_connection_monitor()
        await self.flush_pending_alerts(force_due=bool(first or reconnected))
        events.extend(await self._run_pending_catchups(targets, now))
        if events:
            connected_count = sum(
                1 for k, (_, ok) in targets.items() if k != "alert_bot" and ok
            )
            total_count = sum(1 for k in targets if k != "alert_bot")
            events.append(f"الحسابات المتصلة الآن: {connected_count}/{total_count}")
            self._connection_pending.append("\n".join(events))
        # Retry queued notices (e.g. total outage) until one gets through.
        while self._connection_pending:
            if await self._send_connection_notice(self._connection_pending[0]):
                self._connection_pending.pop(0)
            else:
                break
        self._last_alive_at = now_iso
        self._save_connection_monitor()

    def accounts_status_snapshot(self) -> list[dict[str, object]]:
        """Per-account state for status/heartbeat. Never includes secrets."""
        rows: list[dict[str, object]] = []
        seen_keys: set[str] = set()
        for acc in self.accounts.values():
            seen_keys.add(acc.key)
            rows.append(
                {
                    "key": acc.key,
                    "label": acc.label,
                    "primary": acc.is_primary,
                    "enabled": acc.enabled,
                    "owner_telegram_id": acc.owner_telegram_id,
                    "subscription_active": self.storage.is_subscription_active(acc.owner_telegram_id),
                    "connected": bool(acc.client.is_connected()),
                    "messages_scanned": acc.messages_scanned,
                    "alerts_caught": acc.alerts_caught,
                    "last_error": acc.last_error,
                }
            )
        # Saved accounts that failed to load must still be visible, not hidden.
        for row in self.storage.list_all_accounts():
            key = f"sec_{int(row['id'])}"
            if key in seen_keys:
                continue
            rows.append(
                {
                    "key": key,
                    "label": row["label"],
                    "primary": False,
                    "enabled": bool(row.get("enabled", 1)),
                    "owner_telegram_id": int(row.get("owner_telegram_id") or 0),
                    "subscription_active": self.storage.is_subscription_active(int(row.get("owner_telegram_id") or 0)),
                    "connected": False,
                    "messages_scanned": 0,
                    "alerts_caught": 0,
                    "last_error": "غير متصل",
                }
            )
        return rows

    def write_heartbeat(self) -> None:
        try:
            logs_dir = ROOT / "logs"
            logs_dir.mkdir(exist_ok=True)
            payload = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "pid": os.getpid(),
                # Set by run_forever.sh from `git rev-parse --short HEAD`.
                # Lets update/check prove the NEW code is the one running,
                # instead of trusting a heartbeat left by the old process.
                "version": os.getenv("APP_VERSION", "").strip() or "unknown",
                "owner_chat_id": str(self.me_id or ""),
                "phase": getattr(self, "phase", "running"),
                "paused": self.storage.is_paused(),
                "accounts_active": self.active_accounts_count(),
                "last_disconnect_at": self._last_disconnect_at,
                "last_reconnect_at": self._last_reconnect_at,
                "connection_pending_notices": len(self._connection_pending),
                "pending_alerts": (
                    self.storage.pending_alert_count()
                    if hasattr(self.storage, "pending_alert_count") else 0
                ),
                "last_alert_latency_ms": self.last_alert_latency_ms,
                "last_alert_process_ms": self.last_alert_process_ms,
                "accounts": self.accounts_status_snapshot(),
                "bot_polling_failures": getattr(
                    self.bot_controller, "consecutive_failures", 0
                ),
                "bot_last_success_age_seconds": (
                    round(
                        time.monotonic()
                        - self.bot_controller.last_success_monotonic,
                        1,
                    )
                    if self.bot_controller is not None
                    and self.bot_controller.last_success_monotonic
                    else None
                ),
            }
            global _LAST_FULL_HEARTBEAT
            _LAST_FULL_HEARTBEAT = time.monotonic()
            with _HEARTBEAT_LOCK:
                _HEARTBEAT_LAST_PAYLOAD.clear()
                _HEARTBEAT_LAST_PAYLOAD.update(payload)
            tmp_path = logs_dir / f"heartbeat.json.{os.getpid()}.tmp"
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(logs_dir / "heartbeat.json")
        except Exception as exc:  # heartbeat must never kill monitoring
            logger.debug("تعذر كتابة heartbeat: %s", exc)

    def _should_monitor_chat(
        self, chat_id: int, is_channel: bool, owner_telegram_id: int = 0
    ) -> bool:
        owner = int(owner_telegram_id)
        monitor_channels = (
            self.get_monitor_channels()
            if owner == 0
            else self.storage.get_bool_state(self._client_key(owner, "monitor_channels"), False)
        )
        if is_channel and not monitor_channels:
            return False
        if owner == 0 and chat_id in self.settings.excluded_chat_ids:
            return False
        if chat_id in self.storage.get_excluded_chat_ids(owner):
            return False
        if owner == 0 and self.settings.monitor_mode == "whitelist":
            return chat_id in self.settings.allowed_chat_ids
        return True

    def _register_account_handlers(self, acc: ManagedAccount) -> None:
        if acc.handler_registered:
            return
        acc.handler_registered = True

        @acc.client.on(events.NewMessage(incoming=True))
        async def on_group_message(event: events.NewMessage.Event) -> None:
            # Independent live lane: never queued behind catch-up,
            # reconnect, update, or another account's slow message.
            task = asyncio.create_task(self._process_live(acc, event))
            if not hasattr(self, "_live_tasks"):
                self._live_tasks = set()
            self._live_tasks.add(task)
            task.add_done_callback(self._live_tasks.discard)

    async def _process_live(self, acc: ManagedAccount, event) -> bool:
        self._live_inflight = getattr(self, "_live_inflight", 0) + 1
        try:
            return await self._process_incoming(acc, event, missed=False)
        finally:
            self._live_inflight -= 1

    async def _process_incoming(self, acc: ManagedAccount, event, missed: bool = False) -> bool:
        """Match one message and alert if it is a real request. True if alerted."""
        if True:
            received_mono = time.monotonic()
            checkpoint_ok = False
            try:
                if not self.monitoring_allowed(acc):
                    return False
                if not (event.is_group or event.is_channel):
                    checkpoint_ok = True
                    return False

                now_mono = time.monotonic()
                self.last_message_monotonic = now_mono
                acc.last_message_monotonic = now_mono

                text = (event.raw_text or "").strip()
                min_len = self.get_min_message_length()
                if not text or (
                    len(text) < min_len
                    and not detect_links(text)
                    and not clear_service_request(text)[0]
                ):
                    checkpoint_ok = True
                    return False

                chat_id = event.chat_id
                if isinstance(self.settings.alert_target, int) and chat_id == self.settings.alert_target:
                    checkpoint_ok = True
                    return False
                is_broadcast_channel = bool(event.is_channel and not event.is_group)
                if not self._should_monitor_chat(chat_id, is_channel=is_broadcast_channel, owner_telegram_id=acc.owner_telegram_id):
                    checkpoint_ok = True
                    return False

                # Fast zero-network self check before matching
                if self.settings.ignore_self and acc.user_id and event.sender_id == acc.user_id:
                    checkpoint_ok = True
                    return False

                # Match FIRST using pre-compiled regexes (avoids network lookup on 99% of chatter!)
                t0 = time.perf_counter()
                result = self.get_matcher(acc.owner_telegram_id).match(
                    text,
                    min_length=min_len,
                    strictness=self.get_strictness_for(acc.owner_telegram_id),
                )
                opts_now = self.get_smart_options(acc.owner_telegram_id)
                if (
                    False and opts_now.external_ai_enabled
                    and self.settings.has_external_ai
                    and (not result.matched or result.ai_confidence < 0.75)
                    and (result.ai_confidence >= 0.3 or result.categories or result.keywords)
                ):
                    ext = await classify_external(
                        text,
                        api_key=self.settings.ai_api_key,
                        model=self.settings.ai_model,
                        base_url=self.settings.ai_base_url,
                        timeout=self.settings.ai_timeout,
                    )
                    if ext is not None and ext.matched and ext.confidence >= 0.85 and ext.category in {"homework", "projects", "assignments", "medical_excuse", "companion_excuse", "postgraduate"} and not result.matched:
                        result.matched = True
                        result.score = max(result.score, ext.score)
                        result.confidence = "عالية" if ext.confidence >= 0.8 else "متوسطة"
                        if ext.label not in result.categories:
                            result.categories.append(ext.label)
                        result.ai_category = ext.category
                        result.ai_confidence = ext.confidence
                        result.ai_reason = ext.reason
                        result.reason = ext.reason
                self.total_match_ms += (time.perf_counter() - t0) * 1000.0
                self.messages_scanned += 1
                acc.messages_scanned += 1
                neg_score, pos_score = self.storage.feedback_scores(acc.owner_telegram_id, text)
                if neg_score >= 0.74:
                    logger.debug("مستبعدة نهائيًا بتقييم صاحبها في %s", chat_id)
                    checkpoint_ok = True
                    return False
                if pos_score >= 0.8 and not str(result.excluded_reason).startswith(("competitor", "exclude_word", "embedded_instruction")):
                    if result.matched:
                        result.score = min(10, result.score + 3)
                        result.confidence = "عالية"
                    else:
                        result = MatchResult(
                            matched=True, score=8, confidence="عالية",
                            categories=["مشابه لطلب مناسب"],
                            ai_reason="مشابه لرسالة قيّمتها مناسبة",
                            reason="مشابه لرسالة قيّمتها مناسبة",
                        )
                if not result.matched:
                    if result.excluded_reason:
                        logger.debug("استبعاد في %s (%s)", chat_id, result.excluded_reason)
                    checkpoint_ok = True
                    return False

                if self.storage.has_alert_for_message(chat_id, event.id, acc.owner_telegram_id):
                    checkpoint_ok = True
                    return False
                claim = (int(acc.owner_telegram_id or 0), int(chat_id or 0), int(event.id or 0))
                claims = getattr(self, "_message_claims", None)
                if claims is None:
                    claims = self._message_claims = set()
                if claim in claims:
                    checkpoint_ok = True
                    return False
                claims.add(claim)
                dedup_h = self.get_dedup_hours()
                # A missed distinct message must not be swallowed by an
                # identical text alerted earlier; exact chat/message
                # dedup above already prevents true duplicates.
                if not missed and self.storage.is_duplicate(text, dedup_h, acc.owner_telegram_id, sender_id=event.sender_id, chat_id=chat_id):
                    logger.debug("رسالة مكررة في %s (%s)", chat_id, acc.label)
                    checkpoint_ok = True
                    return False

                # Fetch sender/chat ONLY after match & dedup pass (prefer cached event properties)
                sender = event.sender
                if sender is None and result.score < 8:
                    sender = await event.get_sender()
                sender_id, sender_name, sender_username, is_bot = get_sender_info(sender)
                if sender_id is None:
                    sender_id = event.sender_id

                if self.settings.ignore_bots and is_bot:
                    checkpoint_ok = True
                    return False
                if self.settings.ignore_self and acc.user_id and sender_id == acc.user_id:
                    checkpoint_ok = True
                    return False

                chat = event.chat
                if chat is None and result.score < 8:
                    chat = await event.get_chat()
                chat_title = getattr(chat, "title", None) or str(chat_id)
                message_link = build_message_link(chat, event.id)

                acc_label = acc.label
                alert_id = self.storage.record_alert(
                    chat_id=chat_id,
                    chat_title=chat_title,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    sender_username=sender_username,
                    message_id=event.id,
                    message_link=message_link,
                    categories=result.categories,
                    keywords=(result.strong_phrases + result.keywords),
                    confidence=result.confidence,
                    message_text=text,
                    account_label=acc.label,
                    owner_telegram_id=acc.owner_telegram_id,
                )
                acc.alerts_caught += 1

                alert_html = format_alert_html(
                    chat_title=chat_title,
                    sender_name=sender_name,
                    sender_id=sender_id,
                    sender_username=sender_username,
                    message_text=text,
                    message_link=message_link,
                    result=result,
                    account_label=acc_label,
                    show_reason=self.get_smart_options(acc.owner_telegram_id).show_reason,
                    timestamp=getattr(event, "date", None),
                )
                if missed:
                    alert_html = "⏰ <b>وصلت أثناء الانقطاع</b>\n" + alert_html
                markup = build_alert_markup(
                    alert_id=alert_id,
                    chat_id=chat_id,
                    message_link=message_link,
                    sender_username=sender_username,
                    sender_id=sender_id,
                    handled=False,
                )

                if acc.owner_telegram_id:
                    sent = await self.notifier.send_alert_to_client(
                        acc.owner_telegram_id, alert_html, reply_markup=markup
                    )
                    if not sent:
                        logger.warning("تعذر إرسال تنبيه للعميل %s", acc.owner_telegram_id)
                else:
                    sent = await self.notifier.send_alert(
                        alert_html,
                        reply_markup=markup,
                        fallback_client=acc.client,
                    )
                    if not sent:
                        logger.warning("تعذر إرسال تنبيه المالك عبر بوت التنبيهات")
                if not sent:
                    # Weak network: keep the alert record (dedup) and queue
                    # delivery durably; it goes out in time order as soon as
                    # the network improves, even after a restart.
                    target = (
                        str(acc.owner_telegram_id)
                        if acc.owner_telegram_id
                        else str(getattr(self.notifier, "alert_bot_chat_id", "") or self.me_id or "")
                    )
                    queued = False
                    if target and getattr(self.notifier, "last_error_kind", "") != "permanent":
                        try:
                            self.storage.enqueue_pending_alert(
                                dedupe_key=f"alert:{alert_id}",
                                target_chat_id=target,
                                html_text=alert_html,
                                reply_markup=markup,
                                created_at=getattr(event, "date", None),
                                priority=1 if missed else 0,
                            )
                            queued = True
                        except Exception:
                            queued = False
                    if not queued:
                        try:
                            self.storage.delete_alert(alert_id)
                        except Exception:
                            pass
                        acc.alerts_caught = max(0, acc.alerts_caught - 1)
                        return False
                    logger.info("تنبيه محفوظ في قائمة الانتظار لضعف النت: %s", alert_id)
                checkpoint_ok = True
                self.last_alert_process_ms = round((time.monotonic() - received_mono) * 1000, 1)
                event_date = getattr(event, "date", None)
                if event_date is not None:
                    try:
                        self.last_alert_latency_ms = round(
                            max(0.0, (datetime.now(timezone.utc) - event_date).total_seconds() * 1000), 1
                        )
                    except Exception:
                        pass
                return True
                logger.info(
                    "عميل جديد [%s] | %s | %s | %s (%d/10) | %s",
                    acc.label,
                    chat_title,
                    sender_name,
                    result.confidence,
                    result.score,
                    " · ".join(result.categories),
                )
            except FloodWaitError as exc:
                logger.warning("FloodWait للحساب %s: الانتظار %ds", acc.label, exc.seconds)
                return False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("خطأ أثناء معالجة رسالة في الحساب %s: %s", acc.label, exc)
                return False
            finally:
                try:
                    self._message_claims.discard(
                        (int(acc.owner_telegram_id or 0), int(event.chat_id or 0), int(event.id or 0))
                    )
                except Exception:
                    pass
                try:
                    event._checkpoint_ok = checkpoint_ok
                except Exception:
                    pass
                if checkpoint_ok and not getattr(event, "_defer_checkpoint", False):
                    self._mark_checkpoint(acc, event)

    def _register_primary_commands(self) -> None:
        # Private admin commands strictly inside Saved Messages (legacy backup)
        @self.client.on(events.NewMessage(outgoing=True, pattern=r"^\.[a-z]+"))
        async def on_command(event: events.NewMessage.Event) -> None:
            if not self.me_id or event.chat_id != self.me_id:
                return

            raw = (event.raw_text or "").strip()
            parts = raw.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if cmd == ".help":
                await event.reply(HELP_TEXT, parse_mode="html")
            elif cmd == ".status":
                stats = self.storage.get_stats()
                state_str = "❚❚ متوقف مؤقتًا" if self.storage.is_paused() else "● يعمل ويراقب"
                mode_str = "مجموعات محددة فقط" if self.settings.monitor_mode == "whitelist" else "كل المجموعات"
                delivery_str = "بوت التنبيهات (Bot API)" if self.notifier.use_alert_bot else "بوت التنبيهات غير مهيأ"
                strict_str = STRICTNESS_LABELS.get(self.get_strictness(), self.get_strictness())
                acc_lines = []
                for item in self.accounts_status_snapshot():
                    if int(item.get("owner_telegram_id") or 0) != 0:
                        continue
                    if not item["enabled"]:
                        dot = "❚❚"
                    elif item["connected"]:
                        dot = "●"
                    else:
                        dot = "○"
                    acc_lines.append(
                        f"  {dot} {html.escape(str(item['label']))} — "
                        f"فحص {item['messages_scanned']} · التقاط {item['alerts_caught']}"
                    )
                total_accounts = 1 + len(self.storage.list_accounts_for_owner(0))
                msg = (
                    f"<b>حالة البوت:</b> {state_str}\n"
                    f"<b>الحسابات النشطة:</b> {self.active_accounts_count()}/{total_accounts}\n"
                    + "\n".join(acc_lines)
                    + "\n"
                    f"<b>حساسية الالتقاط:</b> {html.escape(strict_str)}\n"
                    f"<b>وضع المراقبة:</b> {mode_str}\n"
                    f"<b>التنبيهات عبر:</b> {html.escape(delivery_str)}\n"
                    f"<b>تنبيهات اليوم (UTC):</b> {stats['today']}\n"
                    f"<b>إجمالي التنبيهات:</b> {stats['total']}\n"
                    f"<b>عدد التصنيفات:</b> {len(self.matcher.categories)}\n"
                    f"<b>عبارات الاستبعاد:</b> {len(self.matcher.exclude_words)}"
                )
                await event.reply(msg, parse_mode="html")
            elif cmd == ".pause":
                self.storage.set_paused(True)
                await event.reply("❚❚ تم إيقاف المراقبة مؤقتًا. أرسل <code>.resume</code> للاستئناف.", parse_mode="html")
            elif cmd == ".resume":
                self.storage.set_paused(False)
                await event.reply("● تم استئناف مراقبة المجموعات.", parse_mode="html")
            elif cmd == ".groups":
                lines = ["<b>المجموعات الموجودة في حسابك:</b>\n"]
                count = 0
                monitor_chans = self.get_monitor_channels()
                async for dialog in self.client.iter_dialogs():
                    if dialog.is_group or (monitor_chans and dialog.is_channel):
                        full_id = utils.get_peer_id(dialog.entity)
                        title = html.escape(dialog.name or "بدون اسم")
                        kind = "مجموعة" if dialog.is_group else "قناة"
                        lines.append(f"• {title} ({kind})\n  <code>{full_id}</code>")
                        count += 1
                if count == 0:
                    await event.reply("لم يتم العثور على مجموعات في هذا الحساب.")
                    return
                lines.append(f"\nالإجمالي: <b>{count}</b>")
                chunk = ""
                for line in lines:
                    if len(chunk) + len(line) > 3800:
                        await event.reply(chunk, parse_mode="html")
                        chunk = ""
                    chunk += line + "\n"
                if chunk.strip():
                    await event.reply(chunk, parse_mode="html")
            elif cmd == ".keywords":
                lines = ["<b>الكلمات المفتاحية حسب التصنيف:</b>\n"]
                for cat, words in self.matcher.categories.items():
                    lines.append(f"<b>• {html.escape(cat)}:</b> {html.escape('، '.join(words))}")
                lines.append(f"\n<b>الاستبعادات:</b> {html.escape('، '.join(self.matcher.exclude_words[:25]))}")
                if len(self.matcher.exclude_words) > 25:
                    lines.append(f"(+{len(self.matcher.exclude_words) - 25} عبارة أخرى في keywords.json)")
                await event.reply("\n".join(lines)[:4000], parse_mode="html")
            elif cmd == ".add":
                if not arg:
                    await event.reply("الاستخدام: <code>.add كلمة</code> أو <code>.add التصنيف: كلمة</code>", parse_mode="html")
                    return
                if ":" in arg:
                    cat, word = arg.split(":", 1)
                    category, keyword = cat.strip() or "مخصصة", word.strip()
                else:
                    category, keyword = "مخصصة", arg
                if self.matcher.add_keyword(keyword, category=category):
                    await event.reply(f"✓ تمت إضافة <b>{html.escape(keyword)}</b> إلى تصنيف <b>{html.escape(category)}</b>.", parse_mode="html")
                else:
                    await event.reply("هذه الكلمة موجودة مسبقًا أو غير صالحة.")
            elif cmd == ".del":
                if not arg:
                    await event.reply("الاستخدام: <code>.del كلمة</code>", parse_mode="html")
                    return
                removed = self.matcher.remove_keyword(arg)
                if removed:
                    await event.reply(f"✕ تم حذف <b>{html.escape(arg)}</b> من: {html.escape('، '.join(removed))}", parse_mode="html")
                else:
                    await event.reply("لم يتم العثور على هذه الكلمة.")
            elif cmd == ".exclude":
                if not arg:
                    await event.reply("الاستخدام: <code>.exclude عبارة</code>", parse_mode="html")
                    return
                if self.matcher.add_exclude(arg):
                    await event.reply(f"تمت إضافة عبارة الاستبعاد: <b>{html.escape(arg)}</b>", parse_mode="html")
                else:
                    await event.reply("هذه العبارة موجودة مسبقًا.")
            elif cmd == ".unexclude":
                if not arg:
                    await event.reply("الاستخدام: <code>.unexclude عبارة</code>", parse_mode="html")
                    return
                if self.matcher.remove_exclude(arg):
                    await event.reply(f"✓ تمت إزالة عبارة الاستبعاد: <b>{html.escape(arg)}</b>", parse_mode="html")
                else:
                    await event.reply("لم يتم العثور على هذه العبارة.")
            elif cmd == ".reload":
                self.matcher.load()
                await event.reply("↻ تم إعادة تحميل ملف <code>keywords.json</code> بنجاح.", parse_mode="html")
            elif cmd == ".test":
                if not arg:
                    await event.reply("الاستخدام: <code>.test نص الرسالة</code>", parse_mode="html")
                    return
                res = self.matcher.match(
                    arg,
                    min_length=self.get_min_message_length(),
                    strictness=self.get_strictness(),
                )
                if res.matched:
                    await event.reply(
                        f"✓ <b>مطابقة!</b> ({res.score}/10) — حساسية الالتقاط: <b>{html.escape(res.confidence)}</b>\n"
                        f"التصنيف: {html.escape(' • '.join(res.categories))}\n"
                        f"الكلمات: {html.escape('، '.join(res.strong_phrases + res.keywords))}\n"
                        f"التفصيل: {html.escape(res.score_breakdown or '—')}",
                        parse_mode="html",
                    )
                else:
                    reason = html.escape(res.excluded_reason or "لا توجد كلمات طلب/خدمة مطابقة")
                    await event.reply(f"✕ <b>لن يتم إرسال تنبيه.</b>\nالسبب: <code>{reason}</code>", parse_mode="html")

    async def attach_secondary_account(
        self,
        *,
        db_id: int,
        label: str,
        client: TelegramClient,
        user_id: int | None,
        username: str,
        display_name: str,
        enabled: bool = True,
        owner_telegram_id: int = 0,
    ) -> None:
        key = f"sec_{db_id}"
        previous = self.accounts.get(key)
        acc = ManagedAccount(
            key=key,
            label=label,
            client=client,
            is_primary=False,
            db_id=db_id,
            user_id=user_id,
            username=username,
            display_name=display_name,
            enabled=enabled,
            owner_telegram_id=int(owner_telegram_id),
        )
        if previous is not None:
            acc.messages_scanned = previous.messages_scanned
            acc.alerts_caught = previous.alerts_caught
            acc.last_message_monotonic = previous.last_message_monotonic
        self.accounts[key] = acc
        self._register_account_handlers(acc)
        self._account_retry_state.pop(key, None)
        if previous is not None and previous.client is not client:
            # One live client per saved session: an old disconnected client
            # left around can lock the session file or double-handle updates.
            try:
                await previous.client.disconnect()
            except Exception:
                pass
        logger.info("تم تفعيل حساب مراقبة إضافي: %s (ID=%s | نشط=%s)", label, user_id, enabled)

    def set_secondary_account_enabled(self, db_id: int, enabled: bool) -> bool:
        key = f"sec_{db_id}"
        ok = self.storage.set_account_enabled(db_id, enabled)
        acc = self.accounts.get(key)
        if acc is not None:
            acc.enabled = enabled
        return ok

    async def remove_secondary_account(self, db_id: int) -> bool:
        key = f"sec_{db_id}"
        acc = self.accounts.pop(key, None)
        if acc is not None:
            try:
                await acc.client.disconnect()
            except Exception:
                pass
        removed = self.storage.remove_account(db_id)
        if removed:
            session_base = removed.get("session_path", "")
            if session_base:
                for suffix in ("", ".session", ".session-journal"):
                    p = Path(f"{session_base}{suffix}")
                    if p.exists():
                        try:
                            p.unlink()
                        except OSError:
                            pass
            return True
        return False

    async def _connect_secondary_row(self, row: dict) -> tuple[bool, str]:
        key = f"sec_{int(row['id'])}"
        if key in self._connecting_accounts:
            return False, f"جارٍ الاتصال بالحساب «{row['label']}» بالفعل"
        self._connecting_accounts.add(key)
        try:
            return await self._connect_secondary_row_inner(row)
        finally:
            self._connecting_accounts.discard(key)

    async def _connect_secondary_row_inner(self, row: dict) -> tuple[bool, str]:
        db_id = int(row["id"])
        key = f"sec_{db_id}"
        existing = self.accounts.get(key)
        if existing is not None and existing.client.is_connected():
            existing.enabled = bool(row.get("enabled", 1))
            existing.last_error = ""
            self._account_retry_state.pop(key, None)
            return True, ""
        if existing is not None:
            # Release the stale client before opening the same session file.
            try:
                await asyncio.wait_for(existing.client.disconnect(), timeout=10)
            except Exception:
                pass

        owner_id = int(row.get("owner_telegram_id") or 0)
        if owner_id and not self.storage.is_subscription_active(owner_id):
            return False, "اشتراك العميل غير مفعّل أو منتهٍ"
        session_base = row["session_path"]
        session_file = Path(f"{session_base}.session")
        if not session_file.exists():
            # Fallback relative to ROOT in case cwd changed
            alt_base = str(ROOT / session_base)
            if Path(f"{alt_base}.session").exists():
                session_base = alt_base
                session_file = Path(f"{alt_base}.session")
            else:
                return False, f"ملف الجلسة مفقود للحساب «{row['label']}»"

        client = TelegramClient(
            session_base,
            self.settings.api_id,
            self.settings.api_hash,
            connection_retries=10,
            request_retries=5,
            retry_delay=1,
            auto_reconnect=True,
            timeout=20,
            flood_sleep_threshold=30,
            entity_cache_limit=1000,
        )
        try:
            # A single stuck account must not block every other account.
            await asyncio.wait_for(client.connect(), timeout=45)
            if not await asyncio.wait_for(client.is_user_authorized(), timeout=20):
                await client.disconnect()
                return False, f"انتهت صلاحية جلسة الحساب «{row['label']}» — احذفه وأعد إضافته."
            me = await asyncio.wait_for(client.get_me(), timeout=20)
            name = " ".join(p for p in (me.first_name, me.last_name) if p).strip() or row["display_name"]
            await self.attach_secondary_account(
                db_id=db_id,
                label=row["label"],
                client=client,
                user_id=me.id,
                username=me.username or "",
                display_name=name,
                enabled=bool(row.get("enabled", 1)),
                owner_telegram_id=owner_id,
            )
            try:
                os.chmod(session_file, 0o600)
            except OSError:
                pass
            return True, ""
        except Exception as exc:
            try:
                await client.disconnect()
            except Exception:
                pass
            return False, f"تعذر تشغيل الحساب «{row['label']}»: {exc}"

    async def _load_saved_secondary_accounts(self) -> None:
        self.account_warnings.clear()
        rows = [
            r for r in self.storage.list_all_accounts()
            if self.storage.is_subscription_active(int(r.get("owner_telegram_id") or 0))
        ]
        if not rows:
            return
        # Load in parallel: one slow/broken account cannot delay the rest.
        results = await asyncio.gather(
            *(self._connect_secondary_row(row) for row in rows),
            return_exceptions=True,
        )
        for row, result in zip(rows, results):
            if isinstance(result, Exception):
                reason = f"تعذر تشغيل الحساب «{row['label']}»: {result}"
                logger.warning("%s", reason)
                self.account_warnings.append(reason)
                continue
            ok, reason = result
            if not ok and reason:
                logger.warning("%s", reason)
                self.account_warnings.append(reason)

    async def _probe_account(self, acc: ManagedAccount) -> bool:
        """Verify a seemingly connected client really answers Telegram.

        After a network drop Telethon can keep reporting ``is_connected()``
        for a dead socket. A short real request exposes that; disconnecting
        then lets the normal supervisor path rebuild the connection as soon
        as the network is back, instead of waiting forever.
        """
        if not acc.client.is_connected():
            return False
        now = time.monotonic()
        # Messages arriving prove the socket is alive; do not spend
        # weak-network bandwidth probing, and never flap a live account.
        if acc.last_message_monotonic and now - acc.last_message_monotonic < 120:
            acc.probe_failures = 0
            return True
        if now - acc.last_probe_monotonic < PROBE_INTERVAL_SECONDS:
            return True
        acc.last_probe_monotonic = now
        try:
            me = await asyncio.wait_for(acc.client.get_me(), timeout=25)
            if me is None:
                raise ConnectionError("لم يرد تيليجرام على فحص الاتصال")
            acc.probe_failures = 0
            acc.last_error = ""
            return True
        except Exception as exc:
            acc.probe_failures += 1
            acc.last_error = f"ضعف الاتصال: {exc}"
            if acc.probe_failures < PROBE_FAILURES_BEFORE_DISCONNECT:
                # One slow probe on a weak network is not a dead socket.
                logger.info(
                    "فحص اتصال «%s» بطيء (%d/%d) — يبقى متصلًا.",
                    acc.label, acc.probe_failures, PROBE_FAILURES_BEFORE_DISCONNECT,
                )
                return True
            logger.warning(
                "فحص اتصال الحساب «%s» فشل %d مرات (%s) — سيُعاد ربطه تلقائيًا.",
                acc.label, acc.probe_failures, exc,
            )
            acc.probe_failures = 0
            try:
                await asyncio.wait_for(acc.client.disconnect(), timeout=10)
            except Exception:
                pass
            return False

    async def _probe_connected_accounts(self) -> None:
        targets = [
            acc
            for acc in list(self.accounts.values())
            if acc.enabled
            and acc.client.is_connected()
            and self.storage.is_subscription_active(acc.owner_telegram_id)
        ]
        if targets:
            await asyncio.gather(
                *(self._probe_account(acc) for acc in targets),
                return_exceptions=True,
            )

    async def reconnect_all_accounts(self) -> tuple[int, list[str]]:
        warnings: list[str] = []
        reconnected = 0
        await self._probe_connected_accounts()

        primary = self.accounts.get("primary")
        if primary is not None and not primary.client.is_connected():
            ok, reason = await self._reconnect_primary()
            if ok:
                reconnected += 1
            elif reason:
                warnings.append(reason)

        pending_rows = []
        for row in self.storage.list_all_accounts():
            if not self.storage.is_subscription_active(int(row.get("owner_telegram_id") or 0)):
                continue
            key = f"sec_{int(row['id'])}"
            existing = self.accounts.get(key)
            if existing is not None and existing.client.is_connected():
                existing.enabled = bool(row.get("enabled", 1))
                continue
            pending_rows.append(row)
        if pending_rows:
            results = await asyncio.gather(
                *(self._connect_secondary_row(row) for row in pending_rows),
                return_exceptions=True,
            )
            for row, result in zip(pending_rows, results):
                if isinstance(result, Exception):
                    warnings.append(f"تعذر تشغيل الحساب «{row['label']}»: {result}")
                    continue
                ok, reason = result
                if ok:
                    reconnected += 1
                elif reason:
                    warnings.append(reason)
        return reconnected, warnings

    async def _reconnect_primary(self) -> tuple[bool, str]:
        primary = self.accounts.get("primary")
        if primary is None or primary.client.is_connected():
            return True, ""
        try:
            await asyncio.wait_for(primary.client.connect(), timeout=45)
            if not await asyncio.wait_for(
                primary.client.is_user_authorized(), timeout=20
            ):
                primary.last_error = "جلسة الحساب الأساسي غير مصرحة"
                return False, "جلسة الحساب الأساسي انتهت — الحسابات الإضافية ما زالت تعمل."
            primary.last_error = ""
            primary.reconnect_attempts = 0
            logger.info("تمت إعادة اتصال الحساب الأساسي.")
            return True, ""
        except Exception as exc:
            primary.last_error = str(exc)
            return False, f"تعذر إعادة اتصال الحساب الأساسي: {exc}"

    async def _disconnect_account(self, acc: ManagedAccount) -> tuple[bool, str]:
        try:
            await asyncio.wait_for(acc.client.disconnect(), timeout=10)
        except Exception:
            pass
        return True, ""

    async def _supervise_accounts(self) -> None:
        """Keep every enabled account connected; one failure stops nobody."""
        if self._supervising_accounts:
            return
        self._supervising_accounts = True
        try:
            await self._probe_connected_accounts()
            now = time.monotonic()
            jobs: list[tuple[str, object]] = []

            primary = self.accounts.get("primary")
            if primary is not None and not primary.client.is_connected():
                if now >= primary.next_reconnect_monotonic:
                    jobs.append(("primary", self._reconnect_primary()))

            for row in self.storage.list_all_accounts():
                if not bool(row.get("enabled", 1)):
                    continue
                if not self.storage.is_subscription_active(int(row.get("owner_telegram_id") or 0)):
                    acc = self.accounts.get(f"sec_{int(row['id'])}")
                    if acc is not None and acc.client.is_connected():
                        jobs.append(
                            (
                                f"expire_{int(row['id'])}",
                                self._disconnect_account(acc),
                            )
                        )
                    continue
                key = f"sec_{int(row['id'])}"
                existing = self.accounts.get(key)
                if existing is not None and existing.client.is_connected():
                    existing.last_error = ""
                    self._account_retry_state.pop(key, None)
                    continue
                attempts, next_retry = self._account_retry_state.get(key, (0, 0.0))
                if now >= next_retry:
                    jobs.append((key, self._connect_secondary_row(row)))

            if not jobs:
                return
            results = await asyncio.gather(
                *(job for _, job in jobs), return_exceptions=True
            )
            for (key, _), result in zip(jobs, results):
                if isinstance(result, Exception):
                    ok, reason = False, str(result)
                else:
                    ok, reason = result
                if key.startswith("expire_"):
                    continue
                if key == "primary" and primary is not None:
                    if ok:
                        primary.reconnect_attempts = 0
                        primary.next_reconnect_monotonic = 0.0
                    else:
                        primary.reconnect_attempts += 1
                        delay = min(30, 1 * (2 ** min(primary.reconnect_attempts - 1, 5)))
                        primary.next_reconnect_monotonic = time.monotonic() + delay
                        logger.warning("%s (محاولة أخرى بعد %ds)", reason, delay)
                    continue
                if ok:
                    self._account_retry_state.pop(key, None)
                else:
                    attempts, _ = self._account_retry_state.get(key, (0, 0.0))
                    attempts += 1
                    delay = min(30, 1 * (2 ** min(attempts - 1, 5)))
                    self._account_retry_state[key] = (
                        attempts,
                        time.monotonic() + delay,
                    )
                    acc = self.accounts.get(key)
                    if acc is not None:
                        acc.last_error = reason
                        acc.reconnect_attempts = attempts
                    logger.warning("%s (محاولة أخرى بعد %ds)", reason, delay)
        finally:
            self._supervising_accounts = False

    async def _startup_notices_after_catchup(self, long_stop: bool) -> None:
        """Startup banner/warnings only after missed requests go out."""
        if self.bot_controller is None:
            return
        await self._wait_catchup_priority_clear()
        if long_stop:
            banner_ok, bot_username = await self.bot_controller.send_startup_banner()
        else:
            banner_ok, bot_username = True, ""
        if banner_ok and self.account_warnings:
            warn_lines = "\n".join(f"• {html.escape(w)}" for w in self.account_warnings)
            await self.bot_controller.send(
                f"<b>تنبيه بخصوص الحسابات الإضافية:</b>\n\n{warn_lines}"
            )
        elif not banner_ok:
            bot_hint = f"@{bot_username}" if bot_username else "بوت التنبيهات"
            logger.warning(
                "تعذر إرسال لوحة التحكم عبر %s — افتح البوت واضغط Start مرة واحدة لتفعيل الأزرار.",
                bot_hint,
            )

    async def _after_catchup_notices(self) -> None:
        """Status/update/other notices, only after missed requests.

        Waits for the connection check (which runs catch-up and sends
        missed requests first), then flushes deferred notices, sends
        subscription/daily notices, and only then checks for updates.
        """
        await self._wait_catchup_priority_clear()
        if self.bot_controller is not None:
            deferred = getattr(self, "_deferred_notices", [])
            while deferred:
                text = deferred[0]
                if await self.bot_controller.send(text):
                    deferred.pop(0)
                else:
                    break
            # Subscription reminders / expiry (once per expiry date)
            now_utc = datetime.now(timezone.utc)
            for client in self.storage.list_clients():
                cid = int(client["telegram_user_id"])
                expires = self.storage.subscription_expires_at(cid)
                if expires is None:
                    continue
                key = expires.isoformat()
                remaining = expires - now_utc
                if client.get("suspended"):
                    continue
                if remaining <= timedelta(0):
                    if client.get("notified_expired_for") != key:
                        self.storage.mark_client_notified(cid, "notified_expired_for", key)
                        await self.bot_controller.send_to(
                            cid,
                            f"{brand_header('انتهى اشتراكك')}\nتوقفت مراقبة حساباتك تلقائيًا. "
                            "جلستك محفوظة معطّلة للتجديد السريع، أو احذف الربط من القائمة. "
                            "تواصل مع المشغّل للتجديد.",
                        )
                elif remaining <= timedelta(days=1):
                    if client.get("notified_1d_for") != key:
                        self.storage.mark_client_notified(cid, "notified_1d_for", key)
                        await self.bot_controller.send_to(
                            cid, f"{brand_header('تذكير بالتجديد')}\nاشتراكك ينتهي خلال <b>يوم واحد</b>. تواصل مع المشغّل للتجديد."
                        )
                elif remaining <= timedelta(days=3):
                    if client.get("notified_3d_for") != key:
                        self.storage.mark_client_notified(cid, "notified_3d_for", key)
                        await self.bot_controller.send_to(
                            cid, f"{brand_header('تذكير بالتجديد')}\nاشتراكك ينتهي خلال <b>3 أيام</b>. تواصل مع المشغّل للتجديد."
                        )
            # Optional daily summary at 21:00 Yemen time (UTC+3)
            if self.storage.get_bool_state("daily_summary", True):
                now_ye = datetime.now(YEMEN_TZ)
                today_key = now_ye.strftime("%Y-%m-%d")
                if now_ye.hour == 21 and self.storage.get_state("last_summary_day") != today_key:
                    self.storage.set_state("last_summary_day", today_key)
                    summary_text = self.bot_controller._build_summary_text()
                    await self.bot_controller.send(
                        f"🌙 <b>التقرير اليومي التلقائي</b>\n\n{summary_text}"
                    )
        # Update check/notice/restart last of all.
        await self.maybe_check_for_update()

    async def _activity_watchdog(self) -> None:
        while True:
            try:
                self.write_heartbeat()
                await asyncio.wait_for(self._supervise_accounts(), timeout=120)
                # Queued (missed) alerts first. Catch-up runs in the
                # background; status/update/other notices wait for it
                # in _after_catchup_notices, so they never jump ahead
                # of missed requests and never stall supervision.
                if getattr(self, "_flush_task", None) is None or self._flush_task.done():
                    self._flush_task = asyncio.create_task(self.flush_pending_alerts())
                if self._connection_check_task is None or self._connection_check_task.done():
                    self._connection_check_task = asyncio.create_task(
                        self.check_connection_changes()
                    )
                if getattr(self, "_after_catchup_task", None) is None or self._after_catchup_task.done():
                    self._after_catchup_task = asyncio.create_task(
                        self._after_catchup_notices()
                    )
                self.write_heartbeat()
                # Auto-resume timed pause if expired (silently now;
                # its notice waits until after catch-up).
                until = self.storage.get_pause_until()
                if until is not None and datetime.now(timezone.utc) >= until:
                    self.storage.set_pause_until(None)
                    if self.bot_controller is not None:
                        if not hasattr(self, "_deferred_notices"):
                            self._deferred_notices = []
                        self._deferred_notices.append(
                            f"{brand_header('المراقبة عادت')}\nتم استئناف المراقبة على جميع الحسابات تلقائياً."
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("خطأ في مراقب النشاط: %s", exc)
            any_down = any(
                acc.enabled and not acc.client.is_connected()
                for acc in self.accounts.values()
            )
            await asyncio.sleep(3 if any_down else 10)

    async def run(self) -> None:
        self.phase = "connecting"
        set_heartbeat_phase("connecting")
        self.write_heartbeat()
        await self.client.start()
        me = await self.client.get_me()
        self.me_id = me.id
        display_name = " ".join(p for p in (me.first_name, me.last_name) if p).strip() or "الحساب الأساسي"
        primary = ManagedAccount(
            key="primary",
            label="الحساب الأساسي",
            client=self.client,
            is_primary=True,
            user_id=me.id,
            username=me.username or "",
            display_name=display_name,
            enabled=True,
        )
        self.accounts["primary"] = primary
        # Owner alerts always go to the primary account via Bot API.
        # Set this before handlers/secondary accounts can produce an alert,
        # and never trust a possibly stale ALERT_BOT_CHAT_ID from .env.
        self.notifier.set_alert_bot_chat_id(str(me.id))
        if self.bot_controller is not None:
            self.bot_controller.set_owner_chat_id(str(me.id))
        self._register_account_handlers(primary)
        self._register_primary_commands()

        self.phase = "loading_accounts"
        set_heartbeat_phase("loading_accounts")
        self.write_heartbeat()
        await self._load_saved_secondary_accounts()

        stats = self.storage.get_stats()
        strict_label = STRICTNESS_LABELS.get(self.get_strictness(), self.get_strictness())
        delivery_str = (
            "بوت التنبيهات (Bot API)"
            if self.settings.has_alert_bot_token
            else "بوت التنبيهات غير مهيأ"
        )
        print(
            render_startup_banner(
                accounts_active=self.active_accounts_count(),
                accounts_total=len(self.storage.list_all_accounts()) + 1,
                monitor_mode=self.settings.monitor_mode,
                strictness_label=strict_label,
                delivery_mode=delivery_str,
                kw_stats=self.matcher.stats(),
                today_alerts=stats["today"],
                total_alerts=stats["total"],
            )
        )
        logger.info(
            "متصل: %s (@%s | ID=%s) | الحسابات النشطة: %d",
            display_name,
            me.username or "-",
            me.id,
            self.active_accounts_count(),
        )

        bg_tasks: list[asyncio.Task[None]] = [asyncio.create_task(self._activity_watchdog())]
        if self.bot_controller is not None:
            # The primary (owner) account is the only bot owner. Never trust
            # ALERT_BOT_CHAT_ID blindly: it may have been auto-detected from
            # the latest /start, which could be a client's account, turning
            # the client into the owner and the owner into a client.
            configured_chat_id = self.settings.alert_bot_chat_id.strip()
            effective_chat_id = str(me.id)
            if configured_chat_id and configured_chat_id != effective_chat_id:
                logger.warning(
                    "ALERT_BOT_CHAT_ID (%s) لا يطابق الحساب الأساسي (%s) — "
                    "سيُستخدم الحساب الأساسي مالكًا لبوت التنبيهات والاشتراكات.",
                    configured_chat_id,
                    effective_chat_id,
                )
            elif not configured_chat_id:
                logger.info("استخدام معرف حسابك تلقائياً لبوت التنبيهات: %s", effective_chat_id)
            self.notifier.set_alert_bot_chat_id(effective_chat_id)
            self.bot_controller.set_owner_chat_id(effective_chat_id)

            previous_alive = self._parse_iso(self._previous_alive_at)
            long_stop = (
                previous_alive is None
                or datetime.now(timezone.utc) - previous_alive >= timedelta(minutes=10)
            )
            # Missed requests first: register commands now (no message),
            # banner/warnings only after catch-up sends what was missed.
            # Quick restart (update/crash loop): no repeated banner.
            await self.bot_controller.register_commands()
            bg_tasks.append(
                asyncio.create_task(self._startup_notices_after_catchup(long_stop))
            )
            bg_tasks.append(asyncio.create_task(self.bot_controller.run()))
        else:
            logger.error("ALERT_BOT_TOKEN غير مضبوط — لن تصل التنبيهات حتى يُهيأ بوت التنبيهات.")

        self.phase = "running"
        set_heartbeat_phase("running")
        try:
            (ROOT / "logs" / "last_error.txt").unlink(missing_ok=True)
        except Exception:
            pass
        self.write_heartbeat()
        try:
            # Do not tie the whole process to the primary account: if it
            # disconnects, secondary accounts + alert bot keep working while
            # the supervisor retries the primary with backoff.
            await asyncio.Event().wait()
        finally:
            for task in bg_tasks:
                task.cancel()
            await asyncio.gather(*bg_tasks, return_exceptions=True)
            if self.bot_controller is not None:
                await self.bot_controller.stop()
            for acc in list(self.accounts.values()):
                try:
                    await acc.client.disconnect()
                except Exception:
                    pass
            await self.notifier.close()
            self.storage.close()


def print_status_snapshot() -> None:
    """Print a clean Termux status card directly from SQLite and keywords.json."""
    settings = load_settings()
    storage = AlertStorage(settings.db_path)
    try:
        saved_strict = storage.get_state("filter_strictness", "").strip().lower()
        strict = saved_strict if saved_strict in VALID_STRICTNESS else settings.filter_strictness
        matcher = StudentLeadMatcher(settings.keywords_file, strictness=strict)
        stats = storage.get_stats()
        summary = storage.get_daily_summary(24)
        extra_accounts = storage.list_all_accounts()
        paused = storage.is_paused()
        state_badge = "متوقف مؤقتاً" if paused else "مفعّل (يعمل بالخلفية)"
        print(
            render_startup_banner(
                accounts_active=1 + sum(1 for a in extra_accounts if a.get("enabled")),
                accounts_total=1 + len(extra_accounts),
                monitor_mode=settings.monitor_mode,
                strictness_label=STRICTNESS_LABELS.get(strict, strict),
                delivery_mode="Bot API" if settings.has_alert_bot_token else "Bot غير مهيأ",
                kw_stats=matcher.stats(),
                today_alerts=stats["today"],
                total_alerts=stats["total"],
            )
        )
        print(f"  {muted('الحالة')}   : {emerald(state_badge)}")
        print(f"  {muted('آخر 24س')}  : {bold(str(summary['count']))} عميل · متابعة {progress_bar(summary['handled'], summary['count'])}")
        if summary["top_categories"]:
            cats = " · ".join(f"{c} ({n})" for c, n in summary["top_categories"][:4])
            print(f"  {muted('التصنيف')}  : {teal(cats)}")
        print("")
    finally:
        storage.close()


async def main() -> None:
    if "--status" in sys.argv[1:]:
        print_status_snapshot()
        return
    # Heartbeat FIRST, before settings/accounts: proof of life while
    # weak internet makes connection take minutes.
    start_heartbeat_thread()
    settings = load_settings()
    setup_logging(settings.log_level)
    app = StudentMonitorApp(settings)
    await app.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("تم إيقاف البوت يدويًا.")
    except BaseException as exc:  # save the real reason for botfix/status
        summary = save_last_error(exc)
        write_startup_heartbeat("failed")
        print(f"❌ فشل بدء البوت: {summary}", file=sys.stderr, flush=True)
        print("اكتب في Termux: botfix", file=sys.stderr, flush=True)
        raise SystemExit(1)
