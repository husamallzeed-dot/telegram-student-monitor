"""حتى 5 حسابات لكل مشترك: حد، عزل، فصل، انتهاء اشتراك."""
import asyncio
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("BOT_TOKEN", "123456:TESTTOKEN")
os.environ.setdefault("ALERT_BOT_CHAT_ID", "111")
import main as M  # noqa: E402
import ui_format as ui  # noqa: E402


def test_limit_five_and_duplicate():
    rec = {"expires": time.time() + 9999, "accounts": []}
    for slot in range(1, 6):
        assert M.add_account_record(rec, slot, f"+96650000000{slot}", 1000 + slot, f"حساب {slot}")
    assert len(M.account_records(rec)) == 5
    assert not M.can_add_account(rec)
    assert M.next_account_slot(rec) is None
    assert not M.add_account_record(rec, 6, "+966500000006", 1006)
    assert not M.add_account_record(rec, 5, "+966500000001", 1001)  # نفس الحساب بخانة أخرى
    assert all("96650000000" not in str(x.get("phone_masked")) for x in rec["accounts"])
    assert M.remove_account_record(rec, 3)
    assert M.next_account_slot(rec) == 3


def test_legacy_is_slot_one():
    rec = {"expires": time.time() + 9999}
    rows = M.account_records(rec, legacy_exists=True)
    assert [x["slot"] for x in rows] == [1]
    assert M.next_account_slot(rec, legacy_exists=True) == 2
    assert M.add_account_record(rec, 2, "+966511111111", 2002, "ثانٍ")
    assert [x["slot"] for x in M.account_records(rec, legacy_exists=True)] == [1, 2]


def test_isolation_dedup_and_ui_no_copy():
    store = M.dedup_record([], "client-a", "ابي احد يصمم لي عرض بوربوينت", 48)
    assert M.dedup_check(store, "client-a", "ابي احد يصمم لي عرض بوربوينت", 48)
    assert not M.dedup_check(store, "client-b", "ابي احد يصمم لي عرض بوربوينت", 48)
    view = [(i, f"+9665•••000{i}", True) for i in range(1, 6)]
    txt = ui.format_account(True, 20, True, view)
    assert "5 من 5" in txt and "نسخ" not in txt
    markup = ui.account_markup(view, can_add=False)
    datas = [b.get("callback_data") for row in markup["inline_keyboard"] for b in row]
    assert "link" not in datas
    assert [d for d in datas if d and d.startswith("unlink:")] == [f"unlink:{i}" for i in range(1, 6)]
    assert ui.validate_markup(markup) == []


class FakeClient:
    def __init__(self):
        self.connected = True
        self.disconnected = False

    def is_connected(self):
        return self.connected

    async def disconnect(self):
        self.connected = False
        self.disconnected = True


def test_expiry_stops_all_accounts_only_that_client():
    bot = object.__new__(M.SimpleBot)
    bot.owner_id = "111"
    bot.paused = False
    bot.clients = []
    bot.by_user = {}
    bot._account_tasks = {}
    bot.connected = 0
    bot.store = {
        "222": {"expires": time.time() - 10, "reminded": [3, 1], "phrases": []},
        "333": {"expires": time.time() + 99999, "reminded": [], "phrases": []},
    }
    sent = []

    async def fake_send(text, markup=None, chat_id=None, queue=False):
        sent.append((chat_id, text))
        return True

    bot.send = fake_send
    clients = {}
    for uid in ("222", "333"):
        bot.by_user[uid] = {}
        for slot in range(1, 6):
            c = FakeClient()
            clients[(uid, slot)] = c
            bot.by_user[uid][slot] = c
            bot.clients.append(c)
    asyncio.run(bot.check_subscriptions())
    assert "222" not in bot.by_user
    assert all(clients[("222", s)].disconnected for s in range(1, 6))
    assert len(bot.by_user["333"]) == 5
    assert all(not clients[("333", s)].disconnected for s in range(1, 6))
    assert sent and sent[0][0] == "222"
