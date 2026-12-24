from __future__ import annotations

import asyncio
import html
import logging
import os
import stat
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from telethon import TelegramClient, utils
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)

from matcher import SENSITIVITY_LABELS, STRICTNESS_LABELS, VALID_STRICTNESS
from notifier import DIVIDER, build_alert_markup
from ui import BRAND_NAME, brand_footer, brand_header, format_yemen_time, progress_bar, score_bar

if TYPE_CHECKING:
    from main import StudentMonitorApp

logger = logging.getLogger("student_monitor.bot")

DEFAULT_REPLY_TEMPLATE = (
    "السلام عليكم ورحمة الله وبركاته، اطّلعت على طلبك وأقدر أساعدك بإذن الله. "
    "ممكن ترسل التفاصيل والموعد المطلوب؟"
)

ROOT = Path(__file__).resolve().parent
ACCOUNTS_DIR = ROOT / "accounts"
PENDING_TIMEOUT_SECONDS = 300  # 5 minutes
_PHONE_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

STRICTNESS_SHORT = {
    "strict": "صارم",
    "balanced": "متوازن",
    "broad": "شامل",
}


def normalize_phone_input(raw_phone: str) -> str:
    cleaned = raw_phone.translate(_PHONE_DIGIT_MAP).strip()
    phone = "".join(ch for ch in cleaned if ch.isdigit() or ch == "+")
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    elif phone and not phone.startswith("+") and len(phone) >= 10:
        phone = "+" + phone
    return phone


def main_menu_markup(paused: bool, accounts_count: int | None = None) -> dict[str, Any]:
    pause_btn = (
        {"text": "▶ استئناف", "callback_data": "resume"}
        if paused
        else {"text": "❚❚ إيقاف مؤقت", "callback_data": "pause_menu"}
    )
    acc_label = f"الحسابات · {accounts_count}" if accounts_count is not None else "الحسابات"
    # الأساسي فقط ظاهر؛ الباقي داخل «التحكم» حتى لا تربك القائمة.
    return {
        "inline_keyboard": [
            [
                {"text": "الحالة", "callback_data": "status"},
                {"text": "اختبار رسالة", "callback_data": "test_msg"},
            ],
            [
                {"text": acc_label, "callback_data": "accounts"},
                {"text": "العملاء والاشتراكات", "callback_data": "clients"},
            ],
            [
                pause_btn,
                {"text": "التحكم", "callback_data": "settings"},
            ],
        ]
    }


def cancel_markup(back_to: str = "cancel") -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": "✕ إلغاء", "callback_data": back_to}]]}


def back_menu_markup(back_to: str = "menu", label: str = "‹ الرئيسية") -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": label, "callback_data": back_to}]]}


def _format_duration(seconds: float) -> str:
    secs = max(0, int(seconds))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, s = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}ي")
    if hours:
        parts.append(f"{hours}س")
    if minutes:
        parts.append(f"{minutes}د")
    if not parts:
        parts.append(f"{s}ث")
    return " ".join(parts)


def _safe_cb(prefix: str, value: str, max_bytes: int = 64) -> str | None:
    data = f"{prefix}{value}"
    if len(data.encode("utf-8")) > max_bytes:
        return None
    return data


@dataclass
class PendingFlow:
    step: str
    chat_id: str = ""
    created_at: float = field(default_factory=time.monotonic)
    data: dict[str, Any] = field(default_factory=dict)
    temp_client: TelegramClient | None = None

    def expired(self) -> bool:
        return (time.monotonic() - self.created_at) > PENDING_TIMEOUT_SECONDS


