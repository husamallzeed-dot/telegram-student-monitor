from __future__ import annotations

import html
import logging
from datetime import datetime
from typing import Any

import httpx
from telethon import TelegramClient

from config import Settings
from matcher import MatchResult
from ui import LUX_DIVIDER, LUX_RULE, format_yemen_time, score_bar

logger = logging.getLogger(__name__)

DIVIDER = LUX_DIVIDER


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
    ts = format_yemen_time(timestamp)
    safe_chat = html.escape(chat_title or "مجموعة غير معروفة")
    safe_sender = html.escape(sender_name or "مستخدم")

    if sender_username:
        sender_display = f"{safe_sender} (@{html.escape(sender_username)})"
    elif sender_id:
        sender_display = f'<a href="tg://user?id={sender_id}">{safe_sender}</a>'
    else:
        sender_display = safe_sender

    categories_str = html.escape(" · ".join(result.categories))
    keywords_list: list[str] = []
    for item in result.strong_phrases + result.keywords:
        if item not in keywords_list:
            keywords_list.append(item)
    keywords_chips = (
        " ".join(f"<code>{html.escape(k)}</code>" for k in keywords_list[:6])
        if keywords_list
        else "—"
    )

    snippet = message_text.strip()
    if len(snippet) > 1200:
        snippet = snippet[:1200] + "…"
    safe_text = html.escape(snippet)

    if "عالية" in result.confidence:
        headline = "✦ <b>فرصة ذهبية · دقة عالية</b>"
    elif "متوسطة" in result.confidence:
        headline = "◆ <b>طلب واعد · دقة متوسطة</b>"
    else:
        headline = "◇ <b>إشارة طلب · يُفضّل التحقق</b>"

    lines = [
        headline,
        f"<i>قوة الإشارة</i>  <code>{html.escape(score_bar(result.score))}</code>   ·   {categories_str}",
        LUX_RULE,
        f"<blockquote>{safe_text}</blockquote>",
        DIVIDER,
        f"✦ <b>الإشارات</b>   {keywords_chips}",
        f"◆ <b>المجموعة</b>   {safe_chat}",
        f"◆ <b>المرسل</b>   {sender_display}",
    ]
    if result.link_types:
        from matcher import LINK_LABELS
        labels = "، ".join(dict.fromkeys(LINK_LABELS.get(k, k) for k in result.link_types))
        lines.append(f"◆ <b>نوع الرابط</b>   {html.escape(labels)}")
    if show_reason and result.reason:
        lines.append(f"◆ <b>سبب الالتقاط</b>   {html.escape(result.reason)}")
    if account_label:
        lines.append(f"◆ <b>عبر الحساب</b>   {html.escape(account_label)}")
    lines.append(f"◆ <b>الوقت</b>   {ts} <i>(اليمن)</i>")

    if not message_link and not sender_username and sender_id:
        lines.append(f'\n✉️ <a href="tg://user?id={sender_id}">فتح حساب العميل</a>')
    elif message_link and not sender_username and sender_id:
        lines.append(
            f'\n🔗 <a href="{html.escape(message_link)}">فتح الرسالة</a>  ·  '
            f'<a href="tg://user?id={sender_id}">حساب العميل</a>'
        )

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
        links_row.append({"text": "✦ فتح الرسالة", "url": message_link})
    if sender_username:
        links_row.append({"text": "✉ مراسلة العميل", "url": f"https://t.me/{sender_username}"})
    if links_row:
        rows.append(links_row)

    done_label = "✓ تم التواصل" if handled else "○ تم التواصل"
    done_data = f"undone:{alert_id}:{chat_id}" if handled else f"done:{alert_id}:{chat_id}"
    rows.append(
        [
            {"text": done_label, "callback_data": done_data},
            {"text": "كتم المجموعة", "callback_data": f"mute:{chat_id}"},
        ]
    )
    rows.append(
        [
            {"text": "✦ ردّ جاهز", "callback_data": f"tpl:{alert_id}"},
            {"text": "◆ اللوحة", "callback_data": "menu"},
        ]
    )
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
        fallback_client: TelegramClient | None = None,
    ) -> bool:
        if self.use_alert_bot:
            sent = await self._send_via_bot(html_text, reply_markup=reply_markup)
            if sent:
                return True
            logger.warning("تعذر الإرسال عبر بوت التنبيهات، سيتم الإرسال إلى ALERT_TARGET كبديل.")

        # Primary first; if it is down, the account that caught the lead can
        # still deliver the alert instead of losing it.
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
            resp = await http.post(url, json=payload)
            if resp.status_code == 200 and resp.json().get("ok"):
                return True
            logger.error("خطأ من Telegram Bot API (%s): %s", resp.status_code, resp.text)
            return False
        except Exception as exc:
            err_text = str(exc)
            if self.settings.alert_bot_token:
                err_text = err_text.replace(self.settings.alert_bot_token, "***")
            logger.exception("فشل إرسال التنبيه عبر بوت Telegram: %s", err_text)
            return False

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
