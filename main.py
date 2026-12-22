from __future__ import annotations

import asyncio
import html
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession
from telethon.tl.types import Channel, User

from bot_control import AlertBotController, main_menu_markup
from config import Settings, load_settings
from matcher import StudentLeadMatcher
from notifier import AlertNotifier, build_alert_markup, format_alert_html
from storage import AlertStorage

logger = logging.getLogger("student_monitor")
YEMEN_TZ = timezone(timedelta(hours=3))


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


class StudentMonitorApp:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.storage = AlertStorage(settings.db_path)
        ignore_comp = self.storage.get_bool_state(
            "ignore_competitor_ads", settings.ignore_competitor_ads
        )
        self.matcher = StudentLeadMatcher(
            keywords_file=settings.keywords_file,
            ignore_competitor_ads=ignore_comp,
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
            connection_retries=-1,
            retry_delay=5,
            auto_reconnect=True,
        )
        self.notifier = AlertNotifier(self.client, settings)
        self.bot_controller: AlertBotController | None = (
            AlertBotController(self) if settings.has_alert_bot_token else None
        )
        self.accounts: dict[str, ManagedAccount] = {}
        self.me_id: int | None = None

        # Runtime activity metrics
        self.started_monotonic = time.monotonic()
        self.last_message_monotonic = 0.0
        self.messages_scanned = 0
        self.total_match_ms = 0.0

    # --- Dynamic settings backed by SQLite state with .env defaults ---
    def get_monitor_channels(self) -> bool:
        return self.storage.get_bool_state("monitor_channels", self.settings.monitor_channels)

    def get_min_message_length(self) -> int:
        return max(1, self.storage.get_int_state("min_message_length", self.settings.min_message_length))

    def get_dedup_hours(self) -> int:
        return max(1, self.storage.get_int_state("dedup_hours", self.settings.dedup_hours))

    def _should_monitor_chat(self, chat_id: int, is_channel: bool) -> bool:
        if is_channel and not self.get_monitor_channels():
            return False
        if chat_id in self.settings.excluded_chat_ids:
            return False
        if chat_id in self.storage.get_excluded_chat_ids():
            return False
        if self.settings.monitor_mode == "whitelist":
            return chat_id in self.settings.allowed_chat_ids
        return True

    def _register_account_handlers(self, acc: ManagedAccount) -> None:
        @acc.client.on(events.NewMessage(incoming=True))
        async def on_group_message(event: events.NewMessage.Event) -> None:
            if not (event.is_group or event.is_channel):
                return
            if self.storage.is_paused():
                return

            self.last_message_monotonic = time.monotonic()

            text = (event.raw_text or "").strip()
            min_len = self.get_min_message_length()
            if not text or len(text) < min_len:
                return

            chat_id = event.chat_id
            if isinstance(self.settings.alert_target, int) and chat_id == self.settings.alert_target:
                return
            is_broadcast_channel = bool(event.is_channel and not event.is_group)
            if not self._should_monitor_chat(chat_id, is_channel=is_broadcast_channel):
                return

            # Fast zero-network self check before matching
            if self.settings.ignore_self and acc.user_id and event.sender_id == acc.user_id:
                return

            # Match FIRST using pre-compiled regexes (avoids network lookup on 99% of chatter!)
            t0 = time.perf_counter()
            result = self.matcher.match(text, min_length=min_len)
            self.total_match_ms += (time.perf_counter() - t0) * 1000.0
            self.messages_scanned += 1
            if not result.matched:
                if result.excluded_reason:
                    logger.debug("تم استبعاد رسالة في %s (%s)", chat_id, result.excluded_reason)
                return

            dedup_h = self.get_dedup_hours()
            if self.storage.is_duplicate(text, dedup_h):
                logger.debug("تم تجاهل رسالة مكررة في %s", chat_id)
                return

            # Fetch sender/chat ONLY after match & dedup pass (prefer cached event properties)
            sender = event.sender
            if sender is None:
                sender = await event.get_sender()
            sender_id, sender_name, sender_username, is_bot = get_sender_info(sender)

            if self.settings.ignore_bots and is_bot:
                return
            if self.settings.ignore_self and acc.user_id and sender_id == acc.user_id:
                return

            chat = event.chat
            if chat is None:
                chat = await event.get_chat()
            chat_title = getattr(chat, "title", None) or str(chat_id)
            message_link = build_message_link(chat, event.id)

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
            )

            acc_label = acc.label if len(self.accounts) > 1 else ""
            alert_html = format_alert_html(
                chat_title=chat_title,
                sender_name=sender_name,
                sender_id=sender_id,
                sender_username=sender_username,
                message_text=text,
                message_link=message_link,
                result=result,
                account_label=acc_label,
            )
            markup = build_alert_markup(
                alert_id=alert_id,
                chat_id=chat_id,
                message_link=message_link,
                sender_username=sender_username,
                handled=False,
            )

            await self.notifier.send_alert(alert_html, reply_markup=markup)
            logger.info(
                "تم التقاط عميل محتمل | الحساب=%s | المجموعة=%s | المرسل=%s | الدقة=%s | التصنيف=%s",
                acc.label,
                chat_title,
                sender_name,
                result.confidence,
                ",".join(result.categories),
            )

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
                state_str = "⏸ متوقف مؤقتًا" if self.storage.is_paused() else "🟢 يعمل ويراقب"
                mode_str = "مجموعات محددة فقط" if self.settings.monitor_mode == "whitelist" else "كل المجموعات"
                delivery_str = "بوت التنبيهات (Bot API)" if self.notifier.use_alert_bot else f"تلجرام ({self.settings.alert_target})"
                msg = (
                    f"📊 <b>حالة البوت:</b> {state_str}\n"
                    f"📲 <b>الحسابات النشطة:</b> {len(self.accounts)}\n"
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
                res = self.matcher.match(arg, min_length=self.get_min_message_length())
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

    async def attach_secondary_account(
        self,
        *,
        db_id: int,
        label: str,
        client: TelegramClient,
        user_id: int | None,
        username: str,
        display_name: str,
    ) -> None:
        key = f"sec_{db_id}"
        acc = ManagedAccount(
            key=key,
            label=label,
            client=client,
            is_primary=False,
            db_id=db_id,
            user_id=user_id,
            username=username,
            display_name=display_name,
        )
        self.accounts[key] = acc
        self._register_account_handlers(acc)
        logger.info("تم تفعيل حساب مراقبة إضافي: %s (ID=%s)", label, user_id)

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

    async def _load_saved_secondary_accounts(self) -> None:
        for row in self.storage.list_accounts():
            session_base = row["session_path"]
            session_file = Path(f"{session_base}.session")
            if not session_file.exists():
                logger.warning("ملف الجلسة غير موجود للحساب الإضافي: %s", row["label"])
                continue
            client = TelegramClient(
                session_base,
                self.settings.api_id,
                self.settings.api_hash,
                connection_retries=-1,
                retry_delay=5,
                auto_reconnect=True,
            )
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    logger.warning("جلسة الحساب الإضافي منتهية: %s", row["label"])
                    await client.disconnect()
                    continue
                me = await client.get_me()
                name = " ".join(p for p in (me.first_name, me.last_name) if p).strip() or row["display_name"]
                await self.attach_secondary_account(
                    db_id=int(row["id"]),
                    label=row["label"],
                    client=client,
                    user_id=me.id,
                    username=me.username or "",
                    display_name=name,
                )
            except Exception as exc:
                logger.warning("تعذر تشغيل الحساب الإضافي %s: %s", row["label"], exc)
                try:
                    await client.disconnect()
                except Exception:
                    pass

    async def _activity_watchdog(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                # 1. Auto-resume timed pause if expired
                until = self.storage.get_pause_until()
                if until is not None and datetime.now(timezone.utc) >= until:
                    self.storage.set_pause_until(None)
                    if self.bot_controller is not None:
                        await self.bot_controller.send(
                            "🟢 انتهت مدة الإيقاف المؤقت — تم استئناف المراقبة تلقائياً!",
                            reply_markup=main_menu_markup(False),
                        )

                # 2. Optional daily summary at 21:00 Yemen time (UTC+3)
                if self.bot_controller is not None and self.storage.get_bool_state(
                    "daily_summary", True
                ):
                    now_ye = datetime.now(YEMEN_TZ)
                    today_key = now_ye.strftime("%Y-%m-%d")
                    if now_ye.hour == 21 and self.storage.get_state("last_summary_day") != today_key:
                        self.storage.set_state("last_summary_day", today_key)
                        summary_text = self.bot_controller._build_summary_text()
                        await self.bot_controller.send(
                            f"🌙 <b>التقرير اليومي التلقائي</b>\n\n{summary_text}"
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("خطأ في مراقب النشاط: %s", exc)

    async def run(self) -> None:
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
        )
        self.accounts["primary"] = primary
        self._register_account_handlers(primary)
        self._register_primary_commands()

        await self._load_saved_secondary_accounts()

        logger.info(
            "تم الاتصال بنجاح بالحساب: %s (@%s | ID=%s) | إجمالي الحسابات=%d",
            display_name,
            me.username or "-",
            me.id,
            len(self.accounts),
        )
        logger.info("وضع المراقبة: %s | الاستمرار طوال اليوم مفعل...", self.settings.monitor_mode)

        bg_tasks: list[asyncio.Task[None]] = [asyncio.create_task(self._activity_watchdog())]
        if self.bot_controller is not None:
            effective_chat_id = self.settings.alert_bot_chat_id.strip() or str(me.id)
            if not self.settings.alert_bot_chat_id.strip():
                logger.info(
                    "ALERT_BOT_CHAT_ID غير مضبوط — تم استخدام معرف حسابك تلقائياً: %s",
                    effective_chat_id,
                )
            self.notifier.set_alert_bot_chat_id(effective_chat_id)
            self.bot_controller.set_owner_chat_id(effective_chat_id)

            banner_ok, bot_username = await self.bot_controller.send_startup_banner()
            if not banner_ok:
                bot_hint = f"@{bot_username}" if bot_username else "بوت التنبيهات"
                logger.warning(
                    "تعذر إرسال لوحة التحكم عبر %s — افتح البوت واضغط Start مرة واحدة لتفعيل الأزرار ونقل التنبيهات من الرسائل المحفوظة.",
                    bot_hint,
                )
                try:
                    link_line = (
                        f'👉 <a href="https://t.me/{html.escape(bot_username)}">افتح {html.escape(bot_hint)} واضغط Start</a>'
                        if bot_username
                        else "👉 افتح بوت التنبيهات الخاص بك واضغط <b>Start</b>"
                    )
                    await self.client.send_message(
                        "me",
                        "⚠️ <b>تذكير لتفعيل الأزرار والتحكم من البوت:</b>\n\n"
                        "البوت يعمل الآن ويراقب المجموعات، لكن لم نستطع إرسال رسالة البداية إلى بوت التنبيهات.\n"
                        f"{link_line}\n\n"
                        "بمجرد الضغط على <b>Start</b> ستظهر لك لوحة التحكم بالأزرار وتتحول جميع التنبيهات إلى البوت تلقائياً.",
                        parse_mode="html",
                        link_preview=False,
                    )
                except Exception as exc:
                    logger.warning("تعذر إرسال تذكير Start للرسائل المحفوظة: %s", exc)

            bg_tasks.append(asyncio.create_task(self.bot_controller.run()))
        else:
            logger.info(
                "ملاحظة: ALERT_BOT_TOKEN غير مضبوط — التنبيهات ستصل للرسائل المحفوظة بدون أزرار تحكم."
            )

        try:
            await self.client.run_until_disconnected()
        finally:
            for task in bg_tasks:
                task.cancel()
            await asyncio.gather(*bg_tasks, return_exceptions=True)
            if self.bot_controller is not None:
                await self.bot_controller.stop()
            for acc in list(self.accounts.values()):
                if not acc.is_primary:
                    try:
                        await acc.client.disconnect()
                    except Exception:
                        pass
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
