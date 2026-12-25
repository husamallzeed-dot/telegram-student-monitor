"""وحدة استقرار تجريبية لبوت مراقبة تيليجرام.

لا تلمس الجلسات ولا الشبكة بنفسها: توفر سياسات قابلة للاختبار
(تراجع أسي، تصنيف أخطاء، إشراف مهام/حسابات معزول، ذاكرة محدودة)
يستخدمها main.py. كل حساب له حلقة إشراف مستقلة وقفل مالك واحد
لملف جلسته، فلا يفتح عميلان الجلسة نفسها معًا (سبب database is locked)
ولا يوقف تعطل حساب بقية الحسابات.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import OrderedDict
from dataclasses import dataclass, field

log = logging.getLogger("stability")

# أسماء استثناءات Telethon/الشبكة مصنفة بالاسم حتى لا نستورد Telethon هنا
_AUTH_NAMES = {"AuthKeyUnregisteredError", "AuthKeyDuplicatedError",
               "SessionRevokedError", "SessionExpiredError",
               "UserDeactivatedError", "UserDeactivatedBanError"}
_FLOOD_NAMES = {"FloodWaitError", "FloodPremiumWaitError", "SlowModeWaitError"}
_TRANSIENT_NAMES = {"ConnectionError", "TimeoutError", "asyncio.TimeoutError",
                    "ServerError", "RpcCallFailError", "TimedOutError",
                    "NetworkMigrateError", "PhoneMigrateError"}


def classify_error(exc: BaseException) -> str:
    """auth | flood | db_locked | transient | fatal"""
    name = type(exc).__name__
    msg = str(exc).lower()
    if name in _AUTH_NAMES or "authkey" in msg.replace(" ", ""):
        return "auth"
    if name in _FLOOD_NAMES or "flood" in msg:
        return "flood"
    if "database is locked" in msg or "database table is locked" in msg:
        return "db_locked"
    if name in _TRANSIENT_NAMES or isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return "transient"
    return "fatal"


def flood_wait_seconds(exc: BaseException) -> float:
    """مدة FloodWait كما أعادها Telegram، لا نتجاوزها أبدًا."""
    for attr in ("seconds", "wait", "retry_after"):
        v = getattr(exc, attr, None)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    return 60.0


@dataclass
class BackoffPolicy:
    base: float = 2.0
    factor: float = 2.0
    cap: float = 120.0
    jitter: float = 0.25
    _attempt: int = field(default=0, repr=False)

    def next_delay(self, rng: random.Random | None = None) -> float:
        delay = min(self.cap, self.base * (self.factor ** self._attempt))
        self._attempt += 1
        if self.jitter:
            r = (rng or random).random()
            delay *= 1.0 + self.jitter * (2 * r - 1)
        return max(0.1, delay)

    def reset(self) -> None:
        self._attempt = 0

    @property
    def attempts(self) -> int:
        return self._attempt


class BoundedTTLCache:
    """بديل محدود الحجم والعمر عن dict غير محدود (مثل _msg_labels)."""

    def __init__(self, maxsize: int = 2000, ttl: float = 86400):
        self.maxsize, self.ttl = maxsize, ttl
        self._d: OrderedDict = OrderedDict()

    def __setitem__(self, key, value):
        now = time.time()
        self._d[key] = (value, now)
        self._d.move_to_end(key)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)

    def get(self, key, default=None):
        item = self._d.get(key)
        if item is None:
            return default
        value, ts = item
        if time.time() - ts > self.ttl:
            del self._d[key]
            return default
        return value

    def __len__(self):
        return len(self._d)


# قفل مالك واحد لكل ملف جلسة داخل العملية: يمنع عميلين على الجلسة نفسها
_session_locks: dict[str, asyncio.Lock] = {}


def session_lock(path: str) -> asyncio.Lock:
    lock = _session_locks.get(path)
    if lock is None:
        lock = _session_locks[path] = asyncio.Lock()
    return lock


@dataclass
class AccountHealth:
    uid: str
    state: str = "init"          # init|connecting|connected|backoff|auth_expired|stopped
    reconnects: int = 0
    last_connect: float = 0.0
    last_disconnect: float = 0.0
    last_error_kind: str = ""
    last_error_at: float = 0.0


async def supervise_account(uid, session_path, make_and_run, *,
                            backoff: BackoffPolicy | None = None,
                            on_auth_expired=None, sleep=asyncio.sleep,
                            health: AccountHealth | None = None,
                            max_cycles: int | None = None):
    """حلقة إشراف حساب واحد معزولة.

    make_and_run(): coroutine يتصل ويشغّل حتى الانقطاع ثم يعود/يرفع.
    - خطأ عابر/قفل قاعدة: تراجع أسي ثم إعادة (قفل القاعدة يعني غالبًا
      عميلًا قديمًا لم يُغلق؛ الانتظار + قفل المالك يمنع التكرار).
    - FloodWait: ننتظر المدة الرسمية كاملة.
    - خطأ تفويض: إيقاف هذا الحساب فقط وإبلاغ مرة واحدة، بلا حلقة.
    """
    health = health or AccountHealth(uid=str(uid))
    backoff = backoff or BackoffPolicy()
    cycles = 0
    async with session_lock(str(session_path)):
        while True:
            cycles += 1
            health.state = "connecting"
            try:
                await make_and_run()
                # عودة طبيعية = انقطاع نظيف: نعيد الاتصال بتراجع قصير
                health.state = "backoff"
                health.last_disconnect = time.time()
                kind = "transient"
                delay = backoff.next_delay()
            except asyncio.CancelledError:
                health.state = "stopped"
                raise
            except BaseException as exc:  # عزل الحساب: لا ينتشر لبقية الحسابات
                kind = classify_error(exc)
                health.last_error_kind, health.last_error_at = kind, time.time()
                health.last_disconnect = time.time()
                log.warning("حساب %s: خطأ %s (%s)", uid, kind, type(exc).__name__)
                if kind == "auth":
                    health.state = "auth_expired"
                    if on_auth_expired:
                        try:
                            await on_auth_expired(uid)
                        except Exception:
                            log.exception("فشل إبلاغ انتهاء جلسة %s", uid)
                    return health
                if kind == "flood":
                    delay = flood_wait_seconds(exc)
                elif kind == "db_locked":
                    delay = max(10.0, backoff.next_delay())
                elif kind == "fatal":
                    delay = backoff.next_delay()
                else:
                    delay = backoff.next_delay()
                health.state = "backoff"
            health.reconnects += 1
            if max_cycles is not None and cycles >= max_cycles:
                health.state = "stopped"
                return health
            await sleep(delay)


async def supervise_task(name, coro_factory, *, backoff: BackoffPolicy | None = None,
                         sleep=asyncio.sleep, max_cycles: int | None = None):
    """إشراف مهمة طويلة (poll/watchdog/...) حتى لا يقتل فشلها بقية المهام
    كما يفعل asyncio.gather العاري."""
    backoff = backoff or BackoffPolicy(base=1.0, cap=60.0)
    cycles = 0
    while True:
        cycles += 1
        try:
            await coro_factory()
            log.warning("مهمة %s انتهت، إعادة تشغيل", name)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            log.warning("مهمة %s فشلت (%s)، إعادة بتراجع", name, type(exc).__name__)
        if max_cycles is not None and cycles >= max_cycles:
            return
        await sleep(backoff.next_delay())
