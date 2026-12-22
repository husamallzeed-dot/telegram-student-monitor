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

from notifier import build_alert_markup

if TYPE_CHECKING:
    from main import StudentMonitorApp

logger = logging.getLogger("student_monitor.bot")

DEFAULT_REPLY_TEMPLATE = (
    "السلام عليكم ورحمة الله وبركاته، اطّلعت على طلبك وأقدر أساعدك بإذن الله. "
    "ممكن ترسل التفاصيل والموعد المطلوب؟"
)

ACCOUNTS_DIR = Path("accounts")
PENDING_TIMEOUT_SECONDS = 300  # 5 minutes


def main_menu_markup(paused: bool) -> dict[str, Any]:
    pause_btn = (
        {"text": "▶️ استئناف المراقبة", "callback_data": "resume"}
        if paused
        else {"text": "⏸ إيقاف مؤقت", "callback_data": "pause_menu"}
    )
    return {
        "inline_keyboard": [
            [
                {"text": "📊 الحالة والنشاط", "callback_data": "status"},
                {"text": "📈 ملخص اليوم", "callback_data": "summary"},
            ],
            [
                {"text": "➕ إضافة كلمة", "callback_data": "add_kw"},
                {"text": "🗑 حذف كلمة", "callback_data": "del_kw"},
            ],
            [
                {"text": "🔑 الكلمات الحالية", "callback_data": "keywords"},
                {"text": "🚫 استبعاد عبارة", "callback_data": "add_ex"},
            ],
            [
                {"text": "🧪 اختبار رسالة", "callback_data": "test_msg"},
                {"text": "👥 المجموعات", "callback_data": "groups"},
            ],
            [
                {"text": "📱 الحسابات / إضافة رقم ثاني", "callback_data": "accounts"},
            ],
            [
                pause_btn,
                {"text": "⚙️ إعدادات النشاط", "callback_data": "settings"},
            ],
        ]
    }


def cancel_markup() -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": "❌ إلغاء", "callback_data": "cancel"}]]}


def back_menu_markup() -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": "🔙 القائمة الرئيسية", "callback_data": "menu"}]]}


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


