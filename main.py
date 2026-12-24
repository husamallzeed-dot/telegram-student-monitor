"""بوت بسيط ومستقر: مراقبة المجموعات وإرسال تنبيه الطلب فورًا.

لا عملاء، لا اشتراكات، لا تدريب، لا تحديث تلقائي، لا مسح تعويضي.
القائمة: الحالة، إيقاف/تشغيل فقط.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "simple_state.json"
STATUS_FILE = ROOT / "logs" / "status.json"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("simple-bot")

_SERVICES = (
    "واجب|واجبات|تكليف|تكاليف|مشروع|مشاريع|بحث|ابحاث|تقرير|تقارير|"
    "برزنتيشن|عرض تقديمي|عروض|رساله ماجستير|ماجستير|دبلوم|دبلومات|"
    "عذر طبي|سكاليف|مرافق مريض|حضور محاضره|حضور محاضرات|محاضرات|"
    "بلاك بورد|بلاكبورد|شرح|تلخيص|ملخص|كويز|اختبار قصير|بوستر|"
    "ترجمه|سيره ذاتيه|فاينل"
)
# الأنماط بصيغة normalize(): ى→ي، ة→ه، إ/أ/آ→ا
_REQUEST = (
    "ابي|ابغي|ابغا|احتاج|محتاج|مين|من يعرف|احد يعرف|حد يعرف|تعرفون|تعرفوا|"
    "وين القي|دلوني|تكفون|ضروري|يسوي|يسوون|يحل|يحلون|يكتب|"
    "يشرح|يلخص|ينجز|يطلع|يحضر|يساعدني|مساعده"
)
_SERVICE_RE = re.compile(_SERVICES)
_REQUEST_RE = re.compile(_REQUEST)
_AD_RE = re.compile(r"(خصم|عرض خاص|ارخص الاسعار|للتواصل|تواصل واتساب|wa\.me|chat\.whatsapp)")
# ليست طلب خدمة: قناة، سؤال نصيحة/تسجيل، قصة سابقة، أو عرض تقديم خدمة
_REJECT_RE = re.compile(
    r"(قناه|قناة|تنصحوني|تنصحون|انصحوني|رايكم|انزل ماده|انزل مواد|"
    r"كانو طالبين|اول موضوع|انا اسوي|نسوي لكم|نحل لكم|متاح حل|اقدم خدمه)")
_LINK_ONLY_RE = re.compile(r"^\s*(https?://|t\.me/|@)\S+\s*$")


def normalize(text: str) -> str:
    text = re.sub(r"[\u064b-\u0652\u0640]", "", text or "")
    return (text.replace("إ", "ا").replace("أ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي").lower())


def is_request(text: str) -> bool:
    t = normalize(text).strip()
    if len(t.split()) < 3 or _LINK_ONLY_RE.match(t) or _AD_RE.search(t) or _REJECT_RE.search(t):
        return False
    return bool(_SERVICE_RE.search(t) and _REQUEST_RE.search(t))


def load_paused() -> bool:
    try:
        return bool(json.loads(STATE_FILE.read_text(encoding="utf-8")).get("paused"))
    except Exception:
        return False


def save_paused(paused: bool) -> None:
    STATE_FILE.write_text(json.dumps({"paused": paused}), encoding="utf-8")


def write_status(connected: int, total: int, paused: bool) -> None:
    try:
        STATUS_FILE.parent.mkdir(exist_ok=True)
        STATUS_FILE.write_text(json.dumps({
            "time": int(time.time()), "connected": connected,
            "total": total, "paused": paused}), encoding="utf-8")
    except Exception:
        pass


def menu_markup(paused: bool) -> dict:
    toggle = "تشغيل المراقبة" if paused else "إيقاف المراقبة"
    return {"inline_keyboard": [
        [{"text": "الحالة", "callback_data": "status"},
         {"text": toggle, "callback_data": "toggle"}],
        [{"text": "تجربة تنبيه", "callback_data": "test"}]]}


def status_text(connected: int, total: int, paused: bool) -> str:
    state = "متوقفة" if paused else "تعمل"
    return (f"<b>مراقبة المجموعات</b>\n"
            f"الحالة: {state}\n"
            f"الحسابات المتصلة: {connected} من {total}\n"
            f"التنبيه: عند وصول طلب كامل فقط")


class SimpleBot:
    def __init__(self) -> None:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        self.api_id = int(os.getenv("API_ID", "0") or 0)
        self.api_hash = os.getenv("API_HASH", "").strip()
        self.bot_token = os.getenv("ALERT_BOT_TOKEN", "").strip()
        self.owner_id = os.getenv("ALERT_BOT_CHAT_ID", "").strip() or None
        self.paused = load_paused()
        self.clients: list = []
        self.connected = 0
        self._seen: set[tuple[int, int]] = set()
        self._http = None

    async def send(self, text: str, markup: dict | None = None) -> bool:
        if not self.bot_token or not self.owner_id:
            log.warning("لا يوجد بوت تنبيهات/مالك بعد")
            return False
        payload = {"chat_id": self.owner_id, "text": text, "parse_mode": "HTML"}
        if markup:
            payload["reply_markup"] = markup
        for attempt in range(3):
            try:
                r = await self._http.post(
                    f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                    json=payload, timeout=20)
                if r.status_code == 200:
                    return True
            except Exception as exc:
                log.warning("فشل إرسال (محاولة %s): %s", attempt + 1, type(exc).__name__)
            await asyncio.sleep(2 * (attempt + 1))
        return False

    async def answer_callback(self, callback_id: str) -> None:
        try:
            await self._http.post(
                f"https://api.telegram.org/bot{self.bot_token}/answerCallbackQuery",
                json={"callback_query_id": callback_id}, timeout=15)
        except Exception:
            pass

    async def poll_bot(self) -> None:
        offset, delay = 0, 2
        while True:
            try:
                r = await self._http.get(
                    f"https://api.telegram.org/bot{self.bot_token}/getUpdates",
                    params={"offset": offset, "timeout": 25}, timeout=35)
                delay = 2
                for upd in r.json().get("result", []):
                    offset = upd["update_id"] + 1
                    await self.handle_update(upd)
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def handle_update(self, upd: dict) -> None:
        msg = upd.get("message") or {}
        cb = upd.get("callback_query") or {}
        chat_id = str((msg.get("chat") or (cb.get("message") or {}).get("chat") or {}).get("id", ""))
        if self.owner_id and chat_id != str(self.owner_id):
            return
        if cb:
            await self.answer_callback(cb.get("id", ""))
            if cb.get("data") == "toggle":
                self.paused = not self.paused
                save_paused(self.paused)
                write_status(self.connected, len(self.clients), self.paused)
            if cb.get("data") == "test":
                await self.send("<b>تنبيه تجريبي</b>\nالبوت يرسل التنبيهات بشكل صحيح.",
                                menu_markup(self.paused))
                return
            await self.send(status_text(self.connected, len(self.clients), self.paused),
                            menu_markup(self.paused))
        elif (msg.get("text") or "").strip() in ("/start", "/menu", "القائمة"):
            await self.send(status_text(self.connected, len(self.clients), self.paused),
                            menu_markup(self.paused))

    def session_paths(self) -> list[Path]:
        paths: list[Path] = []
        primary = ROOT / f"{os.getenv('SESSION_NAME', 'student_monitor')}.session"
        if primary.exists():
            paths.append(primary)
        accounts = ROOT / "accounts"
        if accounts.is_dir():
            paths += sorted(accounts.glob("*.session"))
        seen, out = set(), []
        for p in paths:
            if p.resolve() not in seen:
                seen.add(p.resolve())
                out.append(p)
        return out

    async def _connect_one(self, path: Path):
        from telethon import TelegramClient, events
        client = TelegramClient(str(path.with_suffix("")), self.api_id, self.api_hash,
                                auto_reconnect=True, connection_retries=5,
                                retry_delay=3, timeout=20)
        try:
            await asyncio.wait_for(client.connect(), timeout=45)
            if not await client.is_user_authorized():
                log.warning("جلسة غير مفعّلة، تخطيتها: %s", path.name)
                await client.disconnect()
                return None
            me = await client.get_me()
            if not self.owner_id:
                self.owner_id = str(me.id)
            client.add_event_handler(self.on_message, events.NewMessage(incoming=True))
            log.info("حساب متصل: %s", path.name)
            return client
        except Exception as exc:
            log.warning("تعذّر اتصال %s: %s", path.name, type(exc).__name__)
            try:
                await client.disconnect()
            except Exception:
                pass
            return None

    async def connect_accounts(self) -> None:
        # اتصال الحسابات بالتوازي: بدء أسرع، وحساب بطيء لا يعطّل الباقي
        results = await asyncio.gather(
            *(self._connect_one(p) for p in self.session_paths()))
        self.clients = [c for c in results if c is not None]
        self.connected = len(self.clients)
        write_status(self.connected, len(self.clients), self.paused)

    async def on_message(self, event) -> None:
        if self.paused or not (event.is_group or event.is_channel):
            return
        text = event.raw_text or ""
        if not is_request(text):
            return
        key = (event.chat_id, event.id)
        if key in self._seen:
            return
        self._seen.add(key)
        if len(self._seen) > 5000:
            self._seen.clear()
        # من الذاكرة المؤقتة فقط: لا ننتظر الشبكة قبل التنبيه
        chat = getattr(event, "chat", None)
        sender = getattr(event, "sender", None)
        group = html.escape(getattr(chat, "title", "") or "مجموعة")
        name = html.escape(" ".join(filter(None, [
            getattr(sender, "first_name", ""), getattr(sender, "last_name", "")])) or "طالب")
        username = getattr(sender, "username", None)
        who = f"{name} (@{username})" if username else name
        link = ""
        cid = str(event.chat_id)
        if cid.startswith("-100"):
            link = f'\n\n<a href="https://t.me/c/{cid[4:]}/{event.id}">فتح الرسالة</a>'
        alert = (f"<b>طلب جديد</b>\n"
                 f"المجموعة: {group}\n"
                 f"المرسل: {who}\n\n"
                 f"{html.escape(text[:800])}{link}")
        # لا نعطّل استقبال الرسائل التالية بانتظار الإرسال
        asyncio.create_task(self.send(alert))

    async def watchdog(self) -> None:
        while True:
            await asyncio.sleep(15)  # heartbeat متكرر
            async def revive(client) -> int:
                try:
                    if not client.is_connected():
                        await asyncio.wait_for(client.connect(), timeout=30)
                    return 1 if client.is_connected() else 0
                except Exception:
                    return 0
            alive = sum(await asyncio.gather(*(revive(c) for c in self.clients)))
            self.connected = alive
            write_status(alive, len(self.clients), self.paused)

    async def run(self) -> None:
        import httpx
        if not self.api_id or not self.api_hash or not self.bot_token:
            raise SystemExit("ناقص API_ID أو API_HASH أو ALERT_BOT_TOKEN في .env")
        self._http = httpx.AsyncClient(trust_env=False)
        await self.connect_accounts()
        if not self.clients:
            raise SystemExit("لا حسابات متصلة — تحقق من الجلسات والنت")
        log.info("البوت يعمل: %s حساب", self.connected)
        await asyncio.gather(self.poll_bot(), self.watchdog(),
                             *(c.run_until_disconnected() for c in self.clients))


def selftest() -> int:
    assert is_request("احد يسوي مشاريع")
    assert is_request("بنات أحد تعرف أحد يحل واجب محاسبة؟")
    assert is_request("وين ألقى سكاليف باركود؟")
    assert is_request("ابغى مشروع جاهز")
    assert is_request("ابغى عذر طبي صحتي كم سعره")
    assert is_request("تكفون مين يحل واجبات؟")
    assert not is_request("ابغى قناة ملخصات قون")
    assert not is_request("تنصحوني انزل المواد ولا لا مين يكتب اسئلة الفاينل")
    assert not is_request("سلام عليكم كيف الحال")
    assert not is_request("خصم كبير على حل الواجبات تواصل واتساب")
    assert not is_request("https://t.me/example")
    assert "الحالة" in status_text(2, 2, False)
    assert menu_markup(False)["inline_keyboard"][0][1]["text"] == "إيقاف المراقبة"
    assert menu_markup(True)["inline_keyboard"][1][0]["callback_data"] == "test"
    print("selftest ok")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    asyncio.run(SimpleBot().run())
