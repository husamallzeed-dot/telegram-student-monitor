from __future__ import annotations

import html
import logging
from datetime import datetime, timezone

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
        f"🕒 <b>الوقت:</b> {ts}",
        "",
        "💬 <b>نص الرسالة:</b>",
        f"<blockquote>{safe_text}</blockquote>",
    ]

    if message_link:
        lines.append("")
        lines.append(f'🔗 <a href="{html.escape(message_link)}">فتح الرسالة مباشرة</a>')

    if sender_username:
        lines.append(f'✉️ <a href="https://t.me/{html.escape(sender_username)}">مراسلة العميل</a>')
    elif sender_id:
        lines.append(f'✉️ <a href="tg://user?id={sender_id}">فتح حساب العميل</a>')

    return "\n".join(lines)


class AlertNotifier:
    def __init__(self, client: TelegramClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self._http: httpx.AsyncClient | None = None

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=15.0)
        return self._http

    async def send_alert(self, html_text: str) -> None:
        if self.settings.use_alert_bot:
            sent = await self._send_via_bot(html_text)
            if sent:
                return
            logger.warning("تعذر الإرسال عبر بوت التنبيهات، سيتم الإرسال إلى ALERT_TARGET كبديل.")

        await self.client.send_message(
            self.settings.alert_target,
            html_text,
            parse_mode="html",
            link_preview=False,
        )

    async def _send_via_bot(self, html_text: str) -> bool:
        url = f"https://api.telegram.org/bot{self.settings.alert_bot_token}/sendMessage"
        payload = {
            "chat_id": self.settings.alert_bot_chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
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
