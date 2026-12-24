from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime
from typing import Any

import httpx
from telethon import TelegramClient

from config import Settings
from matcher import MatchResult
from ui import format_yemen_time

logger = logging.getLogger(__name__)

DIVIDER = ""


def format_alert_html(
    *,
    chat_title: str,
    sender_name: str,
    sender_id: int | None,
    sender_username: str | None,
    message_text: str,
    message_link: str | None,
    result: MatchResult,
    account_label: str = "",
    timestamp: datetime | None = None,
    show_reason: bool = True,
) -> str:
    """تنبيه مختصر وواضح."""
    ts = format_yemen_time(timestamp)
    safe_chat = html.escape(chat_title or "مجموعة غير معروفة")
    safe_sender = html.escape(sender_name or "مستخدم")
    if sender_username:
        sender_display = f"{safe_sender} (@{html.escape(sender_username)})"
    elif sender_id:
        sender_display = f'<a href="tg://user?id={sender_id}">{safe_sender}</a>'
    else:
        sender_display = safe_sender

    snippet = message_text.strip()
    if len(snippet) > 1200:
        snippet = snippet[:1200] + "…"

    lines = [
        "<b>طلب جديد</b>",
        "",
        f"<blockquote>{html.escape(snippet)}</blockquote>",
        "",
        f"<b>المجموعة:</b> {safe_chat}",
        f"<b>المرسل:</b> {sender_display}",
    ]
    if getattr(result, "service_number", 0):
        lines.append(f"<b>الخدمة:</b> {result.service_number} - {html.escape(result.service_name)}")
        if result.service_details:
            lines.append(f"<b>التفاصيل:</b> {html.escape(result.service_details)}")
    if account_label:
        lines.append(f"<b>الحساب:</b> {html.escape(account_label)}")
    if show_reason and getattr(result, "ai_reason", "") and not getattr(result, "service_number", 0):
        lines.append(f"<b>السبب:</b> {html.escape(result.ai_reason)}")
    lines.append(f"<b>الوقت:</b> {ts} (اليمن)")
    if message_link:
        lines.append(f'\n<a href="{html.escape(message_link)}">فتح الرسالة</a>')
    return "\n".join(lines)


def build_alert_markup(
    *,
    alert_id: int,
    chat_id: int,
    message_link: str | None,
    sender_username: str | None,
    sender_id: int | None = None,
    handled: bool = False,
    feedback: str = "",
) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    # Fastest path to the client first: open the request, then message them.
    top: list[dict[str, str]] = []
    if message_link:
        top.append({"text": "فتح الرسالة", "url": message_link})
    if sender_username:
        top.append({"text": "مراسلة العميل", "url": f"https://t.me/{sender_username.lstrip('@')}"})
    elif sender_id:
        top.append({"text": "مراسلة العميل", "url": f"tg://user?id={int(sender_id)}"})
    if top:
        rows.append(top)
    done_label = "تم التواصل ✓" if handled else "تم التواصل"
    done_data = f"undone:{alert_id}:{chat_id}" if handled else f"done:{alert_id}:{chat_id}"
    if feedback == "negative":
        rows.append([
            {"text": "مستبعدة نهائيًا ✓", "callback_data": f"fb_undo:{alert_id}:{chat_id}"},
            {"text": "تراجع", "callback_data": f"fb_undo:{alert_id}:{chat_id}"},
        ])
    else:
        rows.append([
            {"text": "مناسبة ✓" if feedback == "positive" else "مناسبة", "callback_data": f"fb_pos:{alert_id}:{chat_id}"},
            {"text": "استبعاد نهائي", "callback_data": f"fb_neg:{alert_id}:{chat_id}"},
        ])
    rows.append([
        {"text": done_label, "callback_data": done_data},
        {"text": "كتم المجموعة", "callback_data": f"mute:{chat_id}"},
    ])
    rows.append([
        {"text": "رد جاهز", "callback_data": f"tpl:{alert_id}"},
        {"text": "القائمة", "callback_data": "menu"},
    ])
    return {"inline_keyboard": rows}


