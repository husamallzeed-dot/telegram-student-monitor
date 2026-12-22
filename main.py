from __future__ import annotations

import asyncio
import html
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession
from telethon.tl.types import Channel, User

from config import Settings, load_settings
from matcher import StudentLeadMatcher
from notifier import AlertNotifier, format_alert_html
from storage import AlertStorage

logger = logging.getLogger("student_monitor")


def setup_logging(level_name: str) -> None:
    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)
    level = getattr(logging, level_name.upper(), logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        logs_dir / "monitor.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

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


HELP_TEXT = """🤖 <b>أوامر إدارة بوت مراقبة عملاء الطلاب</b>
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


class StudentMonitorApp:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.matcher = StudentLeadMatcher(
            keywords_file=settings.keywords_file,
            ignore_competitor_ads=settings.ignore_competitor_ads,
        )
        self.storage = AlertStorage(settings.db_path)
        session = (
            StringSession(settings.session_string)
            if settings.session_string
            else settings.session_name
        )
        self.client = TelegramClient(
            session,
            settings.api_id,
            settings.api_hash,
            connection_retries=-1,
            retry_delay=5,
            auto_reconnect=True,
        )
        self.notifier = AlertNotifier(self.client, settings)
        self.me_id: int | None = None

    def _register_handlers(self) -> None:
        # 1. Monitor incoming group/channel messages
        @self.client.on(events.NewMessage(incoming=True))
        async def on_group_message(event: events.NewMessage.Event) -> None:
            if not (event.is_group or event.is_channel):
                return
            if self.storage.is_paused():
                return

            text = (event.raw_text or "").strip()
            if not text or len(text) < self.settings.min_message_length:
                return

            chat_id = event.chat_id
            if isinstance(self.settings.alert_target, int) and chat_id == self.settings.alert_target:
                return
            is_broadcast_channel = bool(event.is_channel and not event.is_group)
            if not self.settings.should_monitor_chat(chat_id, is_channel=is_broadcast_channel):
                return

            sender = await event.get_sender()
            sender_id, sender_name, sender_username, is_bot = get_sender_info(sender)

            if self.settings.ignore_bots and is_bot:
                return
            if self.settings.ignore_self and self.me_id and sender_id == self.me_id:
                return

            result = self.matcher.match(text, min_length=self.settings.min_message_length)
            if not result.matched:
                if result.excluded_reason:
                    logger.debug("تم استبعاد رسالة في %s (%s)", chat_id, result.excluded_reason)
                return

            if self.storage.is_duplicate(text, self.settings.dedup_hours):
                logger.debug("تم تجاهل رسالة مكررة في %s", chat_id)
                return

            chat = await event.get_chat()
            chat_title = getattr(chat, "title", None) or str(chat_id)
            message_link = build_message_link(chat, event.id)

            alert_html = format_alert_html(
                chat_title=chat_title,
                sender_name=sender_name,
                sender_id=sender_id,
                sender_username=sender_username,
                message_text=text,
                message_link=message_link,
                result=result,
            )

            await self.notifier.send_alert(alert_html)
            self.storage.record_alert(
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
            )
            logger.info(
                "تم التقاط عميل محتمل | المجموعة=%s | المرسل=%s | الدقة=%s | التصنيف=%s",
                chat_title,
                sender_name,
                result.confidence,
                ",".join(result.categories),
            )

        # 2. Private admin commands strictly inside Saved Messages (self chat)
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
                state_str = "⏸ متوقف مؤقتًا" if self.storage.is_paused() else "🟢 يعمل ويراقب"
                mode_str = "مجموعات محددة فقط" if self.settings.monitor_mode == "whitelist" else "كل المجموعات"
                delivery_str = "بوت التنبيهات (Bot API)" if self.settings.use_alert_bot else f"تلجرام ({self.settings.alert_target})"
                msg = (
                    f"📊 <b>حالة البوت:</b> {state_str}\n"
                    f"👀 <b>وضع المراقبة:</b> {mode_str}\n"
                    f"🔔 <b>التنبيهات عبر:</b> {html.escape(delivery_str)}\n"
                    f"📅 <b>تنبيهات اليوم (UTC):</b> {stats['today']}\n"
                    f"📦 <b>إجمالي التنبيهات:</b> {stats['total']}\n"
                    f"🔑 <b>عدد التصنيفات:</b> {len(self.matcher.categories)}\n"
                    f"🚫 <b>عبارات الاستبعاد:</b> {len(self.matcher.exclude_words)}"
                )
                await event.reply(msg, parse_mode="html")
            elif cmd == ".pause":
                self.storage.set_paused(True)
                await event.reply("⏸ تم إيقاف المراقبة مؤقتًا. أرسل <code>.resume</code> للاستئناف.", parse_mode="html")
            elif cmd == ".resume":
                self.storage.set_paused(False)
                await event.reply("🟢 تم استئناف مراقبة المجموعات.", parse_mode="html")
            elif cmd == ".groups":
                lines = ["📋 <b>المجموعات الموجودة في حسابك:</b>\n"]
                count = 0
                async for dialog in self.client.iter_dialogs():
                    if dialog.is_group or (self.settings.monitor_channels and dialog.is_channel):
                        full_id = utils.get_peer_id(dialog.entity)
                        title = html.escape(dialog.name or "بدون اسم")
                        kind = "مجموعة" if dialog.is_group else "قناة"
                        lines.append(f"• {title} ({kind})\n  <code>{full_id}</code>")
                        count += 1
                if count == 0:
                    await event.reply("لم يتم العثور على مجموعات في هذا الحساب.")
                    return
                lines.append(f"\nالإجمالي: <b>{count}</b>")
                # Split if message exceeds Telegram limit
                chunk = ""
                for line in lines:
                    if len(chunk) + len(line) > 3800:
                        await event.reply(chunk, parse_mode="html")
                        chunk = ""
                    chunk += line + "\n"
                if chunk.strip():
                    await event.reply(chunk, parse_mode="html")
            elif cmd == ".keywords":
                lines = ["🔑 <b>الكلمات المفتاحية حسب التصنيف:</b>\n"]
                for cat, words in self.matcher.categories.items():
                    lines.append(f"<b>• {html.escape(cat)}:</b> {html.escape('، '.join(words))}")
                lines.append(f"\n<b>🚫 الاستبعادات:</b> {html.escape('، '.join(self.matcher.exclude_words[:25]))}")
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
                    await event.reply(f"✅ تمت إضافة <b>{html.escape(keyword)}</b> إلى تصنيف <b>{html.escape(category)}</b>.", parse_mode="html")
                else:
                    await event.reply("ℹ️ هذه الكلمة موجودة مسبقًا أو غير صالحة.")
            elif cmd == ".del":
                if not arg:
                    await event.reply("الاستخدام: <code>.del كلمة</code>", parse_mode="html")
                    return
                removed = self.matcher.remove_keyword(arg)
                if removed:
                    await event.reply(f"🗑 تم حذف <b>{html.escape(arg)}</b> من: {html.escape('، '.join(removed))}", parse_mode="html")
                else:
                    await event.reply("⚠️ لم يتم العثور على هذه الكلمة.")
            elif cmd == ".exclude":
                if not arg:
                    await event.reply("الاستخدام: <code>.exclude عبارة</code>", parse_mode="html")
                    return
                if self.matcher.add_exclude(arg):
                    await event.reply(f"🚫 تمت إضافة عبارة الاستبعاد: <b>{html.escape(arg)}</b>", parse_mode="html")
                else:
                    await event.reply("ℹ️ هذه العبارة موجودة مسبقًا.")
            elif cmd == ".unexclude":
                if not arg:
                    await event.reply("الاستخدام: <code>.unexclude عبارة</code>", parse_mode="html")
                    return
                if self.matcher.remove_exclude(arg):
                    await event.reply(f"✅ تمت إزالة عبارة الاستبعاد: <b>{html.escape(arg)}</b>", parse_mode="html")
                else:
                    await event.reply("⚠️ لم يتم العثور على هذه العبارة.")
            elif cmd == ".reload":
                self.matcher.load()
                await event.reply("🔄 تم إعادة تحميل ملف <code>keywords.json</code> بنجاح.", parse_mode="html")
            elif cmd == ".test":
                if not arg:
                    await event.reply("الاستخدام: <code>.test نص الرسالة</code>", parse_mode="html")
                    return
                res = self.matcher.match(arg, min_length=self.settings.min_message_length)
                if res.matched:
                    await event.reply(
                        f"✅ <b>مطابقة!</b> الدقة: <b>{html.escape(res.confidence)}</b>\n"
                        f"التصنيف: {html.escape(' • '.join(res.categories))}\n"
                        f"الكلمات: {html.escape('، '.join(res.strong_phrases + res.keywords))}\n"
                        f"كلمات الطلب: {html.escape('، '.join(res.intent_words) or 'عبارة قوية مباشرة')}",
                        parse_mode="html",
                    )
                else:
                    reason = html.escape(res.excluded_reason or "لا توجد كلمات طلب/خدمة مطابقة")
                    await event.reply(f"❌ <b>لن يتم إرسال تنبيه.</b>\nالسبب: <code>{reason}</code>", parse_mode="html")

    async def run(self) -> None:
        self._register_handlers()
        await self.client.start()
        me = await self.client.get_me()
        self.me_id = me.id
        display_name = " ".join(p for p in (me.first_name, me.last_name) if p).strip()
        logger.info("تم الاتصال بنجاح بالحساب: %s (@%s | ID=%s)", display_name, me.username or "-", me.id)
        logger.info("وضع المراقبة: %s | الاستمرار طوال اليوم مفعل...", self.settings.monitor_mode)

        try:
            await self.client.run_until_disconnected()
        finally:
            await self.notifier.close()
            self.storage.close()


async def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    app = StudentMonitorApp(settings)
    await app.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("تم إيقاف البوت يدويًا.")
