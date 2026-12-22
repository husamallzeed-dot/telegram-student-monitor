from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from telethon import TelegramClient

from config import Settings
from matcher import MatchResult

logger = logging.getLogger(__name__)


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
) -> str:
    ts = (timestamp or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    safe_chat = html.escape(chat_title or "مجموعة غير معروفة")
    safe_sender = html.escape(sender_name or "مستخدم")

    if sender_username:
        sender_display = f"{safe_sender} (@{html.escape(sender_username)})"
    elif sender_id:
        sender_display = f'<a href="tg://user?id={sender_id}">{safe_sender}</a>'
    else:
        sender_display = safe_sender

    categories_str = html.escape(" • ".join(result.categories))
    keywords_list = result.strong_phrases + result.keywords
    keywords_str = html.escape("، ".join(keywords_list[:8])) if keywords_list else "—"

    snippet = message_text.strip()
    if len(snippet) > 1500:
        snippet = snippet[:1500] + "…"
    safe_text = html.escape(snippet)

    lines = [
        f"🎯 <b>عميل محتمل جديد!</b> — الدقة: <b>{html.escape(result.confidence)}</b>",
        f"📂 <b>التصنيف:</b> {categories_str}",
        f"🔑 <b>الكلمات المطابقة:</b> {keywords_str}",
        f"👥 <b>المجموعة:</b> {safe_chat}",
        f"👤 <b>المرسل:</b> {sender_display}",
    ]
    if account_label:
        lines.append(f"📲 <b>الحساب المراقب:</b> {html.escape(account_label)}")
    lines.extend(
        [
            f"🕒 <b>الوقت:</b> {ts}",
            "",
            "💬 <b>نص الرسالة:</b>",
            f"<blockquote>{safe_text}</blockquote>",
        ]
    )

    if message_link:
        lines.append("")
        lines.append(f'🔗 <a href="{html.escape(message_link)}">فتح الرسالة مباشرة</a>')

    if sender_username:
        lines.append(f'✉️ <a href="https://t.me/{html.escape(sender_username)}">مراسلة العميل</a>')
    elif sender_id:
        lines.append(f'✉️ <a href="tg://user?id={sender_id}">فتح حساب العميل</a>')

    return "\n".join(lines)


def build_alert_markup(
    *,
    alert_id: int,
    chat_id: int,
    message_link: str | None,
    sender_username: str | None,
    handled: bool = False,
) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    links_row: list[dict[str, str]] = []
    if message_link:
        links_row.append({"text": "🔗 فتح الرسالة", "url": message_link})
    if sender_username:
        links_row.append({"text": "✉️ مراسلة العميل", "url": f"https://t.me/{sender_username}"})
    if links_row:
        rows.append(links_row)

    done_label = "✅ تم التواصل ✓" if handled else "✅ تم التواصل"
    done_data = f"undone:{alert_id}:{chat_id}" if handled else f"done:{alert_id}:{chat_id}"
    rows.append(
        [
            {"text": done_label, "callback_data": done_data},
            {"text": "🔇 تجاهل المجموعة", "callback_data": f"mute:{chat_id}"},
        ]
    )
    rows.append([{"text": "📋 رد سريع جاهز", "callback_data": f"tpl:{alert_id}"}])
    return {"inline_keyboard": rows}


class AlertNotifier:
    def __init__(self, client: TelegramClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self.alert_bot_chat_id = settings.alert_bot_chat_id.strip()
        self._http: httpx.AsyncClient | None = None

    @property
    def use_alert_bot(self) -> bool:
        return bool(self.settings.alert_bot_token and self.alert_bot_chat_id)

    def set_alert_bot_chat_id(self, chat_id: str | int) -> None:
        self.alert_bot_chat_id = str(chat_id).strip()

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(10.0, connect=5.0),
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )
        return self._http

    async def send_alert(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        if self.use_alert_bot:
            sent = await self._send_via_bot(html_text, reply_markup=reply_markup)
            if sent:
                return True
            logger.warning("تعذر الإرسال عبر بوت التنبيهات، سيتم الإرسال إلى ALERT_TARGET كبديل.")

        await self.client.send_message(
            self.settings.alert_target,
            html_text,
            parse_mode="html",
            link_preview=False,
        )
        return False

    async def send_bot_message(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        if not self.use_alert_bot:
            return False
        return await self._send_via_bot(html_text, reply_markup=reply_markup)

    async def _send_via_bot(
        self,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        url = f"https://api.telegram.org/bot{self.settings.alert_bot_token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self.alert_bot_chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        try:
            http = await self._get_http()
            resp = await http.post(url, json=payload)
            if resp.status_code == 200 and resp.json().get("ok"):
                return True
            logger.error("خطأ من Telegram Bot API (%s): %s", resp.status_code, resp.text)
            return False
        except Exception as exc:
            logger.exception("فشل إرسال التنبيه عبر بوت Telegram: %s", exc)
            return False

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