class AlertNotifier:
    def __init__(self, client: TelegramClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self.alert_bot_chat_id = settings.alert_bot_chat_id.strip()
        self._http: httpx.AsyncClient | None = None
        self.consecutive_failures = 0
        # 'network' (retry/queue) vs 'permanent' (bad chat/token: drop).
        self.last_error_kind = ""

    @property
    def use_alert_bot(self) -> bool:
        return bool(self.settings.alert_bot_token and self.alert_bot_chat_id)

    def set_alert_bot_chat_id(self, chat_id: str | int) -> None:
        self.alert_bot_chat_id = str(chat_id).strip()

    def _timeout(self) -> httpx.Timeout:
        # Weak network: give slow requests more time instead of failing
        # fast and flapping; shrink back after a success.
        read = min(30.0, 12.0 + 6.0 * self.consecutive_failures)
        connect = min(12.0, 6.0 + 2.0 * self.consecutive_failures)
        return httpx.Timeout(read, connect=connect)

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=self._timeout(),
                limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                headers={"Accept-Encoding": "gzip"},
            )
        return self._http

    async def send_alert(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        fallback_client: TelegramClient | None = None,
    ) -> bool:
        if self.use_alert_bot:
            # Alerts belong in the alert bot. Retry the bot itself; never
            # silently divert to Saved Messages ("me") on a transient failure.
            # Two quick tries only: on a weak network the durable outbox
            # retries later instead of blocking monitoring here.
            for attempt in range(2):
                if await self._send_via_bot(html_text, reply_markup=reply_markup):
                    return True
                if self.last_error_kind == "permanent":
                    break
                if attempt < 1:
                    await asyncio.sleep(1.0)
            logger.error("تعذر الإرسال عبر بوت التنبيهات؛ سيُحفظ في قائمة الانتظار.")
            if not self.settings.allow_saved_messages_fallback:
                return False
        elif not self.settings.allow_saved_messages_fallback:
            logger.error("بوت التنبيهات غير مهيأ؛ لن يُرسل التنبيه للرسائل المحفوظة.")
            return False

        # Explicit opt-in last resort only (ALLOW_SAVED_MESSAGES_FALLBACK=true).
        logger.warning("إرسال بديل صريح إلى ALERT_TARGET لأن بوت التنبيهات متعذر.")
        html_text = "⚠️ <b>وصلت هنا لأن بوت التنبيهات متعطل</b>\n" + html_text
        candidates: list[TelegramClient] = []
        for candidate in (self.client, fallback_client):
            if candidate is not None and candidate not in candidates:
                candidates.append(candidate)
        last_exc: Exception | None = None
        for candidate in candidates:
            if not candidate.is_connected():
                continue
            try:
                await candidate.send_message(
                    self.settings.alert_target,
                    html_text,
                    parse_mode="html",
                    link_preview=False,
                )
                return False
            except Exception as exc:
                last_exc = exc
                logger.warning("تعذر إرسال التنبيه عبر حساب بديل: %s", exc)
        if last_exc is not None:
            raise last_exc
        raise ConnectionError("لا يوجد حساب متصل لإرسال التنبيه")

    async def send_bot_message(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        chat_id: str | int | None = None,
    ) -> bool:
        if not self.settings.alert_bot_token:
            return False
        target = str(chat_id).strip() if chat_id is not None else self.alert_bot_chat_id
        if not target:
            return False
        return await self._send_via_bot(html_text, reply_markup=reply_markup, chat_id=target)

    async def send_alert_to_client(
        self,
        client_telegram_id: int,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        """Client alerts go only to that client via the bot; never to the owner."""
        return await self.send_bot_message(
            html_text, reply_markup=reply_markup, chat_id=int(client_telegram_id)
        )

    async def _send_via_bot(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        chat_id: str | int | None = None,
    ) -> bool:
        url = f"https://api.telegram.org/bot{self.settings.alert_bot_token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": str(chat_id) if chat_id is not None else self.alert_bot_chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        try:
            http = await self._get_http()
            resp = await http.post(url, json=payload, timeout=self._timeout())
            if resp.status_code == 200 and resp.json().get("ok"):
                self.consecutive_failures = 0
                self.last_error_kind = ""
                return True
            self.consecutive_failures += 1
            self.last_error_kind = (
                "network" if resp.status_code in (408, 429) or resp.status_code >= 500
                else "permanent"
            )
            logger.error("خطأ من Telegram Bot API (%s): %s", resp.status_code, resp.text)
            return False
        except Exception as exc:
            self.consecutive_failures += 1
            self.last_error_kind = "network"
            err_text = str(exc)
            if self.settings.alert_bot_token:
                err_text = err_text.replace(self.settings.alert_bot_token, "***")
            logger.exception("فشل إرسال التنبيه عبر بوت Telegram: %s", err_text)
            # Do not keep a dead pooled connection after a network drop.
            http, self._http = self._http, None
            if http is not None:
                try:
                    await http.aclose()
                except Exception:
                    pass
            return False

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
