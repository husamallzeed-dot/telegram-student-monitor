"""محاكاة أخطاء استقرار دون شبكة ودون جلسات حقيقية."""
import asyncio
import random
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stability as st


class FloodWaitError(Exception):
    def __init__(self, seconds): self.seconds = seconds


class AuthKeyUnregisteredError(Exception):
    pass


def fake_sleep(delays):
    async def _sleep(d):
        delays.append(d)
    return _sleep


def test_classify():
    assert st.classify_error(ConnectionError("proxy refused")) == "transient"
    assert st.classify_error(sqlite3.OperationalError("database is locked")) == "db_locked"
    assert st.classify_error(FloodWaitError(30)) == "flood"
    assert st.classify_error(AuthKeyUnregisteredError()) == "auth"
    assert st.flood_wait_seconds(FloodWaitError(42)) == 42


def test_backoff_bounded_and_growing():
    b = st.BackoffPolicy(base=2, cap=30, jitter=0)
    delays = [b.next_delay() for _ in range(6)]
    assert delays == [2, 4, 8, 16, 30, 30]
    b.reset(); assert b.next_delay() == 2
    bj = st.BackoffPolicy(base=10, cap=10, jitter=0.25)
    for _ in range(20):
        assert 7.5 <= bj.next_delay(random.Random(1)) <= 12.5


def test_bounded_cache():
    c = st.BoundedTTLCache(maxsize=3, ttl=3600)
    for i in range(10):
        c[i] = str(i)
    assert len(c) == 3 and c.get(9) == "9" and c.get(0) is None


def test_account_recovers_after_network_and_db_lock():
    delays, calls = [], {"n": 0}

    async def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("Could not connect to proxy")
        if calls["n"] == 2:
            raise sqlite3.OperationalError("database is locked")
        return  # اتصال ناجح ثم انقطاع نظيف

    health = asyncio.run(st.supervise_account(
        "u1", "/tmp/fake1.session", flaky,
        backoff=st.BackoffPolicy(base=1, jitter=0),
        sleep=fake_sleep(delays), max_cycles=3))
    assert calls["n"] == 3 and health.reconnects == 3
    assert delays[1] >= 10  # قفل القاعدة: انتظار أطول قبل إعادة الفتح


def test_flood_wait_respected():
    delays = []

    async def flooded():
        raise FloodWaitError(77)

    asyncio.run(st.supervise_account(
        "u2", "/tmp/fake2.session", flooded,
        sleep=fake_sleep(delays), max_cycles=2))
    assert delays and delays[0] == 77


def test_auth_expired_stops_only_that_account():
    notified, other_calls = [], {"n": 0}

    async def dead():
        raise AuthKeyUnregisteredError()

    async def alive():
        other_calls["n"] += 1

    async def on_auth(uid):
        notified.append(uid)

    async def main():
        h1, h2 = await asyncio.gather(
            st.supervise_account("bad", "/tmp/fake3.session", dead,
                                 on_auth_expired=on_auth,
                                 sleep=fake_sleep([]), max_cycles=5),
            st.supervise_account("good", "/tmp/fake4.session", alive,
                                 sleep=fake_sleep([]), max_cycles=2))
        return h1, h2

    h1, h2 = asyncio.run(main())
    assert h1.state == "auth_expired" and notified == ["bad"]
    assert other_calls["n"] == 2  # الحساب السليم أكمل دون تأثر


def test_session_lock_single_owner():
    async def main():
        lock = st.session_lock("/tmp/fake5.session")
        await lock.acquire()
        try:
            task = asyncio.create_task(st.supervise_account(
                "x", "/tmp/fake5.session", lambda: asyncio.sleep(0),
                sleep=fake_sleep([]), max_cycles=1))
            await asyncio.sleep(0.05)
            assert not task.done()  # مالك ثانٍ ينتظر، لا يفتح الجلسة معًا
        finally:
            lock.release()
        await asyncio.wait_for(task, 1)

    asyncio.run(main())


def test_supervise_task_restarts():
    calls = {"n": 0}

    async def boom():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("poll failed")

    asyncio.run(st.supervise_task(
        "poll", boom, backoff=st.BackoffPolicy(base=1, jitter=0),
        sleep=fake_sleep([]), max_cycles=3))
    assert calls["n"] == 3


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("stability tests ok")