class AlertBotController:
    """Zero-dependency Telegram Bot API long-polling controller for the owner."""

    def __init__(self, app: StudentMonitorApp) -> None:
        self.app = app
        self.token = app.settings.alert_bot_token
        self.owner_chat_id = str(app.settings.alert_bot_chat_id).strip()
        self.base_url = f"https://api.telegram.org/bot{self.token}"
        self._http: httpx.AsyncClient | None = None
        self._offset = 0
        self.consecutive_failures = 0
        self.last_success_monotonic = 0.0
        self._webhook_cleared = False
        self._stop_event = asyncio.Event()
        self._pending_by_chat: dict[str, PendingFlow] = {}

    def set_owner_chat_id(self, chat_id: str | int) -> None:
        self.owner_chat_id = str(chat_id).strip()

    @property
    def _pending(self) -> PendingFlow | None:
        return self._pending_by_chat.get(self.owner_chat_id)

    @_pending.setter
    def _pending(self, flow: PendingFlow | None) -> None:
        if flow is None:
            self._pending_by_chat.pop(self.owner_chat_id, None)
        else:
            flow.chat_id = flow.chat_id or self.owner_chat_id
            self._pending_by_chat[self.owner_chat_id] = flow

    def _get_pending(self, chat_id: str | int) -> PendingFlow | None:
        return self._pending_by_chat.get(str(chat_id))

    def _set_pending(self, chat_id: str | int, flow: PendingFlow | None) -> None:
        key = str(chat_id)
        if flow is None:
            self._pending_by_chat.pop(key, None)
        else:
            flow.chat_id = key
            self._pending_by_chat[key] = flow

    def _is_owner(self, chat_id: str | int, from_id: str | int = "") -> bool:
        return bool(self.owner_chat_id) and str(chat_id) == self.owner_chat_id and (
            not from_id or str(from_id) == self.owner_chat_id
        )

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(35.0, connect=10.0),
                limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                headers={"Accept-Encoding": "gzip"},
            )
        return self._http

    async def _reset_http(self) -> None:
        http, self._http = self._http, None
        if http is not None:
            try:
                await asyncio.wait_for(http.aclose(), timeout=5)
            except Exception:
                pass

    async def _api(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            http = await self._get_http()
            # Long-poll needs a long read; other calls fail/queue faster.
            read = 35.0 if method == "getUpdates" else min(25.0, 15.0 + 5.0 * self.consecutive_failures)
            resp = await http.post(
                f"{self.base_url}/{method}", json=payload or {},
                timeout=httpx.Timeout(read, connect=10.0),
            )
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                self.consecutive_failures = 0
                self.last_success_monotonic = time.monotonic()
                return data
            desc = str(data.get("description", ""))
            if "message is not modified" in desc.lower():
                self.consecutive_failures = 0
                self.last_success_monotonic = time.monotonic()
                return data
            self.consecutive_failures += 1
            logger.warning("Bot API %s failed (%s): %s", method, resp.status_code, desc)
            return None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.consecutive_failures += 1
            err_text = str(exc)
            if self.token:
                err_text = err_text.replace(self.token, "***")
            logger.warning("Bot API %s error: %s", method, err_text)
            # A pooled connection can stay dead after the network returns.
            # Drop it so the next poll opens a fresh one.
            await self._reset_http()
            return None

    async def send(
        self,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        chat_id: str | int | None = None,
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {
            "chat_id": str(chat_id) if chat_id is not None else self.owner_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self._api("sendMessage", payload)

    async def send_to(
        self, chat_id: str | int, text: str, *, reply_markup: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        return await self.send(text, reply_markup=reply_markup, chat_id=chat_id)

    async def edit(
        self,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        chat_id: str | int | None = None,
    ) -> bool:
        payload: dict[str, Any] = {
            "chat_id": str(chat_id) if chat_id is not None else self.owner_chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = await self._api("editMessageText", payload)
        return res is not None

    async def _nav(
        self,
        msg_id: int | None,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        chat_id: str | int | None = None,
    ) -> None:
        """Navigate cleanly in-place when possible to avoid cluttering the chat."""
        if msg_id:
            ok = await self.edit(msg_id, text, reply_markup=reply_markup, chat_id=chat_id)
            if ok:
                return
        await self.send(text, reply_markup=reply_markup, chat_id=chat_id)

    async def edit_reply_markup(
        self,
        message_id: int,
        reply_markup: dict[str, Any],
        chat_id: str | int | None = None,
    ) -> None:
        await self._api(
            "editMessageReplyMarkup",
            {
                "chat_id": str(chat_id) if chat_id is not None else self.owner_chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
        )

    async def delete_msg(self, message_id: int, chat_id: str | int | None = None) -> None:
        await self._api(
            "deleteMessage",
            {
                "chat_id": str(chat_id) if chat_id is not None else self.owner_chat_id,
                "message_id": message_id,
            },
        )

    async def answer_cb(self, callback_id: str, text: str = "", show_alert: bool = False) -> None:
        await self._api(
            "answerCallbackQuery",
            {
                "callback_query_id": callback_id,
                "text": text[:190],
                "show_alert": show_alert,
            },
        )

    async def _clear_pending(
        self, chat_id: str | int | None = None, *, remove_temp_session: bool = False
    ) -> None:
        key = str(chat_id) if chat_id is not None else self.owner_chat_id
        flow = self._pending_by_chat.pop(key, None)
        if flow is None:
            return
        if flow.temp_client is not None:
            try:
                await flow.temp_client.disconnect()
            except Exception:
                pass
            if remove_temp_session:
                session_base = flow.data.get("session_base")
                if session_base:
                    for suffix in ("", ".session", ".session-journal"):
                        p = Path(f"{session_base}{suffix}")
                        if p.exists():
                            try:
                                p.unlink()
                            except OSError:
                                pass

    async def register_commands(self) -> None:
        commands = [
            {"command": "start", "description": "بدء / فتح القائمة"},
            {"command": "menu", "description": "فتح لوحة التحكم"},
            {"command": "status", "description": "حالة المراقبة والأداء"},
            {"command": "summary", "description": "ملخص آخر 24 ساعة"},
            {"command": "keywords", "description": "إدارة الكلمات"},
            {"command": "test", "description": "اختبار رسالة على الفلتر"},
            {"command": "accounts", "description": "الحسابات المربوطة / إضافة رقم"},
            {"command": "clients", "description": "العملاء والاشتراكات (للمالك)"},
            {"command": "groups", "description": "المجموعات المراقبة"},
            {"command": "pause", "description": "إيقاف المراقبة مؤقتاً"},
            {"command": "resume", "description": "استئناف المراقبة"},
        ]
        await self._api("setMyCommands", {"commands": commands})

    async def get_bot_username(self) -> str:
        me = await self._api("getMe")
        if me and isinstance(me.get("result"), dict):
            return str(me["result"].get("username") or "").strip()
        return ""

    async def send_startup_banner(self) -> tuple[bool, str]:
        await self.register_commands()
        text, markup = self._build_home_view(startup=True)
        sent = await self.send(text, reply_markup=markup)
        if sent is not None:
            return True, ""
        return False, await self.get_bot_username()

    async def run(self) -> None:
        logger.info("تم تشغيل لوحة التحكم التفاعلية داخل بوت التنبيهات.")
        while not self._stop_event.is_set():
            if not self._webhook_cleared:
                cleared = await self._api(
                    "deleteWebhook", {"drop_pending_updates": False}
                )
                self._webhook_cleared = cleared is not None
                if not self._webhook_cleared:
                    await asyncio.sleep(min(15, 2 ** min(self.consecutive_failures, 4)))
                    continue
            for pending_chat, flow in list(self._pending_by_chat.items()):
                if flow.expired():
                    await self._clear_pending(pending_chat, remove_temp_session=True)
                    await self.send_to(
                        pending_chat, "انتهت مهلة العملية السابقة وتم إلغاؤها تلقائياً."
                    )

            data = await self._api(
                "getUpdates",
                {
                    "offset": self._offset,
                    "timeout": 25,
                    "allowed_updates": ["message", "callback_query"],
                },
            )
            if not data:
                await asyncio.sleep(min(15, 2 ** min(self.consecutive_failures, 4)))
                continue

            for upd in data.get("result", []):
                upd_id = upd.get("update_id", 0)
                if upd_id >= self._offset:
                    self._offset = upd_id + 1
                try:
                    if "callback_query" in upd:
                        await self._handle_callback(upd["callback_query"])
                    elif "message" in upd:
                        await self._handle_message(upd["message"])
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("خطأ أثناء معالجة تحديث البوت: %s", exc)

    async def stop(self) -> None:
        self._stop_event.set()
        for pending_chat in list(self._pending_by_chat):
            await self._clear_pending(pending_chat, remove_temp_session=True)
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # --- Helper screen builders ---
    def _menu_markup(self) -> dict[str, Any]:
        return main_menu_markup(
            self.app.storage.is_paused(),
            accounts_count=sum(1 for a in self.app.accounts.values() if a.owner_telegram_id == 0 and a.enabled and a.client.is_connected()),
        )

    def _build_home_view(self, *, startup: bool = False) -> tuple[str, dict[str, Any]]:
        paused = self.app.storage.is_paused()
        stats = self.app.storage.get_stats()
        owner_accounts = [a for a in self.app.accounts.values() if a.owner_telegram_id == 0]
        active_acc = sum(1 for a in owner_accounts if a.enabled and a.client.is_connected())
        total_acc = 1 + len(self.app.storage.list_accounts_for_owner(0))
        clients_count = len(self.app.storage.list_clients())
        strict_key = self.app.get_strictness()
        strict_label = STRICTNESS_SHORT.get(strict_key, strict_key)

        if paused:
            state_line = "❚❚ <b>الحالة</b>   متوقف مؤقتاً"
        else:
            state_line = "● <b>الحالة</b>   يراقب الآن بنشاط"

        subtitle = "القائمة · يعمل الآن" if startup else "القائمة"
        text = (
            f"{brand_header(subtitle)}\n"
            f"{state_line}\n"
            f"<b>حساباتك</b>   {active_acc}/{total_acc} متصل   ·   <b>العملاء</b>   {clients_count}\n"
            f"<b>حساسية الالتقاط</b>   {strict_label}\n"
            f"<b>طلبات اليوم</b>   {stats['today']}   "
            f"<code>{progress_bar(stats['handled_today'], stats['today'])}</code>\n"
            f"{brand_footer()}"
        )
        return text, self._menu_markup()

    def _build_status_text(self) -> str:
        stats = self.app.storage.get_stats()
        paused = self.app.storage.is_paused()
        pause_until = self.app.storage.get_pause_until()
        if paused and pause_until:
            rem = _format_duration((pause_until - datetime.now(timezone.utc)).total_seconds())
            state_str = f"❚❚ متوقف مؤقتاً (يستأنف خلال {rem})"
        elif paused:
            state_str = "❚❚ متوقف مؤقتاً"
        else:
            state_str = "● يعمل ويراقب بنشاط"

        uptime = _format_duration(time.monotonic() - self.app.started_monotonic)
        last_msg_str = "لم تصل بعد"
        if self.app.last_message_monotonic > 0:
            ago = _format_duration(time.monotonic() - self.app.last_message_monotonic)
            last_msg_str = f"قبل {ago}"

        recent = self.app.storage.get_recent_alerts(limit=1)
        last_alert_str = "لا تنبيه بعد"
        if recent:
            created = str(recent[0].get("created_at") or "")
            last_alert_str = created[:16].replace("T", " ") or "—"
        muted_count = len(self.app.storage.get_excluded_chat_ids()) + len(
            self.app.settings.excluded_chat_ids
        )
        mode_str = "مجموعات محددة" if self.app.settings.monitor_mode == "whitelist" else "كل المجموعات"
        strict_label = STRICTNESS_LABELS.get(self.app.get_strictness(), self.app.get_strictness())
        kw_s = self.app.matcher.stats()

        acc_lines: list[str] = []
        for item in self.app.accounts_status_snapshot():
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
        acc_block = "\n".join(acc_lines) if acc_lines else "  —"
        latency = getattr(self.app, "last_alert_latency_ms", None)
        latency_line = f"• <b>سرعة آخر تنبيه:</b> {latency / 1000:.1f} ثانية\n" if latency is not None else ""

        return (
            f"{brand_header('الحالة')}\n"
            f"{DIVIDER}\n"
            f"• <b>الحالة:</b> {state_str}\n"
            f"• <b>مدة التشغيل:</b> {uptime}\n"
            f"• <b>آخر رسالة وصلت:</b> {last_msg_str}\n"
            f"• <b>آخر تنبيه:</b> {html.escape(last_alert_str)}\n"
            f"• <b>رسائل مفحوصة:</b> {self.app.messages_scanned}\n"
            f"{latency_line}"
            f"{DIVIDER}\n"
            f"<b>اليوم:</b> {stats['today']} عميل  (تم التواصل: {stats['handled_today']})\n"
            f"<code>{progress_bar(stats['handled_today'], stats['today'])}</code>\n"
            f"<b>الإجمالي:</b> {stats['total']}  ·  "
            f"<b>مكتومة:</b> {muted_count}\n"
            f"{DIVIDER}\n"
            f"<b>الاتصال:</b>\n{html.escape(self.app.connection_status_text())}\n"
            f"{DIVIDER}\n"
            f"<b>الجوال:</b>\n{html.escape(self.app.device_health_text())}\n"
            f"{DIVIDER}\n"
            f"<b>الحسابات:</b>\n{acc_block}"
        )

    def _build_summary_text(self) -> str:
        s = self.app.storage.get_daily_summary(hours=24)
        lines = [
            brand_header("ملخص آخر 24 ساعة"),
            DIVIDER,
            f"• <b>العملاء الملتقطون:</b> {s['count']}",
            f"• <b>تم التواصل معهم:</b> {s['handled']}  "
            f"<code>{progress_bar(s['handled'], s['count'])}</code>",
        ]
        if s["top_categories"]:
            cats = " · ".join(f"{html.escape(c)} ({n})" for c, n in s["top_categories"])
            lines.append(f"• <b>أكثر التصنيفات:</b> {cats}")
        if s["top_groups"]:
            lines.append(f"\n{DIVIDER}\n<b>أنشط المجموعات:</b>")
            for g, n in s["top_groups"]:
                lines.append(f"  • {html.escape(g)} ({n})")

        recent = self.app.storage.get_recent_alerts(limit=5)
        if recent:
            lines.append(f"\n{DIVIDER}\n<b>آخر 5 عملاء:</b>")
            for r in recent:
                mark = "✓" if r.get("handled") else "🆕"
                chat = html.escape((r.get("chat_title") or "مجموعة")[:26])
                cats = html.escape((r.get("categories") or "")[:22])
                link = r.get("message_link")
                if link:
                    lines.append(f'  {mark} <a href="{html.escape(link)}">{chat}</a> — {cats}')
                else:
                    lines.append(f"  {mark} {chat} — {cats}")
        else:
            lines.append("\nلا توجد تنبيهات مسجّلة في آخر 24 ساعة.")
        lines.append(f"\n<i>{format_yemen_time()} (توقيت اليمن)</i>")
        return "\n".join(lines)

    def _build_kw_hub(self) -> tuple[str, dict[str, Any]]:
        st = self.app.matcher.stats()
        strict = self.app.get_strictness()
        strict_label = STRICTNESS_LABELS.get(strict, strict)
        text = (
            f"{brand_header('الكلمات')}\n"
            f"{DIVIDER}\n"
            f"<b>حساسية الالتقاط الحالية:</b> {html.escape(strict_label)}\n\n"
            f"• <b>التصنيفات:</b> {st['categories']} ({st['keywords']} كلمة)\n"
            f"• <b>العبارات القوية:</b> {st['strong_phrases']} عبارة\n"
            f"• <b>سياق الضجيج (أسئلة عامة):</b> {st['noise_phrases']} عبارة\n"
            f"• <b>استبعاد إعلانات المنافسين:</b> {st['exclude_words']} عبارة\n"
            f"• <b>أمثلة مدرّبة:</b> {st.get('examples', 0)} مثال\n"
            f"{DIVIDER}\n"
            "اختر قسماً للتصفح أو التعديل. فهم الطلب قد يلتقط بدون كلمات؛ أوقفه من التحكم للتدريب بالكلمات فقط:"
        )
        rows: list[list[dict[str, str]]] = [
            [
                {"text": "حساسية الالتقاط", "callback_data": "strict_menu"},
                {"text": "تصفح التصنيفات", "callback_data": "kw_cats"},
            ],
            [
                {"text": "＋ إضافة كلمة", "callback_data": "add_kw"},
                {"text": "✕ حذف كلمة", "callback_data": "del_kw"},
            ],
            [
                {"text": "عبارات قوية", "callback_data": "list_strong"},
                {"text": "عبارات تُتجاهل", "callback_data": "list_noise"},
            ],
            [
                {"text": "استبعاد إعلانات", "callback_data": "list_ex"},
                {"text": "↻ إعادة تحميل", "callback_data": "reload_kw"},
            ],
            [
                {"text": "اختبار رسالة", "callback_data": "test_msg"},
                {"text": "‹ الرئيسية", "callback_data": "menu"},
            ],
            [{"text": "✕ حذف كل كلماتي", "callback_data": "clear_kw_ask"}],
        ]
        return text, {"inline_keyboard": rows}


    def _build_examples_view(self, matcher, prefix: str = "") -> tuple[str, dict[str, Any]]:
        examples = list(getattr(matcher, "examples", []))
        lines = [f"{brand_header('أمثلتي المدرّبة')}", DIVIDER]
        if examples:
            lines += [f"{i + 1}. {html.escape(e)}" for i, e in enumerate(examples)]
            lines.append("\nيفهم البوت الجمل المشابهة لها، حتى مع تحية أو كلمات زائدة.")
        else:
            lines.append("لا أمثلة بعد. علّم البوت جملة مثل: «ابي احد يحل واجبات».")
        rows = [
            [{"text": f"✕ حذف {i + 1}", "callback_data": f"{prefix}ex_del:{i}"}]
            for i in range(len(examples))
        ]
        rows.append([{"text": "علّم البوت مثالًا", "callback_data": f"{prefix}teach_ex"}])
        rows.append([{"text": "‹ رجوع", "callback_data": "c_kw" if prefix else "kw_hub"}])
        return "\n".join(lines), {"inline_keyboard": rows}

    def _build_strictness_view(self) -> tuple[str, dict[str, Any]]:
        cur = self.app.get_strictness()
        text = (
            "<b>ضبط حساسية الالتقاط</b>\n"
            f"{DIVIDER}\n"
            "• <b>صارم:</b> يلتقط فقط الطلبات الواضحة جداً (مثل: «مين يسويلي»، «بمقابل»، «احتاج احد يحل»). أقل إزعاج!\n"
            "• <b>متوازن (موصى به):</b> يلتقط الطلبات الحقيقية ويحجب الأسئلة العامة مثل «متى الاختبار» أو «ابي موقع الجامعة».\n"
            "• <b>شامل:</b> يلتقط طلبات أكثر بما فيها الكلمات العامة (قد تظهر بعض النتائج المحتملة)."
        )

        def btn(key: str, title: str) -> dict[str, str]:
            mark = "✓ " if cur == key else ""
            return {"text": f"{mark}{title}", "callback_data": f"set_strict:{key}"}

        markup = {
            "inline_keyboard": [
                [btn("strict", "صارم (أدق)")],
                [btn("balanced", "⚖️ متوازن (موصى به)")],
                [btn("broad", "🌐 شامل (أكثر)")],
                [{"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"}],
            ]
        }
        return text, markup

    def _build_kw_categories_view(self) -> tuple[str, dict[str, Any]]:
        lines = ["<b>اختر تصنيفاً لعرض كلماته وتعديلها:</b>\n"]
        rows: list[list[dict[str, str]]] = []
        row: list[dict[str, str]] = []
        for cat, words in self.app.matcher.categories.items():
            cb = _safe_cb("viewcat:", cat)
            if not cb:
                continue
            row.append({"text": f"{cat} ({len(words)})", "callback_data": cb})
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append(
            [
                {"text": "＋ إضافة كلمة", "callback_data": "add_kw"},
                {"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"},
            ]
        )
        return "\n".join(lines), {"inline_keyboard": rows}

    def _build_category_detail_view(self, category: str) -> tuple[str, dict[str, Any]]:
        words = self.app.matcher.categories.get(category, [])
        chips = " ".join(f"<code>{html.escape(w)}</code>" for w in words) if words else "—"
        text = (
            f"<b>تصنيف: {html.escape(category)}</b> ({len(words)} كلمة)\n"
            f"{DIVIDER}\n"
            f"{chips}"
        )
        rows: list[list[dict[str, str]]] = []
        add_cb = _safe_cb("kwcat:", category)
        top_row: list[dict[str, str]] = []
        if add_cb:
            top_row.append({"text": "＋ إضافة هنا", "callback_data": add_cb})
        top_row.append({"text": "✕ حذف كلمة", "callback_data": "del_kw"})
        rows.append(top_row)
        rows.append(
            [
                {"text": "التصنيفات", "callback_data": "kw_cats"},
                {"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"},
            ]
        )
        return text, {"inline_keyboard": rows}

    def _build_settings_markup(self) -> tuple[str, dict[str, Any]]:
        comp = self.app.matcher.ignore_competitor_ads
        chans = self.app.get_monitor_channels()
        daily = self.app.storage.get_bool_state("daily_summary", True)
        auto_upd = self.app.storage.get_bool_state("auto_update_enabled", True)
        min_len = self.app.get_min_message_length()
        dedup_h = self.app.get_dedup_hours()
        muted_cnt = len(self.app.storage.list_excluded_chats())
        strict_short = STRICTNESS_SHORT.get(self.app.get_strictness(), "متوازن")

        text = (
            f"{brand_header('التحكم')}\n"
            f"{DIVIDER}\n"
            f"• <b>حساسية الالتقاط:</b> {strict_short}\n"
            f"• <b>فلترة إعلانات المنافسين:</b> {'✓ مفعّلة' if comp else '✕ معطّلة'}\n"
            f"• <b>مراقبة القنوات:</b> {'✓ مفعّلة' if chans else '✕ مجموعات فقط'}\n"
            f"• <b>ملخص يومي (9م اليمن):</b> {'✓ مفعّل' if daily else '✕ معطّل'}\n"
            f"• <b>أقل طول للرسالة:</b> {min_len} حروف\n"
            f"• <b>منع التكرار:</b> خلال {dedup_h} ساعة\n"
            f"• <b>مجموعات مكتومة:</b> {muted_cnt}\n"
            f"• <b>التحديث التلقائي:</b> {'✓ مفعّل' if auto_upd else '✕ معطّل'}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "ملخص اليوم", "callback_data": "summary"},
                    {"text": "الكلمات", "callback_data": "kw_hub"},
                    {"text": "المجموعات", "callback_data": "groups"},
                ],
                [
                    {"text": f"حساسية الالتقاط: {strict_short}", "callback_data": "strict_menu"},
                    {
                        "text": f"المنافسين: {'✓' if comp else '✕'}",
                        "callback_data": "tog_comp",
                    },
                ],
                [
                    {
                        "text": f"القنوات: {'✓' if chans else '✕'}",
                        "callback_data": "tog_chans",
                    },
                    {
                        "text": f"ملخص يومي: {'✓' if daily else '✕'}",
                        "callback_data": "tog_daily",
                    },
                ],
                [
                    {"text": f"أقل طول: {min_len}", "callback_data": "cyc_len"},
                    {"text": f"التكرار: {dedup_h}س", "callback_data": "cyc_dedup"},
                ],
                [
                    {"text": "تعديل الرد السريع", "callback_data": "set_tpl"},
                    {"text": f"المكتومة ({muted_cnt})", "callback_data": "muted_list"},
                ],
                [
                    {"text": "الذكاء الاصطناعي", "callback_data": "smart"},
                    {"text": "المستبعدات", "callback_data": "fb_list"},
                ],
                [
                    {
                        "text": f"تحديث تلقائي: {'✓' if auto_upd else '✕'}",
                        "callback_data": "tog_autoupd",
                    },
                    {"text": "تنبيه تجريبي", "callback_data": "test_alert"},
                ],
                [
                    {"text": "‹ الرئيسية", "callback_data": "menu"},
                ],
            ]
        }
        return text, markup

    def _build_smart_view(self, owner_id: int = 0) -> tuple[str, dict[str, Any]]:
        opts = self.app.get_smart_options(owner_id)
        client = int(owner_id) != 0
        pre = "c_" if client else ""
        back = "c_menu" if client else "settings"
        sens_label = SENSITIVITY_LABELS.get(opts.sensitivity, opts.sensitivity)
        text = (
            f"{brand_header('الذكاء الاصطناعي')}\n"
            f"{DIVIDER}\n"
            "ذكاء محلي مجاني يفهم طلب الطالب السعودي وفئته، وروابط واتساب ودعوات تليجرام.\n\n"
            f"• <b>الذكاء المحلي:</b> {'✓ مفعّل' if opts.ai_enabled else '✕ معطّل'}\n"
            f"• <b>فهم الطلب:</b> {'✓ مفعّل' if opts.smart_enabled else '✕ معطّل'}\n"
            f"• <b>ذكاء خارجي:</b> {'✓ مفعّل' if opts.external_ai_enabled else '✕ معطّل'}"
            f"{'' if getattr(self.app.settings, 'has_external_ai', False) else ' (يحتاج مفتاحًا في .env)'}\n"
            f"• <b>روابط واتساب:</b> {'✓' if opts.whatsapp_links else '✕'}\n"
            f"• <b>روابط دعوة تليجرام:</b> {'✓' if opts.telegram_invite_links else '✕'}\n"
            f"• <b>الحساسية:</b> {html.escape(sens_label)}\n"
            f"{DIVIDER}\n"
            "إعداداتك هنا تخص حساباتك فقط."
        )
        def tog(label: str, on: bool, name: str) -> dict[str, str]:
            return {"text": f"{label}: {'✓' if on else '✕'}",
                    "callback_data": f"{pre}tog_{name}"}
        rows = [
            [tog("الذكاء المحلي", opts.ai_enabled, "ai"),
             tog("ذكاء خارجي", opts.external_ai_enabled, "extai")],
            [tog("فهم الطلب", opts.smart_enabled, "smart"),
             {"text": "علّم البوت مثالًا", "callback_data": f"{pre}teach_ex"}],
            [tog("روابط واتساب", opts.whatsapp_links, "wa"),
             tog("دعوة تليجرام", opts.telegram_invite_links, "tg")],
            [
                {"text": ("✓ " if opts.sensitivity == "conservative" else "") + "محافظة",
                 "callback_data": f"{pre}set_sens:conservative"},
                {"text": ("✓ " if opts.sensitivity == "balanced" else "") + "متوازنة",
                 "callback_data": f"{pre}set_sens:balanced"},
                {"text": ("✓ " if opts.sensitivity == "broad" else "") + "واسعة",
                 "callback_data": f"{pre}set_sens:broad"},
            ],
            [{"text": "اختبار رسالة", "callback_data": "c_test" if client else "test_msg"},
             {"text": "‹ رجوع", "callback_data": back}],
        ]
        return text, {"inline_keyboard": rows}

    def _build_accounts_view(self) -> tuple[str, dict[str, Any]]:
        lines = [
            brand_header("حسابات المراقبة"),
            DIVIDER,
        ]
        rows: list[list[dict[str, str]]] = []

        # Primary account first
        primary = self.app.accounts.get("primary")
        if primary is not None:
            connected = primary.client.is_connected()
            badge = "●" if connected else "○"
            uname = f"@{primary.username}" if primary.username else "بدون معرف"
            lines.append(
                f"{badge} <b>{html.escape(primary.label)}</b> <i>(أساسي)</i>\n"
                f"   {html.escape(primary.display_name)} · {html.escape(uname)}\n"
                f"   فحص: <b>{primary.messages_scanned}</b> · عملاء: <b>{primary.alerts_caught}</b>"
            )

        # Every secondary account stored in SQLite (active, paused, or disconnected)
        saved_rows = self.app.storage.list_accounts_for_owner(0)
        for row_data in saved_rows:
            db_id = int(row_data["id"])
            key = f"sec_{db_id}"
            acc = self.app.accounts.get(key)
            enabled = bool(row_data.get("enabled", 1))
            connected = bool(acc and acc.client.is_connected())

            if not enabled:
                badge, state_lbl = "❚❚", "موقوف"
            elif connected:
                badge, state_lbl = "●", "متصل"
            else:
                badge, state_lbl = "○", "غير متصل"

            uname = f"@{row_data['username']}" if row_data.get("username") else "بدون معرف"
            scanned = acc.messages_scanned if acc else 0
            caught = acc.alerts_caught if acc else 0
            lines.append(
                f"\n{badge} <b>{html.escape(row_data['label'])}</b> <i>({state_lbl})</i>\n"
                f"   {html.escape(row_data.get('display_name') or '-')} · {html.escape(uname)}\n"
                f"   فحص: <b>{scanned}</b> · عملاء: <b>{caught}</b>"
            )

            toggle_btn = (
                {"text": f"❚❚ إيقاف", "callback_data": f"acc_off:{db_id}"}
                if enabled
                else {"text": f"▶ تشغيل", "callback_data": f"acc_on:{db_id}"}
            )
            rows.append(
                [
                    toggle_btn,
                    {"text": f"✕ حذف #{db_id}", "callback_data": f"rm_ask:{db_id}"},
                ]
            )

        lines.append(
            f"\n{DIVIDER}\n"
            "💡 <i>أضف أي حساب إضافي بإدخال رقم الهاتف + كود التحقق الذي يرسله تليجرام مرة واحدة فقط "
            "(بدون API_ID أو API_HASH) — ويعمل تلقائياً مع كافة الحسابات مع منع التكرار.</i>"
        )
        rows.append([{"text": "＋ إضافة حساب جديد (بالرقم)", "callback_data": "acc_add"}])
        rows.append(
            [
                {"text": "↻ تحديث وإعادة ربط", "callback_data": "acc_refresh"},
                {"text": "‹ الرئيسية", "callback_data": "menu"},
            ]
        )
        return "\n".join(lines), {"inline_keyboard": rows}


    # --- Client subscriptions ---
    def _client_status_line(self, client_id: int) -> str:
        storage = self.app.storage
        expires = storage.subscription_expires_at(client_id)
        if storage.is_subscription_active(client_id):
            return f"● <b>اشتراكك مفعّل</b> حتى <b>{format_yemen_time(expires)}</b> <i>(اليمن)</i>"
        if expires:
            return f"<b>اشتراكك منتهٍ أو موقوف</b> · كان حتى {format_yemen_time(expires)}"
        return "○ <b>اشتراكك غير مفعّل بعد</b> · اربط حسابك ثم تواصل مع المشغّل للتفعيل"

    def _build_client_home(self, client_id: int) -> tuple[str, dict[str, Any]]:
        accounts = self.app.storage.list_accounts_for_owner(client_id)
        stats = self.app.storage.get_stats(client_id)
        paused = self.app.is_paused_for(client_id)
        text = (
            f"{brand_header('حسابك الخاص')}\n"
            f"{self._client_status_line(client_id)}\n"
            f"<b>حساباتك المربوطة</b>   {len(accounts)}\n"
            f"<b>تنبيهات اليوم</b>   {stats['today']}   ·   <b>الإجمالي</b>   {stats['total']}\n"
            f"{'❚❚ المراقبة موقوفة منك مؤقتًا' if paused else '● المراقبة تعمل لحسابك'}\n"
            f"{brand_footer()}\n"
            "<i>تنبيهاتك تصلك هنا فقط، ولا ترى بيانات أي عميل آخر.</i>"
        )
        markup = {"inline_keyboard": [
            [{"text": "ربط حسابي", "callback_data": "c_link"},
             {"text": "حساباتي", "callback_data": "c_accounts"}],
            [{"text": "كلماتي", "callback_data": "c_kw"},
             {"text": "اختبار رسالة", "callback_data": "c_test"}],
            [{"text": "الذكاء الاصطناعي", "callback_data": "c_smart"},
             {"text": "المستبعدات", "callback_data": "c_fb_list"}],
            [{"text": "▶ استئناف" if paused else "❚❚ إيقاف مؤقت",
              "callback_data": "c_resume" if paused else "c_pause"},
             {"text": "حالتي", "callback_data": "c_menu"}],
        ]}
        return text, markup

    def _build_client_accounts(self, client_id: int) -> tuple[str, dict[str, Any]]:
        rows = self.app.storage.list_accounts_for_owner(client_id)
        lines = [brand_header("حساباتك المربوطة"), self._client_status_line(client_id)]
        buttons: list[list[dict[str, str]]] = []
        if not rows:
            lines.append("\nلا يوجد حساب مربوط بعد. اضغط «ربط حسابي».")
        for row in rows:
            acc = self.app.accounts.get(f"sec_{int(row['id'])}")
            connected = bool(acc and acc.client.is_connected())
            enabled = bool(row.get("enabled", 1))
            badge = "●" if connected and enabled else ("❚❚" if not enabled else "○")
            lines.append(
                f"\n{badge} <b>{html.escape(row['label'])}</b>\n"
                f"   {html.escape(row.get('display_name') or '-')} · "
                f"@{html.escape(row.get('username') or '-')}"
            )
            buttons.append([
                {"text": "❚❚ إيقاف" if enabled else "▶ تشغيل",
                 "callback_data": f"c_acc_{'off' if enabled else 'on'}:{int(row['id'])}"},
                {"text": "✕ حذف الربط", "callback_data": f"c_rm_ask:{int(row['id'])}"},
            ])
        buttons.append([{"text": "ربط حساب", "callback_data": "c_link"},
                        {"text": "‹ الرئيسية", "callback_data": "c_menu"}])
        return "\n".join(lines), {"inline_keyboard": buttons}

    def _build_clients_view(self) -> tuple[str, dict[str, Any]]:
        clients = self.app.storage.list_clients()
        lines = [brand_header("العملاء والاشتراكات")]
        rows: list[list[dict[str, str]]] = []
        if not clients:
            lines.append("لا يوجد عملاء بعد. أعطِ العميل رابط هذا البوت ليضغط Start ويربط حسابه، ثم فعّله من هنا.")
        for client in clients[:30]:
            cid = int(client["telegram_user_id"])
            accounts = self.app.storage.list_accounts_for_owner(cid)
            active = self.app.storage.is_subscription_active(cid)
            expires = self.app.storage.subscription_expires_at(cid)
            name = html.escape(client.get("display_name") or "عميل")
            uname = f"@{html.escape(client['username'])}" if client.get("username") else "بدون معرف"
            state = f"● حتى {format_yemen_time(expires)}" if active else "غير مفعّل/منتهٍ"
            lines.append(
                f"\n<b>{name}</b> · {uname}\n"
                f"   ID: <code>{cid}</code> · حسابات: {len(accounts)} · {state}"
            )
            rows.append([
                {"text": "✓ تفعيل/تجديد 30 يوم", "callback_data": f"sub_act:{cid}:30"},
                {"text": "مدة أخرى", "callback_data": f"sub_days:{cid}"},
            ])
            rows.append([
                {"text": "❚❚ إيقاف", "callback_data": f"sub_stop:{cid}"},
                {"text": "✕ حذف الربط", "callback_data": f"sub_del_ask:{cid}"},
            ])
        rows.append([{"text": "‹ الرئيسية", "callback_data": "menu"}])
        return "\n".join(lines)[:3900], {"inline_keyboard": rows}

    async def _activate_client_and_notify(self, client_id: int, days: int) -> datetime:
        expires = self.app.storage.activate_client(client_id, days)
        # Reconnect saved sessions immediately; supervisor also retries.
        try:
            await self.app.reconnect_all_accounts()
        except Exception:
            logger.exception("تعذر إعادة ربط حسابات العميل بعد التفعيل")
        await self.send_to(
            client_id,
            f"{brand_header('اشتراكك مفعّل')}\n"
            f"<b>المدة</b>   {days} يومًا\n"
            f"<b>ينتهي في</b>   <b>{format_yemen_time(expires)}</b> <i>(اليمن)</i>\n"
            "إذا كان حسابك مربوطًا فالمراقبة تعمل الآن، وتنبيهاتك تصلك هنا فقط.",
            reply_markup=self._build_client_home(client_id)[1],
        )
        return expires

    async def _stop_client_and_notify(self, client_id: int) -> None:
        self.app.storage.stop_client(client_id)
        for row in self.app.storage.list_accounts_for_owner(client_id):
            acc = self.app.accounts.get(f"sec_{int(row['id'])}")
            if acc is not None and acc.client.is_connected():
                try:
                    await acc.client.disconnect()
                except Exception:
                    pass
        await self.send_to(
            client_id,
            f"{brand_header('اشتراكك موقوف')}\nتوقفت المراقبة، وجلستك محفوظة معطّلة للتجديد السريع أو حذف الربط من القائمة.",
        )

    async def _delete_client_links(self, client_id: int) -> int:
        count = 0
        for row in self.app.storage.list_accounts_for_owner(client_id):
            if await self.app.remove_secondary_account(int(row["id"])):
                count += 1
        return count


    def _build_feedback_view(self, owner_id: int, prefix: str = "") -> tuple[str, dict[str, Any]]:
        rows = self.app.storage.list_feedback(owner_id, "negative", limit=20)
        lines = [brand_header("المستبعدات"), "لن تصلك هذه الرسائل ولا المشابهة لها بدرجة عالية."]
        buttons: list[list[dict[str, str]]] = []
        if not rows:
            lines.append("\nلا يوجد استبعاد نهائي بعد.")
        for i, row in enumerate(rows, 1):
            lines.append(f"\n{i}. {html.escape(str(row['message_text'])[:180])}")
            buttons.append([{"text": f"حذف الاستبعاد {i}", "callback_data": f"{prefix}fb_del:{int(row['id'])}"}])
        buttons.append([{"text": "‹ رجوع", "callback_data": "c_menu" if prefix else "settings"}])
        return "\n".join(lines), {"inline_keyboard": buttons}

    async def _apply_feedback(self, cb: dict[str, Any], owner_id: int, data: str, msg_id: int | None, chat_id: str | int | None = None) -> bool:
        if not data.startswith(("fb_pos:", "fb_neg:", "fb_undo:")):
            return False
        cb_id = cb.get("id", "")
        parts = data.split(":")
        if len(parts) != 3:
            await self.answer_cb(cb_id, "زر غير صالح", show_alert=True); return True
        alert_id, alert_chat_id = int(parts[1]), int(parts[2])
        row = self.app.storage.get_alert(alert_id)
        if not row or int(row.get("owner_telegram_id") or 0) != int(owner_id):
            await self.answer_cb(cb_id, "هذا التنبيه ليس لك", show_alert=True); return True
        if parts[0] == "fb_undo":
            self.app.storage.delete_feedback_for_alert(owner_id, alert_id)
            feedback, note = "", "تم التراجع، ستعود الرسائل المشابهة."
        else:
            feedback = "positive" if parts[0] == "fb_pos" else "negative"
            self.app.storage.add_feedback(owner_id, alert_id, feedback, str(row.get("message_text") or ""))
            note = ("تم، سيركز البوت على المشابه لها ويجلب منه أكثر." if feedback == "positive"
                    else "تم الاستبعاد النهائي، لن تصلك هي ولا المشابهة لها بدرجة عالية.")
        msg = cb.get("message") or {}
        old_rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
        msg_link = next((b.get("url") for r in old_rows for b in r if "فتح" in b.get("text", "") and b.get("url")), None)
        markup = build_alert_markup(alert_id=alert_id, chat_id=alert_chat_id, message_link=msg_link,
                                    sender_username=row.get("sender_username") or None,
                                    sender_id=row.get("sender_id"), handled=bool(row.get("handled")), feedback=feedback)
        if owner_id:
            markup["inline_keyboard"][-1][-1] = {"text": "القائمة", "callback_data": "c_menu"}
        if msg_id:
            await self.edit_reply_markup(msg_id, markup, chat_id=chat_id)
        await self.answer_cb(cb_id, note, show_alert=True)
        return True

    # --- Callback handlers ---
    async def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = cb.get("id", "")
        msg = cb.get("message") or {}
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        from_id = str((cb.get("from") or {}).get("id", ""))
        data = cb.get("data", "")
        msg_id = msg.get("message_id")
        if not self._is_owner(chat_id, from_id):
            # Private chats only: chat id must equal the pressing user id.
            if not chat_id.isdigit() or chat_id != from_id:
                await self.answer_cb(cb_id, "غير متاح هنا", show_alert=True)
                return
            await self._handle_client_callback(cb, int(chat_id), data, msg_id)
            return

        # Alert-attached buttons
        if await self._apply_feedback(cb, 0, data, msg_id):
            return
        if data == "fb_list" or data.startswith("fb_del:"):
            await self.answer_cb(cb_id)
            if data.startswith("fb_del:"):
                self.app.storage.delete_feedback(0, int(data.split(":", 1)[1]))
            text, markup = self._build_feedback_view(0)
            await self._nav(msg_id, text, markup)
            return
        if data.startswith("done:") or data.startswith("undone:"):
            parts = data.split(":")
            if len(parts) == 3:
                is_done = parts[0] == "done"
                alert_id = int(parts[1])
                alert_row = self.app.storage.get_alert(alert_id)
                if not alert_row or int(alert_row.get("owner_telegram_id") or 0) != 0:
                    await self.answer_cb(cb_id, "هذا التنبيه ليس لك", show_alert=True)
                    return
                alert_chat_id = int(parts[2])
                self.app.storage.mark_alert_handled(alert_id, is_done)
                old_rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
                msg_link = None
                sender_uname = None
                for r in old_rows:
                    for b in r:
                        u = b.get("url", "")
                        if "مراسلة" in b.get("text", "") and u.startswith("https://t.me/"):
                            sender_uname = u.rsplit("/", 1)[-1]
                        elif "فتح" in b.get("text", "") and u:
                            msg_link = u
                new_markup = build_alert_markup(
                    alert_id=alert_id,
                    chat_id=alert_chat_id,
                    message_link=msg_link,
                    sender_username=sender_uname,
                    handled=is_done,
                )
                if msg_id:
                    await self.edit_reply_markup(msg_id, new_markup)
                await self.answer_cb(cb_id, "تم التحديث ✓" if is_done else "تمت إعادة التحديد")
            return

        if data.startswith("mute:"):
            target_chat_id = int(data.split(":", 1)[1])
            real_title = self.app.storage.get_latest_chat_title(target_chat_id)
            self.app.storage.add_excluded_chat(
                target_chat_id,
                title=real_title or f"مجموعة {target_chat_id}",
                owner_telegram_id=0,
            )
            await self.answer_cb(cb_id, "تم كتم المجموعة ولن تصلك تنبيهاتها.", show_alert=True)
            return

        if data.startswith("tpl:"):
            tpl = self.app.storage.get_state("reply_template", DEFAULT_REPLY_TEMPLATE)
            await self.answer_cb(cb_id)
            await self.send(
                "<b>اضغط على النص لنسخه ثم أرسله للعميل يدوياً:</b>\n\n"
                f"<code>{html.escape(tpl)}</code>"
            )
            return

        # Menu navigation
        if data == "cancel":
            await self.answer_cb(cb_id, "تم الإلغاء")
            await self._clear_pending(remove_temp_session=True)
            text, markup = self._build_home_view()
            await self._nav(msg_id, text, markup)
            return

        if data == "menu":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            text, markup = self._build_home_view()
            # If tapped from an alert card (has URL links / done button), send a fresh menu message
            old_rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
            is_alert_card = any(
                b.get("callback_data", "").startswith(("done:", "undone:", "mute:", "tpl:"))
                for r in old_rows
                for b in r
            )
            if is_alert_card:
                await self.send(text, reply_markup=markup)
            else:
                await self._nav(msg_id, text, markup)
            return

        if data == "status":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                self._build_status_text(),
                {
                    "inline_keyboard": [
                        [
                            {"text": "↻ تحديث", "callback_data": "status"},
                            {"text": "ملخص اليوم", "callback_data": "summary"},
                        ],
                        [{"text": "‹ الرئيسية", "callback_data": "menu"}],
                    ]
                },
            )
        elif data == "summary":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                self._build_summary_text(),
                {
                    "inline_keyboard": [
                        [
                            {"text": "↻ تحديث", "callback_data": "summary"},
                            {"text": "‹ الرئيسية", "callback_data": "menu"},
                        ]
                    ]
                },
            )
        elif data in {"kw_hub", "keywords"}:
            await self.answer_cb(cb_id)
            text, markup = self._build_kw_hub()
            await self._nav(msg_id, text, markup)
        elif data == "strict_menu":
            await self.answer_cb(cb_id)
            text, markup = self._build_strictness_view()
            await self._nav(msg_id, text, markup)
        elif data.startswith("set_strict:"):
            mode = data.split(":", 1)[1]
            if self.app.set_strictness(mode):
                await self.answer_cb(cb_id, f"تم الضبط: {STRICTNESS_SHORT.get(mode, mode)} ✓")
            else:
                await self.answer_cb(cb_id, "وضع غير صالح")
            text, markup = self._build_strictness_view()
            await self._nav(msg_id, text, markup)
        elif data == "kw_cats":
            await self.answer_cb(cb_id)
            text, markup = self._build_kw_categories_view()
            await self._nav(msg_id, text, markup)
        elif data.startswith("viewcat:"):
            cat = data.split(":", 1)[1]
            await self.answer_cb(cb_id)
            text, markup = self._build_category_detail_view(cat)
            await self._nav(msg_id, text, markup)
        elif data == "list_strong":
            await self.answer_cb(cb_id)
            items = self.app.matcher.strong_phrases
            body = " • ".join(f"<code>{html.escape(x)}</code>" for x in items[:40]) or "—"
            extra = f"\n<i>(+{len(items) - 40} عبارة أخرى في keywords.json)</i>" if len(items) > 40 else ""
            await self._nav(
                msg_id,
                f"<b>العبارات القوية ({len(items)})</b>\n{DIVIDER}\n{body}{extra}",
                {
                    "inline_keyboard": [
                        [
                            {"text": "＋ إضافة عبارة", "callback_data": "add_strong"},
                            {"text": "✕ حذف عبارة", "callback_data": "del_strong"},
                        ],
                        [{"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"}],
                    ]
                },
            )
        elif data == "list_noise":
            await self.answer_cb(cb_id)
            items = self.app.matcher.noise_phrases
            body = " • ".join(f"<code>{html.escape(x)}</code>" for x in items[:40]) or "—"
            extra = f"\n<i>(+{len(items) - 40} عبارة أخرى في keywords.json)</i>" if len(items) > 40 else ""
            await self._nav(
                msg_id,
                f"<b>عبارات تُتجاهل ({len(items)})</b>\n{DIVIDER}\n{body}{extra}",
                {
                    "inline_keyboard": [
                        [
                            {"text": "＋ إضافة عبارة", "callback_data": "add_noise"},
                            {"text": "✕ حذف عبارة", "callback_data": "del_noise"},
                        ],
                        [{"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"}],
                    ]
                },
            )
        elif data == "list_ex":
            await self.answer_cb(cb_id)
            items = self.app.matcher.exclude_words
            body = " • ".join(f"<code>{html.escape(x)}</code>" for x in items[:40]) or "—"
            extra = f"\n<i>(+{len(items) - 40} عبارة أخرى في keywords.json)</i>" if len(items) > 40 else ""
            await self._nav(
                msg_id,
                f"<b>عبارات استبعاد إعلانات المنافسين ({len(items)})</b>\n{DIVIDER}\n{body}{extra}",
                {
                    "inline_keyboard": [
                        [
                            {"text": "＋ إضافة استبعاد", "callback_data": "add_ex"},
                            {"text": "✕ حذف استبعاد", "callback_data": "del_ex"},
                        ],
                        [{"text": "‹ إدارة الكلمات", "callback_data": "kw_hub"}],
                    ]
                },
            )
        elif data == "teach_ex":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="teach_ex")
            await self.send(
                "أرسل جملة مثال ليتعلمها البوت، مثل:\n<code>ابي احد يحل واجبات</code>\n"
                "سيفهم المشابه لها: «احتاج احد يحل واجب»، «ابي احد يسوي واجب»…",
                reply_markup=cancel_markup("kw_hub"),
            )
        elif data == "list_examples":
            await self.answer_cb(cb_id)
            text, markup = self._build_examples_view(self.app.matcher)
            await self._nav(msg_id, text, markup)
        elif data.startswith("ex_del:"):
            removed = self.app.matcher.remove_example(int(data.split(":", 1)[1]))
            await self.answer_cb(cb_id, "تم حذف المثال ✕" if removed else "غير موجود")
            text, markup = self._build_examples_view(self.app.matcher)
            await self._nav(msg_id, text, markup)
        elif data == "clear_kw_ask":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                "✕ <b>حذف كل كلماتك؟</b>\n\nسيُحذف كل ما درّبته من كلمات وعبارات واستبعادات، وتبقى الحسابات والاشتراكات والتحكم كما هي.",
                {"inline_keyboard": [
                    [{"text": "✕ نعم، احذف الكل", "callback_data": "clear_kw"}],
                    [{"text": "‹ إلغاء", "callback_data": "kw_hub"}],
                ]},
            )
        elif data == "clear_kw":
            removed = self.app.matcher.clear_all_keywords()
            await self.answer_cb(cb_id, f"تم حذف {removed} كلمة/عبارة ✓")
            text, markup = self._build_kw_hub()
            await self._nav(msg_id, text, markup)
        elif data == "groups":
            await self.answer_cb(cb_id, "جارٍ جلب المجموعات...")
            await self._send_groups()
        elif data == "add_kw":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            cats = list(self.app.matcher.categories.keys())
            cat_rows: list[list[dict[str, str]]] = []
            row: list[dict[str, str]] = []
            for c in cats[:12]:
                cb_data = _safe_cb("kwcat:", c)
                if not cb_data:
                    continue
                row.append({"text": c, "callback_data": cb_data})
                if len(row) == 2:
                    cat_rows.append(row)
                    row = []
            if row:
                cat_rows.append(row)
            cat_rows.append([{"text": "✕ إلغاء", "callback_data": "cancel"}])
            self._pending = PendingFlow(step="add_kw", data={"category": "مخصصة"})
            await self.send(
                "＋ <b>إضافة كلمة مفتاحية جديدة</b>\n\n"
                "اختر تصنيفاً من الأزرار أو أرسل الكلمة مباشرة (ستُضاف إلى «مخصصة»)،\n"
                "أو بصيغة: <code>التصنيف: الكلمة</code>",
                reply_markup={"inline_keyboard": cat_rows},
            )
        elif data.startswith("kwcat:"):
            await self.answer_cb(cb_id)
            cat = data.split(":", 1)[1]
            self._pending = PendingFlow(step="add_kw", data={"category": cat})
            await self.send(
                f"أرسل الكلمة المراد إضافتها إلى تصنيف <b>{html.escape(cat)}</b>:",
                reply_markup=cancel_markup(),
            )
        elif data == "del_kw":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="del_kw")
            await self.send("✕ أرسل الكلمة التي تريد حذفها:", reply_markup=cancel_markup())
        elif data == "add_ex":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="add_ex")
            await self.send(
                "أرسل العبارة الإعلانية التي تريد استبعادها (لإعلانات المنافسين):",
                reply_markup=cancel_markup(),
            )
        elif data == "del_ex":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="del_ex")
            await self.send("✕ أرسل عبارة الاستبعاد التي تريد حذفها:", reply_markup=cancel_markup())
        elif data == "add_strong":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="add_strong")
            await self.send(
                "أرسل العبارة القوية (مثل: <code>مين يصمملي بوستر</code>):",
                reply_markup=cancel_markup(),
            )
        elif data == "del_strong":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="del_strong")
            await self.send("✕ أرسل العبارة القوية التي تريد حذفها:", reply_markup=cancel_markup())
        elif data == "add_noise":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="add_noise")
            await self.send(
                "أرسل عبارة تريد تجاهلها لحجبها (مثل: <code>متى تسليم الدرجات</code>):",
                reply_markup=cancel_markup(),
            )
        elif data == "del_noise":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="del_noise")
            await self.send("✕ أرسل عبارة تُتجاهل التي تريد حذفها:", reply_markup=cancel_markup())
        elif data == "test_msg":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="test_msg")
            await self.send(
                "<b>اختبار رسالة</b>\n\n"
                "أرسل نص الرسالة هنا وسأقول لك: تُقبل أو تُرفض وليش.\n"
                "ملاحظة: إذا كتبت في مجموعة من حسابك المربوط نفسه فلن يصلك تنبيه، لأن رسائلك أنت تُتجاهل. جرّب من حساب ثانٍ أو من هنا.",
                reply_markup=cancel_markup(),
            )
        elif data == "set_tpl":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="set_tpl")
            current = self.app.storage.get_state("reply_template", DEFAULT_REPLY_TEMPLATE)
            await self.send(
                "<b>تعديل نص الرد السريع</b>\n\n"
                f"النص الحالي:\n<code>{html.escape(current)}</code>\n\n"
                "أرسل النص الجديد الآن:",
                reply_markup=cancel_markup(),
            )
        elif data == "pause_menu":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                "❚❚ <b>اختر مدة الإيقاف المؤقت:</b>\n\n"
                "<i>سيستأنف البوت تلقائياً بعد انتهاء المدة المحددة.</i>",
                {
                    "inline_keyboard": [
                        [
                            {"text": "❚❚ ساعة", "callback_data": "pause:1"},
                            {"text": "❚❚ 3 ساعات", "callback_data": "pause:3"},
                        ],
                        [
                            {"text": "❚❚ 8 ساعات", "callback_data": "pause:8"},
                            {"text": "❚❚ إيقاف مفتوح", "callback_data": "pause:0"},
                        ],
                        [{"text": "‹ إلغاء", "callback_data": "menu"}],
                    ]
                },
            )
        elif data.startswith("pause:"):
            hours = int(data.split(":", 1)[1])
            if hours > 0:
                until = datetime.now(timezone.utc) + timedelta(hours=hours)
                self.app.storage.set_pause_until(until)
                await self.answer_cb(cb_id, f"تم الإيقاف {hours} ساعة ❚❚")
                await self._nav(
                    msg_id,
                    f"❚❚ تم إيقاف المراقبة لمدة <b>{hours} ساعة</b>.\n"
                    f"سيستأنف تلقائياً عند: <b>{format_yemen_time(until)}</b>",
                    self._menu_markup(),
                )
            else:
                self.app.storage.set_paused(True)
                await self.answer_cb(cb_id, "تم الإيقاف المؤقت ❚❚")
                await self._nav(
                    msg_id,
                    "❚❚ تم إيقاف المراقبة مؤقتاً حتى تضغط «استئناف».",
                    self._menu_markup(),
                )
        elif data == "resume":
            self.app.storage.set_paused(False)
            await self.answer_cb(cb_id, "تم الاستئناف ●")
            text, markup = self._build_home_view()
            await self._nav(msg_id, text, markup)
        elif data == "settings":
            await self.answer_cb(cb_id)
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "smart":
            await self.answer_cb(cb_id)
            text, markup = self._build_smart_view(0)
            await self._nav(msg_id, text, markup)
        elif data in {"tog_smart", "tog_wa", "tog_tg", "tog_reason", "tog_ai", "tog_extai"} or data.startswith("set_sens:"):
            opts = self.app.get_smart_options(0)
            mapping = {
                "tog_smart": ("smart_enabled", not opts.smart_enabled),
                "tog_wa": ("whatsapp_links", not opts.whatsapp_links),
                "tog_tg": ("telegram_invite_links", not opts.telegram_invite_links),
                "tog_reason": ("show_match_reason", not opts.show_reason),
                "tog_ai": ("ai_enabled", not opts.ai_enabled),
                "tog_extai": ("external_ai_enabled", not opts.external_ai_enabled),
            }
            if data.startswith("set_sens:"):
                self.app.set_smart_option(0, "smart_sensitivity", data.split(":", 1)[1])
            else:
                name, value = mapping[data]
                self.app.set_smart_option(0, name, value)
            await self.answer_cb(cb_id, "تم الحفظ ✓")
            text, markup = self._build_smart_view(0)
            await self._nav(msg_id, text, markup)
        elif data == "tog_comp":
            new_val = not self.app.matcher.ignore_competitor_ads
            self.app.matcher.ignore_competitor_ads = new_val
            self.app.storage.set_bool_state("ignore_competitor_ads", new_val)
            await self.answer_cb(cb_id, "مفعّلة ✓" if new_val else "معطّلة ✕")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "tog_chans":
            new_val = not self.app.get_monitor_channels()
            self.app.storage.set_bool_state("monitor_channels", new_val)
            await self.answer_cb(cb_id, "مفعّلة ✓" if new_val else "مجموعات فقط")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "tog_daily":
            new_val = not self.app.storage.get_bool_state("daily_summary", True)
            self.app.storage.set_bool_state("daily_summary", new_val)
            await self.answer_cb(cb_id, "مفعّل ✓" if new_val else "معطّل ✕")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "tog_autoupd":
            new_val = not self.app.storage.get_bool_state("auto_update_enabled", True)
            self.app.storage.set_bool_state("auto_update_enabled", new_val)
            await self.answer_cb(cb_id, "مفعّل ✓" if new_val else "معطّل ✕")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "cyc_len":
            choices = [5, 10, 15, 20]
            cur = self.app.get_min_message_length()
            nxt = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else 10
            self.app.storage.set_state("min_message_length", str(nxt))
            await self.answer_cb(cb_id, f"أقل طول: {nxt} حروف")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "cyc_dedup":
            choices = [6, 12, 24, 48]
            cur = self.app.get_dedup_hours()
            nxt = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else 24
            self.app.storage.set_state("dedup_hours", str(nxt))
            await self.answer_cb(cb_id, f"منع التكرار: {nxt} ساعة")
            text, markup = self._build_settings_markup()
            await self._nav(msg_id, text, markup)
        elif data == "muted_list":
            await self.answer_cb(cb_id)
            muted = self.app.storage.list_excluded_chats()
            if not muted:
                await self._nav(
                    msg_id,
                    "لا توجد مجموعات مكتومة من الأزرار.",
                    back_menu_markup("settings", "‹ التحكم"),
                )
                return
            rows = [
                [
                    {
                        "text": f"🔊 إلغاء كتم: {m['title'][:26] or m['chat_id']}",
                        "callback_data": f"unmute:{m['chat_id']}",
                    }
                ]
                for m in muted[:20]
            ]
            rows.append([{"text": "‹ التحكم", "callback_data": "settings"}])
            await self._nav(
                msg_id,
                "<b>المجموعات المتجاهلة:</b>\nاضغط على أي مجموعة لإعادة مراقبتها:",
                {"inline_keyboard": rows},
            )
        elif data.startswith("unmute:"):
            cid = int(data.split(":", 1)[1])
            self.app.storage.remove_excluded_chat(cid)
            await self.answer_cb(cb_id, "تمت إعادة التفعيل 🔊")
            muted = self.app.storage.list_excluded_chats()
            if not muted:
                await self._nav(
                    msg_id,
                    "🔊 تمت إعادة تفعيل المجموعة! لا توجد مجموعات مكتومة الآن.",
                    back_menu_markup("settings", "‹ التحكم"),
                )
            else:
                rows = [
                    [
                        {
                            "text": f"🔊 إلغاء كتم: {m['title'][:26] or m['chat_id']}",
                            "callback_data": f"unmute:{m['chat_id']}",
                        }
                    ]
                    for m in muted[:20]
                ]
                rows.append([{"text": "‹ التحكم", "callback_data": "settings"}])
                await self._nav(
                    msg_id,
                    "<b>المجموعات المتجاهلة:</b>",
                    {"inline_keyboard": rows},
                )
        elif data == "reload_kw":
            self.app.matcher.load()
            saved = self.app.storage.get_state("filter_strictness", "").strip().lower()
            if saved in VALID_STRICTNESS:
                self.app.matcher.set_strictness(saved)
            await self.answer_cb(cb_id, "تم التحديث ↻")
            text, markup = self._build_kw_hub()
            await self._nav(msg_id, text, markup)
        elif data == "test_alert":
            ok = await self.app.notifier.send_bot_message(
                "<b>✅ اختبار وصول ناجح</b>\nوصلتك هذه الرسالة هنا في بوت التنبيهات، لا في الرسائل المحفوظة.",
                reply_markup=back_menu_markup("settings", "‹ التحكم"),
                chat_id=self.owner_chat_id,
            )
            await self.answer_cb(
                cb_id,
                "وصل الاختبار للبوت ✅" if ok else "فشل الإرسال للبوت",
                show_alert=not ok,
            )
        elif data == "accounts":
            await self.answer_cb(cb_id)
            text, markup = self._build_accounts_view()
            await self._nav(msg_id, text, markup)
        elif data == "acc_refresh":
            await self.answer_cb(cb_id, "جارٍ فحص الحسابات...")
            reconn, warns = await self.app.reconnect_all_accounts()
            text, markup = self._build_accounts_view()
            extra = ""
            if reconn:
                extra += f"\n\n✓ تمت إعادة ربط {reconn} حساب بنجاح."
            if warns:
                extra += "\n\n" + "\n".join(html.escape(w) for w in warns[:4])
            await self._nav(msg_id, text + extra, markup)
        elif data.startswith("acc_off:"):
            acc_id = int(data.split(":", 1)[1])
            row = self.app.storage.get_account(acc_id)
            if not row or int(row.get("owner_telegram_id") or 0) != 0:
                await self.answer_cb(cb_id, "هذا حساب عميل", show_alert=True); return
            self.app.set_secondary_account_enabled(acc_id, False)
            await self.answer_cb(cb_id, "تم إيقاف مراقبة الحساب ❚❚")
            text, markup = self._build_accounts_view()
            await self._nav(msg_id, text, markup)
        elif data.startswith("acc_on:"):
            acc_id = int(data.split(":", 1)[1])
            row = self.app.storage.get_account(acc_id)
            if not row or int(row.get("owner_telegram_id") or 0) != 0:
                await self.answer_cb(cb_id, "هذا حساب عميل", show_alert=True); return
            self.app.set_secondary_account_enabled(acc_id, True)
            await self.answer_cb(cb_id, "تم تشغيل مراقبة الحساب ▶")
            # Reconnect immediately instead of waiting for the supervisor.
            await self.app.reconnect_all_accounts()
            text, markup = self._build_accounts_view()
            await self._nav(msg_id, text, markup)
        elif data == "acc_add":
            await self.answer_cb(cb_id)
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="acc_phone")
            await self.send(
                "<b>إضافة حساب تليجرام جديد للمراقبة</b>\n"
                f"{DIVIDER}\n"
                "أرسل <b>رقم الهاتف</b> مع رمز الدولة مثل:\n"
                "<code>+9677XXXXXXXX</code> أو <code>+9665XXXXXXXX</code>\n\n"
                "🔒 <i>سيطلب تليجرام رمز التحقق مرة واحدة فقط (وكلمة 2FA إن وُجدت)، "
                "وتُحذف رسائل الرمز وكلمة المرور من المحادثة فوراً للأمان.</i>",
                reply_markup=cancel_markup(),
            )
        elif data.startswith("rm_ask:"):
            await self.answer_cb(cb_id)
            acc_id = int(data.split(":", 1)[1])
            row = self.app.storage.get_account(acc_id)
            label = html.escape(row["label"]) if row else f"#{acc_id}"
            await self._nav(
                msg_id,
                f"<b>تأكيد حذف الحساب</b>\n\nهل تريد فصل وحذف <b>{label}</b> نهائياً؟",
                {
                    "inline_keyboard": [
                        [
                            {"text": "✕ نعم، احذف", "callback_data": f"rm_acc:{acc_id}"},
                            {"text": "إلغاء", "callback_data": "accounts"},
                        ]
                    ]
                },
            )
        elif data.startswith("rm_acc:"):
            acc_id = int(data.split(":", 1)[1])
            row = self.app.storage.get_account(acc_id)
            if not row or int(row.get("owner_telegram_id") or 0) != 0:
                await self.answer_cb(cb_id, "هذا حساب عميل؛ احذفه من العملاء", show_alert=True)
                return
            removed = await self.app.remove_secondary_account(acc_id)
            await self.answer_cb(cb_id, "تم الحذف ✕" if removed else "غير موجود")
            text, markup = self._build_accounts_view()
            await self._nav(msg_id, text, markup)
        elif data == "clients":
            await self.answer_cb(cb_id)
            text, markup = self._build_clients_view()
            await self._nav(msg_id, text, markup)
        elif data.startswith("sub_act:"):
            _, cid_raw, days_raw = data.split(":", 2)
            cid, days = int(cid_raw), int(days_raw)
            if not self.app.storage.get_client(cid):
                await self.answer_cb(cb_id, "العميل غير موجود", show_alert=True)
                return
            expires = await self._activate_client_and_notify(cid, days)
            await self.answer_cb(cb_id, "تم التفعيل ✓")
            text, markup = self._build_clients_view()
            await self._nav(msg_id, text + f"\n\n✓ فُعّل العميل <code>{cid}</code> حتى {format_yemen_time(expires)}", markup)
        elif data.startswith("sub_days:"):
            cid = int(data.split(":", 1)[1])
            await self.answer_cb(cb_id)
            self._pending = PendingFlow(step="sub_days", data={"client_id": cid})
            await self.send(
                f"أرسل عدد أيام التفعيل/التجديد للعميل <code>{cid}</code> (مثال: 30):",
                reply_markup=cancel_markup("clients"),
            )
        elif data.startswith("sub_stop:"):
            cid = int(data.split(":", 1)[1])
            await self._stop_client_and_notify(cid)
            await self.answer_cb(cb_id, "تم الإيقاف ❚❚")
            text, markup = self._build_clients_view()
            await self._nav(msg_id, text, markup)
        elif data.startswith("sub_del_ask:"):
            cid = int(data.split(":", 1)[1])
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                f"حذف ربط العميل <code>{cid}</code> نهائيًا وحذف جلساته؟",
                {"inline_keyboard": [[
                    {"text": "✕ نعم، احذف", "callback_data": f"sub_del:{cid}"},
                    {"text": "إلغاء", "callback_data": "clients"},
                ]]},
            )
        elif data.startswith("sub_del:"):
            cid = int(data.split(":", 1)[1])
            count = await self._delete_client_links(cid)
            self.app.storage.delete_client(cid)
            await self.send_to(cid, "✕ تم حذف ربط حسابك وجلساته نهائيًا من الخدمة.")
            await self.answer_cb(cb_id, f"تم حذف {count} حساب")
            text, markup = self._build_clients_view()
            await self._nav(msg_id, text, markup)
        else:
            await self.answer_cb(cb_id)


    async def _handle_client_callback(
        self, cb: dict[str, Any], client_id: int, data: str, msg_id: int | None
    ) -> None:
        cb_id = cb.get("id", "")
        msg = cb.get("message") or {}
        sender = cb.get("from") or {}
        name = " ".join(x for x in (sender.get("first_name"), sender.get("last_name")) if x).strip()
        self.app.storage.ensure_client(client_id, sender.get("username") or "", name)
        chat = str(client_id)

        if await self._apply_feedback(cb, client_id, data, msg_id, chat_id=chat):
            return
        if data == "c_fb_list" or data.startswith("c_fb_del:"):
            await self.answer_cb(cb_id)
            if data.startswith("c_fb_del:"):
                self.app.storage.delete_feedback(client_id, int(data.split(":", 1)[1]))
            text, markup = self._build_feedback_view(client_id, prefix="c_")
            await self._nav(msg_id, text, markup, chat_id=chat)
            return
        # Alert buttons: only the alert's owner may act.
        if data.startswith(("done:", "undone:", "mute:", "tpl:")):
            if data.startswith(("done:", "undone:")):
                parts = data.split(":")
                if len(parts) != 3:
                    await self.answer_cb(cb_id, "زر غير صالح", show_alert=True); return
                alert_id, alert_chat_id = int(parts[1]), int(parts[2])
                row = self.app.storage.get_alert(alert_id)
                if not row or int(row.get("owner_telegram_id") or 0) != client_id:
                    await self.answer_cb(cb_id, "هذا التنبيه ليس لك", show_alert=True); return
                handled = parts[0] == "done"
                self.app.storage.mark_alert_handled(alert_id, handled, client_id)
                old_rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
                msg_link = sender_uname = None
                for r in old_rows:
                    for b in r:
                        u = b.get("url", "")
                        if "مراسلة" in b.get("text", "") and u.startswith("https://t.me/"):
                            sender_uname = u.rsplit("/", 1)[-1]
                        elif "فتح" in b.get("text", "") and u:
                            msg_link = u
                markup = build_alert_markup(
                    alert_id=alert_id, chat_id=alert_chat_id, message_link=msg_link,
                    sender_username=sender_uname, handled=handled,
                )
                # Client menu instead of owner menu
                markup["inline_keyboard"][-1][-1] = {"text": "القائمة", "callback_data": "c_menu"}
                if msg_id:
                    await self.edit_reply_markup(msg_id, markup, chat_id=chat)
                await self.answer_cb(cb_id, "تم التحديث ✓")
                return
            if data.startswith("mute:"):
                target = int(data.split(":", 1)[1])
                title = self.app.storage.get_latest_chat_title(target, client_id)
                self.app.storage.add_excluded_chat(
                    target, title=title or f"مجموعة {target}", owner_telegram_id=client_id
                )
                await self.answer_cb(cb_id, "تم كتم المجموعة عندك فقط", show_alert=True)
                return
            alert_id = int(data.split(":", 1)[1])
            row = self.app.storage.get_alert(alert_id)
            if not row or int(row.get("owner_telegram_id") or 0) != client_id:
                await self.answer_cb(cb_id, "هذا التنبيه ليس لك", show_alert=True); return
            tpl = self.app.storage.get_state(f"client:{client_id}:reply_template", DEFAULT_REPLY_TEMPLATE)
            await self.answer_cb(cb_id)
            await self.send_to(chat, f"<b>رد سريع للنسخ:</b>\n\n<code>{html.escape(tpl)}</code>")
            return

        if data in {"c_menu", "menu"}:
            await self.answer_cb(cb_id)
            await self._clear_pending(chat, remove_temp_session=True)
            text, markup = self._build_client_home(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_cancel":
            await self.answer_cb(cb_id, "تم الإلغاء")
            await self._clear_pending(chat, remove_temp_session=True)
            text, markup = self._build_client_home(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_accounts":
            await self.answer_cb(cb_id)
            text, markup = self._build_client_accounts(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_link":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                f"{brand_header('ربط حسابك للمراقبة')}\n"
                "بربطك حسابك أنت توافق على حفظ جلسة تليجرام الخاصة بك على جهاز/خادم المشغّل "
                "لتشغيل المراقبة وإرسال التنبيهات لك فقط. الجلسة حساسة مثل تسجيل دخول، "
                "ولا تشارك كودك مع أي شخص آخر. يمكنك حذف الربط والجلسة نهائيًا من «حساباتي» في أي وقت.\n\n"
                "لن تبدأ المراقبة قبل تفعيل اشتراكك من المشغّل، وتتوقف تلقائيًا عند انتهائه.",
                {"inline_keyboard": [[
                    {"text": "أوافق · ابدأ الربط", "callback_data": "c_link_yes"},
                    {"text": "إلغاء", "callback_data": "c_menu"},
                ]]},
                chat_id=chat,
            )
        elif data == "c_link_yes":
            await self.answer_cb(cb_id)
            await self._clear_pending(chat, remove_temp_session=True)
            self._set_pending(chat, PendingFlow(
                step="acc_phone", data={"owner_telegram_id": client_id}
            ))
            await self.send_to(
                chat,
                "أرسل <b>رقم هاتف حسابك</b> مع رمز الدولة مثل <code>+9677XXXXXXXX</code>.\n"
                "سيصلك كود تحقق من تليجرام، ورسائل الكود/2FA تُحذف من المحادثة فورًا.",
                reply_markup=cancel_markup("c_cancel"),
            )
        elif data.startswith(("c_acc_off:", "c_acc_on:", "c_rm_ask:", "c_rm:")):
            acc_id = int(data.rsplit(":", 1)[1])
            row = self.app.storage.get_account(acc_id)
            if not row or int(row.get("owner_telegram_id") or 0) != client_id:
                await self.answer_cb(cb_id, "هذا الحساب ليس لك", show_alert=True); return
            if data.startswith("c_rm_ask:"):
                await self.answer_cb(cb_id)
                await self._nav(
                    msg_id,
                    f"حذف ربط <b>{html.escape(row['label'])}</b> وجلسته نهائيًا؟",
                    {"inline_keyboard": [[
                        {"text": "✕ نعم، احذف", "callback_data": f"c_rm:{acc_id}"},
                        {"text": "إلغاء", "callback_data": "c_accounts"},
                    ]]},
                    chat_id=chat,
                )
                return
            if data.startswith("c_rm:"):
                removed = await self.app.remove_secondary_account(acc_id)
                await self.answer_cb(cb_id, "تم حذف الربط ✕" if removed else "غير موجود")
            else:
                enabled = data.startswith("c_acc_on:")
                self.app.set_secondary_account_enabled(acc_id, enabled)
                await self.answer_cb(cb_id, "تم التشغيل ▶" if enabled else "تم الإيقاف ❚❚")
                if enabled and self.app.storage.is_subscription_active(client_id):
                    await self.app.reconnect_all_accounts()
            text, markup = self._build_client_accounts(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_smart":
            await self.answer_cb(cb_id)
            text, markup = self._build_smart_view(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data in {"c_tog_smart", "c_tog_wa", "c_tog_tg", "c_tog_reason", "c_tog_ai", "c_tog_extai"} or data.startswith("c_set_sens:"):
            opts = self.app.get_smart_options(client_id)
            mapping = {
                "c_tog_smart": ("smart_enabled", not opts.smart_enabled),
                "c_tog_wa": ("whatsapp_links", not opts.whatsapp_links),
                "c_tog_tg": ("telegram_invite_links", not opts.telegram_invite_links),
                "c_tog_reason": ("show_match_reason", not opts.show_reason),
                "c_tog_ai": ("ai_enabled", not opts.ai_enabled),
                "c_tog_extai": ("external_ai_enabled", not opts.external_ai_enabled),
            }
            if data.startswith("c_set_sens:"):
                self.app.set_smart_option(client_id, "smart_sensitivity", data.split(":", 1)[1])
            else:
                name, value = mapping[data]
                self.app.set_smart_option(client_id, name, value)
            await self.answer_cb(cb_id, "تم الحفظ عندك ✓")
            text, markup = self._build_smart_view(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_pause":
            self.app.set_paused_for(client_id, True)
            await self.answer_cb(cb_id, "تم الإيقاف عندك ❚❚")
            text, markup = self._build_client_home(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_resume":
            self.app.set_paused_for(client_id, False)
            await self.answer_cb(cb_id, "تم الاستئناف ●")
            text, markup = self._build_client_home(client_id)
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_kw":
            await self.answer_cb(cb_id)
            matcher = self.app.get_matcher(client_id)
            st = matcher.stats()
            await self._nav(
                msg_id,
                "<b>كلماتك الخاصة</b>\n"
                f"{DIVIDER}\n"
                f"• كلمات: {st['keywords']} · قوية: {st['strong_phrases']} · استبعاد: {st['exclude_words']} · أمثلة: {st.get('examples', 0)}\n"
                "تعديلاتك تؤثر في حساباتك فقط. فهم الطلب قد يلتقط بدون كلمات؛ أوقفه من التحكم للتدريب بالكلمات فقط.",
                {"inline_keyboard": [
                    [{"text": "＋ إضافة كلمة", "callback_data": "c_add_kw"},
                     {"text": "✕ حذف كلمة", "callback_data": "c_del_kw"}],
                    [{"text": "إضافة استبعاد", "callback_data": "c_add_ex"},
                     {"text": "اختبار", "callback_data": "c_test"}],
                    [{"text": "علّم البوت مثالًا", "callback_data": "c_teach_ex"},
                     {"text": "أمثلتي", "callback_data": "c_list_examples"}],
                    [{"text": "✕ حذف كل كلماتي", "callback_data": "c_clear_kw_ask"}],
                    [{"text": "‹ الرئيسية", "callback_data": "c_menu"}],
                ]},
                chat_id=chat,
            )
        elif data == "c_teach_ex":
            await self.answer_cb(cb_id)
            await self._clear_pending(chat, remove_temp_session=True)
            self._set_pending(chat, PendingFlow(step="c_teach_ex", data={"owner_telegram_id": client_id}))
            await self.send_to(
                chat,
                "أرسل جملة مثال ليتعلمها البوت عندك فقط، مثل:\n<code>ابي احد يحل واجبات</code>",
                reply_markup=cancel_markup("c_cancel"),
            )
        elif data == "c_list_examples":
            await self.answer_cb(cb_id)
            text, markup = self._build_examples_view(self.app.get_matcher(client_id), prefix="c_")
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data.startswith("c_ex_del:"):
            removed = self.app.get_matcher(client_id).remove_example(int(data.split(":", 1)[1]))
            await self.answer_cb(cb_id, "تم حذف المثال ✕" if removed else "غير موجود")
            text, markup = self._build_examples_view(self.app.get_matcher(client_id), prefix="c_")
            await self._nav(msg_id, text, markup, chat_id=chat)
        elif data == "c_clear_kw_ask":
            await self.answer_cb(cb_id)
            await self._nav(
                msg_id,
                "✕ <b>حذف كل كلماتك؟</b>\n\nسيُحذف كل ما درّبته فقط، وتبقى حساباتك واشتراكك وإعداداتك كما هي.",
                {"inline_keyboard": [
                    [{"text": "✕ نعم، احذف الكل", "callback_data": "c_clear_kw"}],
                    [{"text": "‹ إلغاء", "callback_data": "c_kw"}],
                ]},
                chat_id=chat,
            )
        elif data == "c_clear_kw":
            removed = self.app.get_matcher(client_id).clear_all_keywords()
            await self.answer_cb(cb_id, f"تم حذف {removed} كلمة/عبارة ✓")
            # Reopen the client's own keyword page with fresh counts.
            matcher = self.app.get_matcher(client_id)
            st = matcher.stats()
            await self._nav(
                msg_id,
                "<b>كلماتك الخاصة</b>\n"
                f"{DIVIDER}\n"
                f"• كلمات: {st['keywords']} · قوية: {st['strong_phrases']} · استبعاد: {st['exclude_words']} · أمثلة: {st.get('examples', 0)}\n"
                "ابدأ تدريب البوت بكلماتك من الصفر.",
                {"inline_keyboard": [
                    [{"text": "＋ إضافة كلمة", "callback_data": "c_add_kw"}],
                    [{"text": "‹ الرئيسية", "callback_data": "c_menu"}],
                ]},
                chat_id=chat,
            )
        elif data in {"c_add_kw", "c_del_kw", "c_add_ex", "c_test"}:
            await self.answer_cb(cb_id)
            await self._clear_pending(chat, remove_temp_session=True)
            self._set_pending(chat, PendingFlow(step=data, data={"owner_telegram_id": client_id}))
            prompts = {
                "c_add_kw": "＋ أرسل الكلمة لإضافتها إلى كلماتك:",
                "c_del_kw": "✕ أرسل الكلمة لحذفها من كلماتك:",
                "c_add_ex": "أرسل عبارة الاستبعاد الخاصة بك:",
                "c_test": "أرسل نص رسالة لاختباره على كلماتك:",
            }
            await self.send_to(chat, prompts[data], reply_markup=cancel_markup("c_cancel"))
        else:
            await self.answer_cb(cb_id, "هذا الزر غير متاح لحسابك", show_alert=True)

    # --- Message handlers ---
    async def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        incoming_chat_id = str(chat.get("id", ""))
        sender = msg.get("from") or {}
        from_id = str(sender.get("id", ""))
        msg_id = msg.get("message_id", 0)
        text = (msg.get("text") or "").strip()
        # Users sometimes type "./start" (as in Termux) instead of "/start".
        if text.startswith("./"):
            text = "/" + text[2:].lstrip()
        if not text or chat.get("type") not in {None, "private"}:
            return

        if not self._is_owner(incoming_chat_id, from_id):
            if not incoming_chat_id.isdigit() or incoming_chat_id != from_id:
                return
            client_id = int(incoming_chat_id)
            name = " ".join(
                x for x in (sender.get("first_name"), sender.get("last_name")) if x
            ).strip()
            self.app.storage.ensure_client(client_id, sender.get("username") or "", name)
            pending = self._get_pending(incoming_chat_id)
            if text.lower() == "/cancel":
                await self._clear_pending(incoming_chat_id, remove_temp_session=True)
                t, m = self._build_client_home(client_id)
                await self.send_to(incoming_chat_id, f"✕ تم الإلغاء.\n\n{t}", reply_markup=m)
                return
            if text.startswith("/") and not (
                pending and pending.step in {"acc_2fa", "c_test"}
            ):
                await self._clear_pending(incoming_chat_id, remove_temp_session=True)
                cmd = text.split(maxsplit=1)[0].lower().split("@", 1)[0]
                if cmd in {"/start", "/menu", "/help", "/status"}:
                    t, m = self._build_client_home(client_id)
                    await self.send_to(incoming_chat_id, t, reply_markup=m)
                elif cmd == "/accounts":
                    t, m = self._build_client_accounts(client_id)
                    await self.send_to(incoming_chat_id, t, reply_markup=m)
                elif cmd == "/pause":
                    self.app.set_paused_for(client_id, True)
                    t, m = self._build_client_home(client_id)
                    await self.send_to(incoming_chat_id, "❚❚ تم إيقاف مراقبتك مؤقتًا.\n\n" + t, reply_markup=m)
                elif cmd == "/resume":
                    self.app.set_paused_for(client_id, False)
                    t, m = self._build_client_home(client_id)
                    await self.send_to(incoming_chat_id, "● تم استئناف مراقبتك.\n\n" + t, reply_markup=m)
                else:
                    t, m = self._build_client_home(client_id)
                    await self.send_to(
                        incoming_chat_id,
                        "هذا الأمر غير متاح لحسابك. استخدم قائمتك:\n\n" + t,
                        reply_markup=m,
                    )
                return
            if pending is not None:
                if pending.expired():
                    await self._clear_pending(incoming_chat_id, remove_temp_session=True)
                    await self.send_to(incoming_chat_id, "انتهت مهلة العملية السابقة.")
                    return
                await self._handle_pending_input(text, msg_id, incoming_chat_id)
                return
            t, m = self._build_client_home(client_id)
            await self.send_to(incoming_chat_id, t, reply_markup=m)
            return

        low = text.lower()
        if low == "/cancel":
            await self._clear_pending(remove_temp_session=True)
            t, m = self._build_home_view()
            await self.send(f"✕ تم الإلغاء.\n\n{t}", reply_markup=m)
            return

        if text.startswith("/") and not (
            self._pending and self._pending.step in {"acc_2fa", "test_msg", "set_tpl"}
        ):
            await self._clear_pending(remove_temp_session=True)
            await self._handle_slash_command(text)
            return

        if self._pending is not None:
            if self._pending.expired():
                await self._clear_pending(remove_temp_session=True)
                await self.send("انتهت مهلة العملية السابقة.")
                return
            await self._handle_pending_input(text, msg_id, self.owner_chat_id)
            return

        t, m = self._build_home_view()
        await self.send(t, reply_markup=m)

    async def _handle_slash_command(self, text: str) -> None:
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@", 1)[0]
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd in {"/start", "/menu", "/help"}:
            t, m = self._build_home_view()
            await self.send(t, reply_markup=m)
        elif cmd == "/status":
            await self.send(
                self._build_status_text(),
                reply_markup=back_menu_markup("menu", "‹ الرئيسية"),
            )
        elif cmd == "/summary":
            await self.send(self._build_summary_text(), reply_markup=back_menu_markup())
        elif cmd == "/keywords":
            t, m = self._build_kw_hub()
            await self.send(t, reply_markup=m)
        elif cmd == "/groups":
            await self._send_groups()
        elif cmd == "/accounts":
            t, m = self._build_accounts_view()
            await self.send(t, reply_markup=m)
        elif cmd == "/pause":
            self.app.storage.set_paused(True)
            await self.send("❚❚ تم إيقاف المراقبة مؤقتاً.", reply_markup=self._menu_markup())
        elif cmd == "/resume":
            self.app.storage.set_paused(False)
            await self.send("● تم استئناف المراقبة.", reply_markup=self._menu_markup())
        elif cmd == "/add":
            if not arg:
                self._pending = PendingFlow(step="add_kw", data={"category": "مخصصة"})
                await self.send("أرسل الكلمة لإضافتها:", reply_markup=cancel_markup())
                return
            await self._do_add_keyword(arg, "مخصصة")
        elif cmd == "/del":
            if not arg:
                self._pending = PendingFlow(step="del_kw")
                await self.send("✕ أرسل الكلمة لحذفها:", reply_markup=cancel_markup())
                return
            await self._do_del_keyword(arg)
        elif cmd == "/exclude":
            if not arg:
                self._pending = PendingFlow(step="add_ex")
                await self.send("أرسل العبارة لاستبعادها:", reply_markup=cancel_markup())
                return
            await self._do_add_exclude(arg)
        elif cmd in {"/teach", "/example"}:
            if not arg:
                self._pending = PendingFlow(step="teach_ex")
                await self.send("أرسل جملة مثال ليتعلمها البوت:", reply_markup=cancel_markup())
                return
            ok = self.app.matcher.add_example(arg)
            await self.send("✓ تعلّم البوت مثالك وسيفهم المشابه له." if ok else "أرسل جملة كاملة أو المثال موجود مسبقًا.",
                            reply_markup=back_menu_markup("list_examples", "أمثلتي"))
        elif cmd == "/test":
            if not arg:
                self._pending = PendingFlow(step="test_msg")
                await self.send("أرسل نص الرسالة للاختبار:", reply_markup=cancel_markup())
                return
            await self._do_test_message(arg)
        elif cmd == "/clients":
            t, m = self._build_clients_view()
            await self.send(t, reply_markup=m)
        elif cmd in {"/activate", "/renew"}:
            parts_arg = arg.split()
            if not parts_arg or not parts_arg[0].isdigit():
                await self.send("الاستخدام: <code>/activate رقم_العميل 30</code>")
                return
            cid = int(parts_arg[0])
            days = int(parts_arg[1]) if len(parts_arg) > 1 and parts_arg[1].isdigit() else 30
            if not self.app.storage.get_client(cid):
                await self.send("العميل غير موجود. اطلب منه فتح البوت والضغط Start أولًا.")
                return
            expires = await self._activate_client_and_notify(cid, days)
            await self.send(f"✓ فُعّل العميل <code>{cid}</code> حتى {format_yemen_time(expires)}")
        elif cmd == "/stopclient":
            if not arg.isdigit():
                await self.send("الاستخدام: <code>/stopclient رقم_العميل</code>"); return
            await self._stop_client_and_notify(int(arg))
            await self.send(f"❚❚ أُوقف العميل <code>{arg}</code>")
        else:
            t, m = self._build_home_view()
            await self.send(f"أمر غير معروف.\n\n{t}", reply_markup=m)

    async def _handle_pending_input(self, text: str, msg_id: int, chat_id: str | None = None) -> None:
        chat_id = str(chat_id or self.owner_chat_id)
        flow = self._get_pending(chat_id)
        if flow is None:
            return
        step = flow.step

        if step == "add_kw":
            cat = flow.data.get("category", "مخصصة")
            self._pending = None
            await self._do_add_keyword(text, cat)
        elif step == "del_kw":
            self._pending = None
            await self._do_del_keyword(text)
        elif step == "add_ex":
            self._pending = None
            await self._do_add_exclude(text)
        elif step == "del_ex":
            self._pending = None
            ok = self.app.matcher.remove_exclude(text)
            msg = f"✕ تمت إزالة الاستبعاد: <b>{html.escape(text)}</b>" if ok else "لم يتم العثور على العبارة."
            await self.send(msg, reply_markup=back_menu_markup("list_ex", "‹ الاستبعادات"))
        elif step == "add_strong":
            self._pending = None
            ok = self.app.matcher.add_strong_phrase(text)
            msg = f"تمت إضافة العبارة القوية: <b>{html.escape(text)}</b>" if ok else "موجودة مسبقاً."
            await self.send(msg, reply_markup=back_menu_markup("list_strong", "‹ العبارات القوية"))
        elif step == "del_strong":
            self._pending = None
            ok = self.app.matcher.remove_strong_phrase(text)
            msg = f"✕ تمت إزالة العبارة القوية: <b>{html.escape(text)}</b>" if ok else "لم يتم العثور على العبارة."
            await self.send(msg, reply_markup=back_menu_markup("list_strong", "‹ العبارات القوية"))
        elif step == "add_noise":
            self._pending = None
            ok = self.app.matcher.add_noise_phrase(text)
            msg = f"تمت إضافة عبارة تُتجاهل: <b>{html.escape(text)}</b>" if ok else "موجودة مسبقاً."
            await self.send(msg, reply_markup=back_menu_markup("list_noise", "‹ عبارات تُتجاهل"))
        elif step == "del_noise":
            self._pending = None
            ok = self.app.matcher.remove_noise_phrase(text)
            msg = f"✕ تمت إزالة عبارة تُتجاهل: <b>{html.escape(text)}</b>" if ok else "لم يتم العثور على العبارة."
            await self.send(msg, reply_markup=back_menu_markup("list_noise", "‹ عبارات تُتجاهل"))
        elif step == "teach_ex":
            self._pending = None
            ok = self.app.matcher.add_example(text)
            msg = (f"✓ تعلّم البوت مثالك: <b>{html.escape(text.strip())}</b>\n"
                   "سيفهم المشابه له مع تحية أو كلمات زائدة.") if ok else "أرسل جملة كاملة من كلمتين على الأقل، أو المثال موجود مسبقًا."
            await self.send(msg, reply_markup=back_menu_markup("list_examples", "أمثلتي"))
        elif step == "test_msg":
            self._pending = None
            await self._do_test_message(text)
        elif step == "set_tpl":
            self._pending = None
            self.app.storage.set_state("reply_template", text.strip())
            await self.send(
                "✓ تم تحديث نص الرد السريع بنجاح.",
                reply_markup=back_menu_markup("settings", "‹ التحكم"),
            )
        elif step == "sub_days":
            cid = int(flow.data.get("client_id") or 0)
            self._set_pending(chat_id, None)
            days_raw = "".join(ch for ch in text.translate(_PHONE_DIGIT_MAP) if ch.isdigit())
            if not cid or not days_raw or int(days_raw) < 1:
                await self.send("أرسل عدد أيام صحيحًا مثل 30.", reply_markup=back_menu_markup("clients", "العملاء"))
                return
            expires = await self._activate_client_and_notify(cid, int(days_raw))
            t, m = self._build_clients_view()
            await self.send(t + f"\n\n✓ فُعّل العميل <code>{cid}</code> حتى {format_yemen_time(expires)}", reply_markup=m)
        elif step in {"c_add_kw", "c_del_kw", "c_add_ex", "c_test", "c_teach_ex"}:
            client_id = int(flow.data.get("owner_telegram_id") or chat_id)
            self._set_pending(chat_id, None)
            matcher = self.app.get_matcher(client_id)
            if step == "c_add_kw":
                ok = matcher.add_keyword(text.strip(), category="مخصصة")
                msg = "✓ أُضيفت إلى كلماتك الخاصة." if ok else "موجودة مسبقًا أو غير صالحة."
            elif step == "c_del_kw":
                removed = matcher.remove_keyword(text.strip())
                msg = "✕ حُذفت من كلماتك." if removed else "لم أجدها في كلماتك."
            elif step == "c_teach_ex":
                ok = matcher.add_example(text.strip())
                msg = "✓ تعلّم البوت مثالك عندك فقط، وسيفهم المشابه له." if ok else "أرسل جملة كاملة من كلمتين على الأقل، أو المثال موجود مسبقًا."
            elif step == "c_add_ex":
                ok = matcher.add_exclude(text.strip())
                msg = "أُضيف الاستبعاد عندك فقط." if ok else "موجود مسبقًا."
            else:
                res = matcher.match(text, min_length=self.app.get_min_message_length(),
                                    strictness=self.app.get_strictness_for(client_id))
                msg = (
                    f"✓ <b>مطابقة</b> ({res.score}/10) — {html.escape(' · '.join(res.categories))}"
                    + (f"\n{html.escape(res.reason)}" if res.reason else "")
                    if res.matched else
                    f"✕ <b>لن يصلك تنبيه</b> — {html.escape(res.excluded_reason or 'لا مطابقة')}"
                )
            t, m = self._build_client_home(client_id)
            await self.send_to(chat_id, msg + "\n\n" + t, reply_markup=m)
        elif step == "acc_phone":
            await self._handle_acc_phone(text, chat_id)
        elif step == "acc_code":
            if msg_id:
                await self.delete_msg(msg_id, chat_id)
            await self._handle_acc_code(text, chat_id)
        elif step == "acc_2fa":
            if msg_id:
                await self.delete_msg(msg_id, chat_id)
            await self._handle_acc_2fa(text, chat_id)

    # --- Actions ---
    async def _do_add_keyword(self, raw: str, default_cat: str) -> None:
        if ":" in raw:
            cat, word = raw.split(":", 1)
            category, keyword = cat.strip() or default_cat, word.strip()
        else:
            category, keyword = default_cat, raw.strip()
        if self.app.matcher.add_keyword(keyword, category=category):
            await self.send(
                f"✓ تمت إضافة <b>{html.escape(keyword)}</b> إلى تصنيف <b>{html.escape(category)}</b> وتحديث الفلتر فوراً.",
                reply_markup=back_menu_markup("kw_hub", "‹ إدارة الكلمات"),
            )
        else:
            await self.send(
                "هذه الكلمة موجودة مسبقاً أو غير صالحة.",
                reply_markup=back_menu_markup("kw_hub", "‹ إدارة الكلمات"),
            )

    async def _do_del_keyword(self, raw: str) -> None:
        removed = self.app.matcher.remove_keyword(raw)
        if removed:
            await self.send(
                f"✕ تم حذف <b>{html.escape(raw)}</b> من: {html.escape('، '.join(removed))}.",
                reply_markup=back_menu_markup("kw_hub", "‹ إدارة الكلمات"),
            )
        else:
            await self.send(
                "لم يتم العثور على هذه الكلمة.",
                reply_markup=back_menu_markup("kw_hub", "‹ إدارة الكلمات"),
            )

    async def _do_add_exclude(self, raw: str) -> None:
        if self.app.matcher.add_exclude(raw):
            await self.send(
                f"تمت إضافة عبارة الاستبعاد: <b>{html.escape(raw)}</b>",
                reply_markup=back_menu_markup("list_ex", "‹ الاستبعادات"),
            )
        else:
            await self.send(
                "هذه العبارة موجودة مسبقاً.",
                reply_markup=back_menu_markup("list_ex", "‹ الاستبعادات"),
            )

    async def _do_test_message(self, raw: str) -> None:
        res = self.app.get_matcher(0).match(
            raw,
            min_length=self.app.get_min_message_length(),
            strictness=self.app.get_strictness(),
        )
        reasons = {
            "narrative_past": "حكاية عن الماضي، مو طلب الآن",
            "advertisement": "إعلان، مو طلب طالب",
            "advice_question": "سؤال نصيحة/مواد، مو طلب خدمة",
            "link_only": "رابط فقط بدون جملة طلب",
            "not_clear_service_request": "مو طلب خدمة طلابية واضح",
            "competitor_offer": "إعلان منافس يعرض خدمة",
            "whatsapp_link": "رابط واتساب في إعلان",
        }
        warnings = []
        if self.app.storage.is_paused():
            warnings.append("المراقبة موقوفة مؤقتًا الآن")
        if res.matched and self.app.storage.is_duplicate(raw, self.app.get_dedup_hours(), 0):
            warnings.append("نفس الرسالة وصلت قبل، فيمنعها منع التكرار")
        warn = ("\n⚠️ " + "، ".join(warnings)) if warnings else ""
        if res.matched:
            text = (
                "✓ <b>تُقبل: هذه طلب خدمة واضح</b>\n"
                f"النوع: {html.escape(' · '.join(res.categories))}{warn}\n"
                "إذا كتبتها من حسابك المربوط نفسه في مجموعة فلن يصلك تنبيه؛ جرّب من حساب ثانٍ."
            )
        else:
            reason = reasons.get(res.excluded_reason, "مو طلب خدمة طلابية واضح")
            text = (
                f"✕ <b>تُرفض</b>\nالسبب: {html.escape(reason)}{warn}\n"
                "ملاحظة: رسائل حسابك المربوط نفسه لا تصلك كتنبيه؛ جرّب من حساب ثانٍ."
            )
        await self.send(
            text,
            reply_markup={"inline_keyboard": [
                [{"text": "اختبار أخرى", "callback_data": "test_msg"}],
                [{"text": "‹ الرئيسية", "callback_data": "menu"}],
            ]},
        )

    async def _send_groups(self) -> None:
        lines = ["<b>المجموعات المراقبة في جميع حساباتك:</b>\n"]
        total = 0
        monitor_chans = self.app.get_monitor_channels()
        for acc in self.app.accounts.values():
            if acc.owner_telegram_id != 0 or not acc.enabled or not acc.client.is_connected():
                continue
            acc_lines: list[str] = []
            try:
                async for dialog in acc.client.iter_dialogs():
                    if dialog.is_group or (monitor_chans and dialog.is_channel):
                        full_id = utils.get_peer_id(dialog.entity)
                        title = html.escape(dialog.name or "بدون اسم")
                        acc_lines.append(f"• {title}\n  <code>{full_id}</code>")
                        total += 1
            except Exception as exc:
                lines.append(f"<b>{html.escape(acc.label)}:</b> تعذر الجلب ({html.escape(str(exc)[:60])})\n")
                continue
            lines.append(f"<b>{html.escape(acc.label)} ({len(acc_lines)}):</b>")
            lines.extend(acc_lines[:40])
            if len(acc_lines) > 40:
                lines.append(f"<i>(+{len(acc_lines) - 40} مجموعة أخرى)</i>")
            lines.append("")
        if total == 0:
            await self.send("لم يتم العثور على مجموعات.", reply_markup=back_menu_markup())
            return
        lines.append(f"الإجمالي عبر كل الحسابات: <b>{total}</b>")
        chunk = ""
        for line in lines:
            if len(chunk) + len(line) > 3700:
                await self.send(chunk)
                chunk = ""
            chunk += line + "\n"
        if chunk.strip():
            await self.send(chunk, reply_markup=back_menu_markup())

    # --- Secondary account onboarding inside the bot ---
    async def _handle_acc_phone(self, raw_phone: str, chat_id: str | None = None) -> None:
        chat_id = str(chat_id or self.owner_chat_id)
        flow0 = self._get_pending(chat_id)
        owner_id = int((flow0.data.get("owner_telegram_id") if flow0 else 0) or 0)
        back = back_menu_markup("c_accounts", "‹ حساباتي") if owner_id else back_menu_markup("accounts", "‹ الحسابات")
        cancel = cancel_markup("c_cancel") if owner_id else cancel_markup()
        phone = normalize_phone_input(raw_phone)
        if not phone.startswith("+") or len(phone) < 9:
            await self.send_to(
                chat_id,
                "تأكد من كتابة الرقم مع رمز الدولة مثل: <code>+9677XXXXXXXX</code>",
                reply_markup=cancel,
            )
            return

        ACCOUNTS_DIR.mkdir(exist_ok=True)
        try:
            os.chmod(ACCOUNTS_DIR, 0o700)
        except OSError:
            pass
        session_base = str(ACCOUNTS_DIR / f"acc_{owner_id or 'owner'}_{int(time.time() * 1000)}")
        client = TelegramClient(
            session_base,
            self.app.settings.api_id,
            self.app.settings.api_hash,
            connection_retries=10,
            request_retries=5,
            retry_delay=1,
            auto_reconnect=True,
            timeout=20,
            flood_sleep_threshold=30,
            entity_cache_limit=1000,
        )
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
        except PhoneNumberInvalidError:
            await client.disconnect()
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                "✕ رقم الهاتف غير صحيح. أعد المحاولة من «إضافة حساب جديد».",
                reply_markup=back,
            )
            return
        except FloodWaitError as exc:
            await client.disconnect()
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"⏳ تليجرام طلب الانتظار {exc.seconds} ثانية قبل إعادة المحاولة.",
                reply_markup=back,
            )
            return
        except Exception as exc:
            await client.disconnect()
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"✕ تعذر إرسال كود التحقق: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back,
            )
            return

        self._set_pending(chat_id, PendingFlow(
            step="acc_code",
            data={
                "phone": phone,
                "phone_code_hash": sent.phone_code_hash,
                "session_base": session_base,
                "owner_telegram_id": owner_id,
            },
            temp_client=client,
        ))
        await self.send_to(
                chat_id,
            "📩 <b>تم إرسال كود التحقق إلى تطبيق تليجرام لهذا الرقم!</b>\n"
            "أرسل الكود الآن (يمكنك فصله بمسافة مثل <code>12 345</code> وسيتم حذف رسالتك تلقائياً):",
            reply_markup=cancel,
        )

    async def _handle_acc_code(self, raw_code: str, chat_id: str | None = None) -> None:
        chat_id = str(chat_id or self.owner_chat_id)
        flow = self._get_pending(chat_id)
        if flow is None or flow.temp_client is None:
            return
        owner_id = int(flow.data.get("owner_telegram_id") or 0)
        back = back_menu_markup("c_accounts", "‹ حساباتي") if owner_id else back_menu_markup("accounts", "‹ الحسابات")
        cancel = cancel_markup("c_cancel") if owner_id else cancel_markup()
        clean = raw_code.translate(_PHONE_DIGIT_MAP)
        code = "".join(ch for ch in clean if ch.isdigit())
        if not code:
            await self.send_to(chat_id, "أرسل أرقام كود التحقق فقط.", reply_markup=cancel)
            return

        client = flow.temp_client
        try:
            user = await client.sign_in(
                phone=flow.data["phone"],
                code=code,
                phone_code_hash=flow.data["phone_code_hash"],
            )
        except SessionPasswordNeededError:
            flow.step = "acc_2fa"
            flow.created_at = time.monotonic()
            await self.send_to(
                chat_id,
                "🔐 هذا الحساب محمي بكلمة مرور التحقق بخطوتين (2FA).\n"
                "أرسل كلمة المرور الآن (سيتم حذف رسالتك فوراً):",
                reply_markup=cancel,
            )
            return
        except FloodWaitError as exc:
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"⏳ تليجرام طلب الانتظار {exc.seconds} ثانية.",
                reply_markup=back,
            )
            return
        except PhoneCodeInvalidError:
            await self.send_to(chat_id, "كود التحقق غير صحيح. جرّب كتابته مرة أخرى:", reply_markup=cancel)
            return
        except PhoneCodeExpiredError:
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                "انتهت صلاحية الكود. أعد «إضافة حساب جديد».",
                reply_markup=back,
            )
            return
        except Exception as exc:
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"✕ فشل تسجيل الدخول: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back,
            )
            return

        await self._finalize_secondary_account(flow, user, chat_id)

    async def _handle_acc_2fa(self, password: str, chat_id: str | None = None) -> None:
        chat_id = str(chat_id or self.owner_chat_id)
        flow = self._get_pending(chat_id)
        if flow is None or flow.temp_client is None:
            return
        owner_id = int(flow.data.get("owner_telegram_id") or 0)
        back = back_menu_markup("c_accounts", "‹ حساباتي") if owner_id else back_menu_markup("accounts", "‹ الحسابات")
        cancel = cancel_markup("c_cancel") if owner_id else cancel_markup()
        client = flow.temp_client
        try:
            user = await client.sign_in(password=password)
        except PasswordHashInvalidError:
            await self.send_to(chat_id, "كلمة مرور التحقق بخطوتين غير صحيحة. حاول مجدداً:", reply_markup=cancel)
            return
        except FloodWaitError as exc:
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"⏳ تليجرام طلب الانتظار {exc.seconds} ثانية.",
                reply_markup=back,
            )
            return
        except Exception as exc:
            await self._clear_pending(chat_id, remove_temp_session=True)
            await self.send_to(
                chat_id,
                f"✕ فشل التحقق: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back,
            )
            return

        await self._finalize_secondary_account(flow, user, chat_id)

    async def _finalize_secondary_account(self, flow: PendingFlow, user: Any, chat_id: str | None = None) -> None:
        chat_id = str(chat_id or flow.chat_id or self.owner_chat_id)
        owner_id = int(flow.data.get("owner_telegram_id") or 0)
        back = back_menu_markup("c_accounts", "‹ حساباتي") if owner_id else back_menu_markup("accounts", "‹ الحسابات")
        client = flow.temp_client
        session_base = flow.data["session_base"]
        phone = flow.data["phone"]
        self._set_pending(chat_id, None)
        if client is None:
            return

        # Prevent duplicate linking of primary or already-added accounts
        already_primary = bool(self.app.me_id and user.id == self.app.me_id and owner_id == 0)
        already_saved = self.app.storage.get_account_by_user_id(user.id)
        if already_saved and int(already_saved.get("owner_telegram_id") or 0) != owner_id:
            already_saved = {"other_owner": True}  # do not reveal whose it is
        if already_primary or already_saved:
            try:
                await client.disconnect()
            except Exception:
                pass
            for suffix in ("", ".session", ".session-journal"):
                p = Path(f"{session_base}{suffix}")
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            reason = "هذا هو الحساب الأساسي المربوط مسبقاً!" if already_primary else "هذا الحساب مربوط مسبقاً ولا يمكن ربطه مرة أخرى."
            await self.send_to(
                chat_id,
                f"<b>{reason}</b>",
                reply_markup=back,
            )
            return

        session_file = Path(f"{session_base}.session")
        if session_file.exists():
            try:
                os.chmod(session_file, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass

        name = " ".join(p for p in (user.first_name, user.last_name) if p).strip() or "حساب إضافي"
        acc_num = self.app.storage.next_account_number()
        label = f"حساب {acc_num} ({name[:16]})"

        acc_id = self.app.storage.add_account(
            label=label,
            phone=phone,
            session_path=session_base,
            user_id=user.id,
            username=user.username or "",
            display_name=name,
            owner_telegram_id=owner_id,
        )
        active = self.app.storage.is_subscription_active(owner_id)
        if active:
            await self.app.attach_secondary_account(
                db_id=acc_id,
                label=label,
                client=client,
                user_id=user.id,
                username=user.username or "",
                display_name=name,
                enabled=True,
                owner_telegram_id=owner_id,
            )
        else:
            try:
                await client.disconnect()
            except Exception:
                pass
        await self.send_to(
                chat_id,
            f"{brand_header('تم ربط الحساب')}\n"
            f"• <b>الاسم:</b> {html.escape(name)}\n"
            f"• <b>المعرف:</b> @{html.escape(user.username or '-')}\n"
            + (
                "الحساب يعمل الآن ويراقب مجموعاتك مباشرة، وتنبيهاتك تصلك هنا فقط!"
                if active else
                "تم حفظ الربط معطّلًا. لن تبدأ المراقبة حتى يفعّل المشغّل اشتراكك."
            ),
            reply_markup=back,
        )