@dataclass
class PendingFlow:
    step: str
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
        self._stop_event = asyncio.Event()
        self._pending: PendingFlow | None = None

    def set_owner_chat_id(self, chat_id: str | int) -> None:
        self.owner_chat_id = str(chat_id).strip()

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(35.0, connect=8.0),
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
            )
        return self._http

    async def _api(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            http = await self._get_http()
            resp = await http.post(f"{self.base_url}/{method}", json=payload or {})
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                return data
            # Ignore harmless "message is not modified"
            desc = str(data.get("description", ""))
            if "message is not modified" in desc.lower():
                return data
            logger.warning("Bot API %s failed (%s): %s", method, resp.status_code, desc)
            return None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            err_text = str(exc)
            if self.token:
                err_text = err_text.replace(self.token, "***")
            logger.warning("Bot API %s error: %s", method, err_text)
            return None

    async def send(
        self,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {
            "chat_id": self.owner_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self._api("sendMessage", payload)

    async def edit(
        self,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": self.owner_chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        await self._api("editMessageText", payload)

    async def edit_reply_markup(
        self,
        message_id: int,
        reply_markup: dict[str, Any],
    ) -> None:
        await self._api(
            "editMessageReplyMarkup",
            {
                "chat_id": self.owner_chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
        )

    async def delete_msg(self, message_id: int) -> None:
        await self._api(
            "deleteMessage",
            {"chat_id": self.owner_chat_id, "message_id": message_id},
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

    async def _clear_pending(self, *, remove_temp_session: bool = False) -> None:
        if self._pending is None:
            return
        flow = self._pending
        self._pending = None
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
            {"command": "menu", "description": "فتح لوحة التحكم بالأزرار"},
            {"command": "status", "description": "عرض حالة المراقبة والنشاط"},
            {"command": "summary", "description": "ملخص عملاء آخر 24 ساعة"},
            {"command": "keywords", "description": "عرض الكلمات المفتاحية الحالية"},
            {"command": "groups", "description": "عرض المجموعات المراقبة"},
            {"command": "accounts", "description": "إدارة الحسابات / إضافة رقم ثاني"},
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
        acc_count = len(self.app.accounts)
        msg = (
            "✅ <b>بوت مراقبة عملاء الطلاب يعمل الآن!</b>\n\n"
            f"📲 <b>الحسابات النشطة:</b> {acc_count}\n"
            "⚡ <b>الوضع السريع:</b> مفعّل (فلترة قبل جلب البيانات)\n"
            "يمكنك التحكم في كل شيء مباشرة من الأزرار بالأسفل:"
        )
        sent = await self.send(msg, reply_markup=main_menu_markup(self.app.storage.is_paused()))
        if sent is not None:
            return True, ""
        return False, await self.get_bot_username()

    async def run(self) -> None:
        logger.info("تم تشغيل لوحة التحكم التفاعلية داخل بوت التنبيهات.")
        await self._api("deleteWebhook", {"drop_pending_updates": False})
        while not self._stop_event.is_set():
            if self._pending and self._pending.expired():
                await self._clear_pending(remove_temp_session=True)
                await self.send("⌛ انتهت مهلة العملية السابقة وتم إلغاؤها تلقائياً.")

            data = await self._api(
                "getUpdates",
                {
                    "offset": self._offset,
                    "timeout": 25,
                    "allowed_updates": ["message", "callback_query"],
                },
            )
            if not data:
                await asyncio.sleep(3)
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
        await self._clear_pending(remove_temp_session=True)
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # --- Render screens ---
    def _build_status_text(self) -> str:
        stats = self.app.storage.get_stats()
        paused = self.app.storage.is_paused()
        pause_until = self.app.storage.get_pause_until()
        if paused and pause_until:
            rem = _format_duration((pause_until - datetime.now(timezone.utc)).total_seconds())
            state_str = f"⏸ متوقف مؤقتاً (يستأنف خلال {rem})"
        elif paused:
            state_str = "⏸ متوقف مؤقتاً"
        else:
            state_str = "🟢 يعمل ويراقب بنشاط"

        uptime = _format_duration(time.monotonic() - self.app.started_monotonic)
        last_msg_str = "لم تصل بعد"
        if self.app.last_message_monotonic > 0:
            ago = _format_duration(time.monotonic() - self.app.last_message_monotonic)
            last_msg_str = f"قبل {ago}"

        avg_ms = (
            (self.app.total_match_ms / self.app.messages_scanned)
            if self.app.messages_scanned
            else 0.0
        )
        muted_count = len(self.app.storage.get_excluded_chat_ids()) + len(
            self.app.settings.excluded_chat_ids
        )
        mode_str = "مجموعات محددة" if self.app.settings.monitor_mode == "whitelist" else "كل المجموعات"

        return (
            f"📊 <b>الحالة والنشاط</b>\n\n"
            f"• <b>الحالة:</b> {state_str}\n"
            f"• <b>مدة التشغيل:</b> {uptime}\n"
            f"• <b>الحسابات المتصلة:</b> {len(self.app.accounts)}\n"
            f"• <b>وضع المراقبة:</b> {mode_str}\n"
            f"• <b>رسائل مفحوصة:</b> {self.app.messages_scanned}\n"
            f"• <b>متوسط سرعة الفحص:</b> {avg_ms:.2f} مللي ثانية ⚡\n"
            f"• <b>آخر رسالة وصلت:</b> {last_msg_str}\n"
            f"• <b>تنبيهات اليوم:</b> {stats['today']} (تم التواصل: {stats['handled_today']})\n"
            f"• <b>إجمالي التنبيهات:</b> {stats['total']}\n"
            f"• <b>تصنيفات الكلمات:</b> {len(self.app.matcher.categories)}\n"
            f"• <b>عبارات الاستبعاد:</b> {len(self.app.matcher.exclude_words)}\n"
            f"• <b>مجموعات متجاهلة:</b> {muted_count}"
        )

    def _build_summary_text(self) -> str:
        s = self.app.storage.get_daily_summary(hours=24)
        lines = [
            "📈 <b>ملخص آخر 24 ساعة</b>\n",
            f"• <b>العملاء الملتقطون:</b> {s['count']}",
            f"• <b>تم التواصل معهم:</b> {s['handled']}",
        ]
        if s["top_categories"]:
            cats = " • ".join(f"{html.escape(c)} ({n})" for c, n in s["top_categories"])
            lines.append(f"• <b>أكثر التصنيفات:</b> {cats}")
        if s["top_groups"]:
            lines.append("\n👥 <b>أنشط المجموعات:</b>")
            for g, n in s["top_groups"]:
                lines.append(f"  - {html.escape(g)} ({n})")

        recent = self.app.storage.get_recent_alerts(limit=5)
        if recent:
            lines.append("\n🕒 <b>آخر 5 عملاء:</b>")
            for r in recent:
                mark = "✅" if r.get("handled") else "🆕"
                chat = html.escape((r.get("chat_title") or "مجموعة")[:28])
                cats = html.escape((r.get("categories") or "")[:24])
                link = r.get("message_link")
                if link:
                    lines.append(f'  {mark} <a href="{html.escape(link)}">{chat}</a> — {cats}')
                else:
                    lines.append(f"  {mark} {chat} — {cats}")
        else:
            lines.append("\nلا توجد تنبيهات مسجّلة في آخر 24 ساعة.")
        return "\n".join(lines)

    def _build_settings_markup(self) -> tuple[str, dict[str, Any]]:
        comp = self.app.matcher.ignore_competitor_ads
        chans = self.app.get_monitor_channels()
        daily = self.app.storage.get_bool_state("daily_summary", True)
        min_len = self.app.get_min_message_length()
        dedup_h = self.app.get_dedup_hours()
        muted_cnt = len(self.app.storage.list_excluded_chats())

        text = (
            "⚙️ <b>إعدادات النشاط والسرعة</b>\n\n"
            f"• <b>فلترة إعلانات المنافسين:</b> {'✅ مفعّلة' if comp else '❌ معطّلة'}\n"
            f"• <b>مراقبة القنوات:</b> {'✅ مفعّلة' if chans else '❌ مجموعات فقط'}\n"
            f"• <b>ملخص يومي تلقائي (9م بتوقيت اليمن):</b> {'✅ مفعّل' if daily else '❌ معطّل'}\n"
            f"• <b>أقل طول للرسالة:</b> {min_len} حروف\n"
            f"• <b>منع التكرار:</b> خلال {dedup_h} ساعة\n"
            f"• <b>مجموعات مكتومة من الأزرار:</b> {muted_cnt}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {
                        "text": f"فلترة المنافسين: {'✅' if comp else '❌'}",
                        "callback_data": "tog_comp",
                    },
                    {
                        "text": f"القنوات: {'✅' if chans else '❌'}",
                        "callback_data": "tog_chans",
                    },
                ],
                [
                    {
                        "text": f"ملخص يومي: {'✅' if daily else '❌'}",
                        "callback_data": "tog_daily",
                    },
                    {"text": f"أقل طول: {min_len}", "callback_data": "cyc_len"},
                ],
                [
                    {"text": f"منع التكرار: {dedup_h}س", "callback_data": "cyc_dedup"},
                    {"text": "📋 تعديل الرد السريع", "callback_data": "set_tpl"},
                ],
                [
                    {"text": f"🔇 المكتومة ({muted_cnt})", "callback_data": "muted_list"},
                    {"text": "🔄 إعادة تحميل الكلمات", "callback_data": "reload_kw"},
                ],
                [
                    {"text": "🔔 إرسال تنبيه تجريبي", "callback_data": "test_alert"},
                    {"text": "🔙 القائمة الرئيسية", "callback_data": "menu"},
                ],
            ]
        }
        return text, markup

    def _build_accounts_view(self) -> tuple[str, dict[str, Any]]:
        lines = ["📱 <b>إدارة حسابات تليجرام المراقبة</b>\n"]
        rows: list[list[dict[str, str]]] = []
        for acc in self.app.accounts.values():
            connected = acc.client.is_connected()
            badge = "🟢" if connected else "🔴"
            kind = "أساسي" if acc.is_primary else "إضافي"
            uname = f"@{acc.username}" if acc.username else "بدون معرف"
            lines.append(
                f"{badge} <b>{html.escape(acc.label)}</b> ({kind})\n"
                f"   {html.escape(acc.display_name)} | {html.escape(uname)} | <code>{acc.user_id or '-'}</code>"
            )
            if not acc.is_primary and acc.db_id is not None:
                rows.append(
                    [
                        {
                            "text": f"🗑 حذف {acc.label}",
                            "callback_data": f"rm_acc:{acc.db_id}",
                        }
                    ]
                )
        lines.append("\n💡 <i>إضافة رقم ثاني يتيح لك مراقبة مجموعات إضافية أو حماية حسابك الأساسي — مع منع تكرار التنبيهات بين الحسابين تلقائياً!</i>")
        rows.append([{"text": "➕ إضافة رقم ثاني", "callback_data": "acc_add"}])
        rows.append([{"text": "🔙 القائمة الرئيسية", "callback_data": "menu"}])
        return "\n".join(lines), {"inline_keyboard": rows}

    # --- Callback handlers ---
    async def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = cb.get("id", "")
        msg = cb.get("message") or {}
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        from_id = str((cb.get("from") or {}).get("id", ""))
        if chat_id != self.owner_chat_id and from_id != self.owner_chat_id:
            logger.warning(
                "تم تجاهل ضغطة زر من chat_id=%s / from_id=%s (المالك المتوقع=%s).",
                chat_id,
                from_id,
                self.owner_chat_id,
            )
            return
        data = cb.get("data", "")
        msg_id = msg.get("message_id")

        # Alert-attached buttons
        if data.startswith("done:") or data.startswith("undone:"):
            parts = data.split(":")
            if len(parts) == 3:
                is_done = parts[0] == "done"
                alert_id = int(parts[1])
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
                await self.answer_cb(cb_id, "تم التحديث ✅" if is_done else "تمت إعادة التحديد")
            return

        if data.startswith("mute:"):
            target_chat_id = int(data.split(":", 1)[1])
            real_title = self.app.storage.get_latest_chat_title(target_chat_id)
            self.app.storage.add_excluded_chat(
                target_chat_id,
                title=real_title or f"مجموعة {target_chat_id}",
            )
            await self.answer_cb(cb_id, "🔇 تم تجاهل هذه المجموعة ولن تصلك تنبيهاتها.", show_alert=True)
            return

        if data.startswith("tpl:"):
            tpl = self.app.storage.get_state("reply_template", DEFAULT_REPLY_TEMPLATE)
            await self.answer_cb(cb_id)
            await self.send(
                "📋 <b>اضغط على النص لنسخه ثم أرسله للعميل يدوياً:</b>\n\n"
                f"<code>{html.escape(tpl)}</code>"
            )
            return

        # Menu navigation
        await self.answer_cb(cb_id)
        if data == "cancel":
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                "❌ تم إلغاء العملية.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
            return

        if data == "menu":
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                "🤖 <b>لوحة تحكم مراقب عملاء الطلاب</b>\nاختر الإجراء المطلوب:",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        elif data == "status":
            await self.send(
                self._build_status_text(),
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        elif data == "summary":
            await self.send(self._build_summary_text(), reply_markup=back_menu_markup())
        elif data == "keywords":
            await self._send_keywords()
        elif data == "groups":
            await self._send_groups()
        elif data == "add_kw":
            await self._clear_pending(remove_temp_session=True)
            cats = list(self.app.matcher.categories.keys())
            cat_rows: list[list[dict[str, str]]] = []
            row: list[dict[str, str]] = []
            for c in cats[:12]:
                cb_data = f"kwcat:{c}"
                if len(cb_data.encode("utf-8")) > 64:
                    continue
                row.append({"text": c, "callback_data": cb_data})
                if len(row) == 2:
                    cat_rows.append(row)
                    row = []
            if row:
                cat_rows.append(row)
            cat_rows.append([{"text": "❌ إلغاء", "callback_data": "cancel"}])
            self._pending = PendingFlow(step="add_kw", data={"category": "مخصصة"})
            await self.send(
                "➕ <b>إضافة كلمة مفتاحية جديدة</b>\n\n"
                "اختر تصنيفاً من الأزرار بالأسفل أو أرسل الكلمة مباشرة (ستُضاف إلى «مخصصة»)،\n"
                "ويمكنك أيضاً الكتابة بصيغة: <code>التصنيف: الكلمة</code>",
                reply_markup={"inline_keyboard": cat_rows},
            )
        elif data.startswith("kwcat:"):
            cat = data.split(":", 1)[1]
            self._pending = PendingFlow(step="add_kw", data={"category": cat})
            await self.send(
                f"✍️ أرسل الكلمة المفتاحية المراد إضافتها إلى تصنيف <b>{html.escape(cat)}</b>:",
                reply_markup=cancel_markup(),
            )
        elif data == "del_kw":
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="del_kw")
            await self.send("🗑 أرسل الكلمة التي تريد حذفها:", reply_markup=cancel_markup())
        elif data == "add_ex":
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="add_ex")
            await self.send(
                "🚫 أرسل العبارة الإعلانية التي تريد استبعادها (لإعلانات المنافسين):",
                reply_markup=cancel_markup(),
            )
        elif data == "test_msg":
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="test_msg")
            await self.send(
                "🧪 أرسل نص أي رسالة لاختبار هل سيُرسل لها تنبيه أم لا ولماذا:",
                reply_markup=cancel_markup(),
            )
        elif data == "set_tpl":
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="set_tpl")
            current = self.app.storage.get_state("reply_template", DEFAULT_REPLY_TEMPLATE)
            await self.send(
                "📋 <b>تعديل نص الرد السريع</b>\n\n"
                f"النص الحالي:\n<code>{html.escape(current)}</code>\n\n"
                "أرسل النص الجديد الآن:",
                reply_markup=cancel_markup(),
            )
        elif data == "pause_menu":
            await self.send(
                "⏸ <b>اختر مدة الإيقاف المؤقت:</b>",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {"text": "⏸ ساعة", "callback_data": "pause:1"},
                            {"text": "⏸ 3 ساعات", "callback_data": "pause:3"},
                        ],
                        [
                            {"text": "⏸ 8 ساعات", "callback_data": "pause:8"},
                            {"text": "⏸ إيقاف مفتوح", "callback_data": "pause:0"},
                        ],
                        [{"text": "🔙 إلغاء", "callback_data": "menu"}],
                    ]
                },
            )
        elif data.startswith("pause:"):
            hours = int(data.split(":", 1)[1])
            if hours > 0:
                until = datetime.now(timezone.utc) + timedelta(hours=hours)
                self.app.storage.set_pause_until(until)
                await self.send(
                    f"⏸ تم إيقاف المراقبة لمدة <b>{hours} ساعة</b> وسيتم الاستئناف تلقائياً بعدها.",
                    reply_markup=main_menu_markup(True),
                )
            else:
                self.app.storage.set_paused(True)
                await self.send(
                    "⏸ تم إيقاف المراقبة مؤقتاً حتى تضغط «استئناف».",
                    reply_markup=main_menu_markup(True),
                )
        elif data == "resume":
            self.app.storage.set_paused(False)
            await self.send(
                "🟢 تم استئناف المراقبة الآن!",
                reply_markup=main_menu_markup(False),
            )
        elif data == "settings":
            text, markup = self._build_settings_markup()
            await self.send(text, reply_markup=markup)
        elif data == "tog_comp":
            new_val = not self.app.matcher.ignore_competitor_ads
            self.app.matcher.ignore_competitor_ads = new_val
            self.app.storage.set_bool_state("ignore_competitor_ads", new_val)
            text, markup = self._build_settings_markup()
            if msg_id:
                await self.edit(msg_id, text, reply_markup=markup)
        elif data == "tog_chans":
            new_val = not self.app.get_monitor_channels()
            self.app.storage.set_bool_state("monitor_channels", new_val)
            text, markup = self._build_settings_markup()
            if msg_id:
                await self.edit(msg_id, text, reply_markup=markup)
        elif data == "tog_daily":
            new_val = not self.app.storage.get_bool_state("daily_summary", True)
            self.app.storage.set_bool_state("daily_summary", new_val)
            text, markup = self._build_settings_markup()
            if msg_id:
                await self.edit(msg_id, text, reply_markup=markup)
        elif data == "cyc_len":
            choices = [5, 10, 15, 20]
            cur = self.app.get_min_message_length()
            nxt = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else 10
            self.app.storage.set_state("min_message_length", str(nxt))
            text, markup = self._build_settings_markup()
            if msg_id:
                await self.edit(msg_id, text, reply_markup=markup)
        elif data == "cyc_dedup":
            choices = [6, 12, 24, 48]
            cur = self.app.get_dedup_hours()
            nxt = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else 24
            self.app.storage.set_state("dedup_hours", str(nxt))
            text, markup = self._build_settings_markup()
            if msg_id:
                await self.edit(msg_id, text, reply_markup=markup)
        elif data == "muted_list":
            muted = self.app.storage.list_excluded_chats()
            if not muted:
                await self.send("لا توجد مجموعات مكتومة من الأزرار.", reply_markup=back_menu_markup())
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
            rows.append([{"text": "🔙 رجوع", "callback_data": "settings"}])
            await self.send(
                "🔇 <b>المجموعات المتجاهلة:</b>\nاضغط على أي مجموعة لإعادة مراقبتها:",
                reply_markup={"inline_keyboard": rows},
            )
        elif data.startswith("unmute:"):
            cid = int(data.split(":", 1)[1])
            self.app.storage.remove_excluded_chat(cid)
            await self.send(
                f"🔊 تمت إعادة تفعيل مراقبة المجموعة <code>{cid}</code>.",
                reply_markup=back_menu_markup(),
            )
        elif data == "reload_kw":
            self.app.matcher.load()
            await self.send(
                "🔄 تم إعادة تحميل <code>keywords.json</code> وإعادة تجهيز الفلتر السريع.",
                reply_markup=back_menu_markup(),
            )
        elif data == "test_alert":
            await self.send(
                "🔔 <b>تنبيه تجريبي بصوت!</b>\nإذا وصلك هذا الإشعار بصوت، فالبوت يعمل بشكل ممتاز.",
                reply_markup=back_menu_markup(),
            )
        elif data == "accounts":
            text, markup = self._build_accounts_view()
            await self.send(text, reply_markup=markup)
        elif data == "acc_add":
            await self._clear_pending(remove_temp_session=True)
            self._pending = PendingFlow(step="acc_phone")
            await self.send(
                "📱 <b>إضافة رقم تليجرام ثاني للمراقبة</b>\n\n"
                "أرسل رقم الهاتف مع رمز الدولة مثل: <code>+9677XXXXXXXX</code>\n"
                "🔒 <i>الأمان: سيتم حذف رسالة كود التحقق وكلمة المرور من الدردشة فوراً بعد قراءتها، ويُحفظ الحساب محلياً على جهازك فقط.</i>",
                reply_markup=cancel_markup(),
            )
        elif data.startswith("rm_acc:"):
            acc_id = int(data.split(":", 1)[1])
            removed = await self.app.remove_secondary_account(acc_id)
            if removed:
                await self.send("🗑 تم فصل وحذف الحساب الإضافي بنجاح.")
            else:
                await self.send("⚠️ لم يتم العثور على هذا الحساب.")
            text, markup = self._build_accounts_view()
            await self.send(text, reply_markup=markup)

    # --- Message handlers ---
    async def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        incoming_chat_id = str(chat.get("id", ""))
        if incoming_chat_id != self.owner_chat_id:
            logger.warning(
                "تم تجاهل رسالة للبوت من chat_id=%s (المالك المتوقع=%s).",
                incoming_chat_id,
                self.owner_chat_id,
            )
            return
        msg_id = msg.get("message_id", 0)
        text = (msg.get("text") or "").strip()
        if not text:
            return

        # Global cancel or slash commands
        low = text.lower()
        if low == "/cancel":
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                "❌ تم الإلغاء.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
            return

        if text.startswith("/") and not (
            self._pending and self._pending.step in {"acc_2fa", "test_msg", "set_tpl"}
        ):
            await self._clear_pending(remove_temp_session=True)
            await self._handle_slash_command(text)
            return

        # Active interactive flow
        if self._pending is not None:
            if self._pending.expired():
                await self._clear_pending(remove_temp_session=True)
                await self.send("⌛ انتهت مهلة العملية السابقة.")
                return
            await self._handle_pending_input(text, msg_id)
            return

        await self.send(
            "استخدم الأزرار بالأسفل للتحكم السريع في البوت:",
            reply_markup=main_menu_markup(self.app.storage.is_paused()),
        )

    async def _handle_slash_command(self, text: str) -> None:
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@", 1)[0]
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd in {"/start", "/menu", "/help"}:
            await self.send(
                "🤖 <b>لوحة تحكم مراقب عملاء الطلاب</b>\n"
                "يمكنك إدارة الكلمات، إضافة رقم ثاني، ومتابعة النشاط من هنا مباشرة:",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        elif cmd == "/status":
            await self.send(
                self._build_status_text(),
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        elif cmd == "/summary":
            await self.send(self._build_summary_text(), reply_markup=back_menu_markup())
        elif cmd == "/keywords":
            await self._send_keywords()
        elif cmd == "/groups":
            await self._send_groups()
        elif cmd == "/accounts":
            t, m = self._build_accounts_view()
            await self.send(t, reply_markup=m)
        elif cmd == "/pause":
            self.app.storage.set_paused(True)
            await self.send("⏸ تم إيقاف المراقبة مؤقتاً.", reply_markup=main_menu_markup(True))
        elif cmd == "/resume":
            self.app.storage.set_paused(False)
            await self.send("🟢 تم استئناف المراقبة.", reply_markup=main_menu_markup(False))
        elif cmd == "/add":
            if not arg:
                self._pending = PendingFlow(step="add_kw", data={"category": "مخصصة"})
                await self.send("✍️ أرسل الكلمة لإضافتها:", reply_markup=cancel_markup())
                return
            await self._do_add_keyword(arg, "مخصصة")
        elif cmd == "/del":
            if not arg:
                self._pending = PendingFlow(step="del_kw")
                await self.send("🗑 أرسل الكلمة لحذفها:", reply_markup=cancel_markup())
                return
            await self._do_del_keyword(arg)
        elif cmd == "/exclude":
            if not arg:
                self._pending = PendingFlow(step="add_ex")
                await self.send("🚫 أرسل العبارة لاستبعادها:", reply_markup=cancel_markup())
                return
            await self._do_add_exclude(arg)
        elif cmd == "/test":
            if not arg:
                self._pending = PendingFlow(step="test_msg")
                await self.send("🧪 أرسل نص الرسالة للاختبار:", reply_markup=cancel_markup())
                return
            await self._do_test_message(arg)
        else:
            await self.send(
                "أمر غير معروف. استخدم القائمة:",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )

    async def _handle_pending_input(self, text: str, msg_id: int) -> None:
        flow = self._pending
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
        elif step == "test_msg":
            self._pending = None
            await self._do_test_message(text)
        elif step == "set_tpl":
            self._pending = None
            self.app.storage.set_state("reply_template", text.strip())
            await self.send(
                "✅ تم تحديث نص الرد السريع بنجاح.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        elif step == "acc_phone":
            await self._handle_acc_phone(text)
        elif step == "acc_code":
            if msg_id:
                await self.delete_msg(msg_id)
            await self._handle_acc_code(text)
        elif step == "acc_2fa":
            if msg_id:
                await self.delete_msg(msg_id)
            await self._handle_acc_2fa(text)

    # --- Actions ---
    async def _do_add_keyword(self, raw: str, default_cat: str) -> None:
        if ":" in raw:
            cat, word = raw.split(":", 1)
            category, keyword = cat.strip() or default_cat, word.strip()
        else:
            category, keyword = default_cat, raw.strip()
        if self.app.matcher.add_keyword(keyword, category=category):
            await self.send(
                f"✅ تمت إضافة <b>{html.escape(keyword)}</b> إلى تصنيف <b>{html.escape(category)}</b> وتحديث الفلتر فوراً.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        else:
            await self.send(
                "ℹ️ هذه الكلمة موجودة مسبقاً أو غير صالحة.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )

    async def _do_del_keyword(self, raw: str) -> None:
        removed = self.app.matcher.remove_keyword(raw)
        if removed:
            await self.send(
                f"🗑 تم حذف <b>{html.escape(raw)}</b> من: {html.escape('، '.join(removed))}.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        else:
            await self.send(
                "⚠️ لم يتم العثور على هذه الكلمة.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )

    async def _do_add_exclude(self, raw: str) -> None:
        if self.app.matcher.add_exclude(raw):
            await self.send(
                f"🚫 تمت إضافة عبارة الاستبعاد: <b>{html.escape(raw)}</b>",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        else:
            await self.send(
                "ℹ️ هذه العبارة موجودة مسبقاً.",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )

    async def _do_test_message(self, raw: str) -> None:
        t0 = time.perf_counter()
        res = self.app.matcher.match(raw, min_length=self.app.get_min_message_length())
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if res.matched:
            await self.send(
                f"✅ <b>مطابقة!</b> ({elapsed_ms:.2f} مللي ثانية)\n"
                f"الدقة: <b>{html.escape(res.confidence)}</b>\n"
                f"التصنيف: {html.escape(' • '.join(res.categories))}\n"
                f"الكلمات: {html.escape('، '.join(res.strong_phrases + res.keywords))}\n"
                f"كلمات الطلب: {html.escape('، '.join(res.intent_words) or 'عبارة قوية مباشرة')}",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )
        else:
            reason = html.escape(res.excluded_reason or "لا توجد كلمات طلب/خدمة مطابقة")
            await self.send(
                f"❌ <b>لن يتم إرسال تنبيه.</b> ({elapsed_ms:.2f} مللي ثانية)\n"
                f"السبب: <code>{reason}</code>",
                reply_markup=main_menu_markup(self.app.storage.is_paused()),
            )

    async def _send_keywords(self) -> None:
        lines = ["🔑 <b>الكلمات المفتاحية حسب التصنيف:</b>\n"]
        for cat, words in self.app.matcher.categories.items():
            lines.append(f"<b>• {html.escape(cat)}:</b> {html.escape('، '.join(words))}")
        lines.append(f"\n<b>🚫 الاستبعادات:</b> {html.escape('، '.join(self.app.matcher.exclude_words[:25]))}")
        if len(self.app.matcher.exclude_words) > 25:
            lines.append(f"(+{len(self.app.matcher.exclude_words) - 25} عبارة أخرى في keywords.json)")
        await self.send("\n".join(lines)[:4000], reply_markup=back_menu_markup())

    async def _send_groups(self) -> None:
        lines = ["📋 <b>المجموعات المراقبة في حساباتك:</b>\n"]
        total = 0
        monitor_chans = self.app.get_monitor_channels()
        for acc in self.app.accounts.values():
            if not acc.client.is_connected():
                continue
            acc_lines: list[str] = []
            async for dialog in acc.client.iter_dialogs():
                if dialog.is_group or (monitor_chans and dialog.is_channel):
                    full_id = utils.get_peer_id(dialog.entity)
                    title = html.escape(dialog.name or "بدون اسم")
                    acc_lines.append(f"• {title}\n  <code>{full_id}</code>")
                    total += 1
            lines.append(f"<b>📲 {html.escape(acc.label)} ({len(acc_lines)}):</b>")
            lines.extend(acc_lines[:40])
            if len(acc_lines) > 40:
                lines.append(f"<i>(+{len(acc_lines) - 40} مجموعة أخرى)</i>")
            lines.append("")
        if total == 0:
            await self.send("لم يتم العثور على مجموعات.", reply_markup=back_menu_markup())
            return
        lines.append(f"الإجمالي: <b>{total}</b>")
        chunk = ""
        for line in lines:
            if len(chunk) + len(line) > 3700:
                await self.send(chunk)
                chunk = ""
            chunk += line + "\n"
        if chunk.strip():
            await self.send(chunk, reply_markup=back_menu_markup())

    # --- Secondary account onboarding inside the bot ---
    async def _handle_acc_phone(self, raw_phone: str) -> None:
        phone = "".join(ch for ch in raw_phone if ch.isdigit() or ch == "+")
        if not phone.startswith("+") or len(phone) < 9:
            await self.send(
                "⚠️ تأكد من كتابة الرقم مع رمز الدولة مثل: <code>+9677XXXXXXXX</code>",
                reply_markup=cancel_markup(),
            )
            return

        ACCOUNTS_DIR.mkdir(exist_ok=True)
        session_base = str(ACCOUNTS_DIR / f"acc_{int(time.time())}")
        client = TelegramClient(
            session_base,
            self.app.settings.api_id,
            self.app.settings.api_hash,
            connection_retries=-1,
            retry_delay=5,
            auto_reconnect=True,
        )
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
        except PhoneNumberInvalidError:
            await client.disconnect()
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                "❌ رقم الهاتف غير صحيح. أعد المحاولة من «إضافة رقم ثاني».",
                reply_markup=back_menu_markup(),
            )
            return
        except FloodWaitError as exc:
            await client.disconnect()
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                f"⏳ تليجرام طلب الانتظار {exc.seconds} ثانية قبل إعادة المحاولة.",
                reply_markup=back_menu_markup(),
            )
            return
        except Exception as exc:
            await client.disconnect()
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                f"❌ تعذر إرسال كود التحقق: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back_menu_markup(),
            )
            return

        self._pending = PendingFlow(
            step="acc_code",
            data={
                "phone": phone,
                "phone_code_hash": sent.phone_code_hash,
                "session_base": session_base,
            },
            temp_client=client,
        )
        await self.send(
            "📩 <b>تم إرسال كود التحقق إلى تطبيق تليجرام لهذا الرقم!</b>\n"
            "أرسل الكود الآن (يمكنك فصله بمسافة مثل <code>12 345</code> وسيتم حذف رسالتك تلقائياً للأمان):",
            reply_markup=cancel_markup(),
        )

    async def _handle_acc_code(self, raw_code: str) -> None:
        flow = self._pending
        if flow is None or flow.temp_client is None:
            return
        code = "".join(ch for ch in raw_code if ch.isdigit())
        if not code:
            await self.send("⚠️ أرسل أرقام كود التحقق فقط.", reply_markup=cancel_markup())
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
            await self.send(
                "🔐 هذا الحساب محمي بكلمة مرور التحقق بخطوتين (2FA).\n"
                "أرسل كلمة المرور الآن (سيتم حذف رسالتك تلقائياً فوراً):",
                reply_markup=cancel_markup(),
            )
            return
        except PhoneCodeInvalidError:
            await self.send("⚠️ كود التحقق غير صحيح. جرّب كتابته مرة أخرى:", reply_markup=cancel_markup())
            return
        except PhoneCodeExpiredError:
            await self._clear_pending(remove_temp_session=True)
            await self.send("⌛ انتهت صلاحية الكود. أعد «إضافة رقم ثاني».", reply_markup=back_menu_markup())
            return
        except Exception as exc:
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                f"❌ فشل تسجيل الدخول: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back_menu_markup(),
            )
            return

        await self._finalize_secondary_account(flow, user)

    async def _handle_acc_2fa(self, password: str) -> None:
        flow = self._pending
        if flow is None or flow.temp_client is None:
            return
        client = flow.temp_client
        try:
            user = await client.sign_in(password=password)
        except PasswordHashInvalidError:
            await self.send("⚠️ كلمة مرور التحقق بخطوتين غير صحيحة. حاول مجدداً:", reply_markup=cancel_markup())
            return
        except Exception as exc:
            await self._clear_pending(remove_temp_session=True)
            await self.send(
                f"❌ فشل التحقق: <code>{html.escape(str(exc)[:180])}</code>",
                reply_markup=back_menu_markup(),
            )
            return

        await self._finalize_secondary_account(flow, user)

    async def _finalize_secondary_account(self, flow: PendingFlow, user: Any) -> None:
        client = flow.temp_client
        session_base = flow.data["session_base"]
        phone = flow.data["phone"]
        self._pending = None
        if client is None:
            return

        session_file = Path(f"{session_base}.session")
        if session_file.exists():
            try:
                os.chmod(session_file, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass

        name = " ".join(p for p in (user.first_name, user.last_name) if p).strip() or "حساب إضافي"
        acc_num = len(self.app.accounts) + 1
        label = f"حساب {acc_num} ({name[:16]})"

        acc_id = self.app.storage.add_account(
            label=label,
            phone=phone,
            session_path=session_base,
            user_id=user.id,
            username=user.username or "",
            display_name=name,
        )
        await self.app.attach_secondary_account(
            db_id=acc_id,
            label=label,
            client=client,
            user_id=user.id,
            username=user.username or "",
            display_name=name,
        )
        await self.send(
            f"✅ <b>تمت إضافة وتشغيل الحساب بنجاح!</b>\n\n"
            f"• الاسم: {html.escape(name)}\n"
            f"• المعرف: @{html.escape(user.username or '-')}\n"
            f"• الحساب يعمل الآن ويراقب المجموعات مباشرة بدون إعادة تشغيل!",
            reply_markup=main_menu_markup(self.app.storage.is_paused()),
        )
