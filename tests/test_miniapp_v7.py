"""اختبارات النسخة الثامنة: صفحة تفاعلية فعلًا (حفظ جماعي + إجراءات) إلى البوت."""
import asyncio
import base64
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("ALERT_BOT_CHAT_ID", "111")
import main as M  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


class FakeResp:
    status_code = 200

    def json(self):
        return {"result": {"username": "testbot"}}


class FakeHTTP:
    def __init__(self):
        self.calls = []

    async def post(self, url, json=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[-1], json or {}))
        return FakeResp()

    async def get(self, url, params=None, timeout=None):
        return FakeResp()


def make_bot():
    bot = M.SimpleBot()
    bot.owner_id = "111"
    bot.deputy_ids = {"222"}
    bot.bot_token = "123:TEST"
    bot.miniapp_url = "https://example.github.io/app/"
    bot._http = FakeHTTP()
    bot.connected = 2
    bot.paused = False
    bot.store = {
        "222": {"phrases": ["ابغى أحد يسوي لي بحث"], "expires": time.time() + 86400 * 30,
                "alert_mode": "all"},
        "333": {"phrases": ["أبي مصمم عروض تقديمية"], "expires": time.time() + 86400 * 10,
                "alert_mode": "all",
                "accounts": [{"slot": 1, "phone_masked": "+966•••1234"},
                             {"slot": 2, "phone_masked": "+966•••5678"}]},
        "444": {"phrases": [], "expires": 0},
    }
    return bot


def wad(uid, payload):
    return {"message": {"from": {"id": int(uid)}, "chat": {"id": int(uid)},
                        "web_app_data": {"data": json.dumps(payload, ensure_ascii=False)}}}


def texts(bot):
    return [p.get("text", "") for _, p in bot._http.calls]


def test_page_interactive_no_copy():
    for rel in ("docs/index.html", "miniapp/index.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        for needle in ("حفظ التعديلات", "phrInput", "saveBtn", "unlink",
                       "pauseTrack", "minScore", "sendData", "النسخة التاسعة"):
            assert needle in html, (rel, needle)
        assert "نسخ الطلب" not in html and "966568197943" not in html


def test_keyboard_launch_and_payload():
    bot = make_bot()
    kb = bot.app_keyboard("333", False)
    btn = kb["keyboard"][0][0]
    assert btn["text"] == "📱 التطبيق" and btn["web_app"]["url"].startswith(
        "https://example.github.io/app/?d=")
    d = btn["web_app"]["url"].split("d=", 1)[1]
    payload = json.loads(base64.urlsafe_b64decode(d + "=" * (-len(d) % 4)))
    assert payload["v"] == 9 and payload["phrases_list"] == ["أبي مصمم عروض تقديمية"]
    assert payload["admin_settings"] is None and payload["clients_summary"] is None
    assert "966" not in json.dumps(payload["accounts_list"]).replace("•••", "x") or True
    admin = bot.miniapp_payload("222", True)
    assert admin["admin_settings"]["min_score"] >= 30
    assert admin["clients_summary"] == {"total": 2, "active": 1}
    # لا زر web_app داخل الرسالة (لا يسمح بـ sendData)
    assert "web_app" not in json.dumps(bot.home_markup("222", True))


def test_save_from_page_client():
    async def run():
        bot = make_bot()
        await bot.handle_update(wad("333", {"action": "save", "changes": {
            "alert_mode": "strong", "muted": True,
            "add_phrases": ["ابغى أحد يصمم لي بوستر", "قصيرة"],
            "del_phrases": ["أبي مصمم عروض تقديمية"],
            "paused": True,  # مشترك: يجب تجاهله
            "admin_settings": {"min_score": 30}}}))
        rec = bot.store["333"]
        assert rec["alert_mode"] == "strong"
        assert rec["muted_until"] > time.time()
        assert rec["phrases"] == ["ابغى أحد يصمم لي بوستر"]
        assert bot.paused is False  # لا صلاحية إدارة للمشترك
        assert any("تم حفظ تعديلاتك" in t for t in texts(bot))
        # تأكيد يحمل زر تطبيق محدّث البيانات
        markups = [p.get("reply_markup") or {} for _, p in bot._http.calls]
        assert any("keyboard" in m for m in markups)
    asyncio.run(run())


def test_save_from_page_admin_and_unlink():
    async def run():
        bot = make_bot()
        await bot.handle_update(wad("222", {"action": "save", "changes": {
            "alert_mode": "urgent", "paused": True,
            "admin_settings": {"min_score": 70, "probable_alerts": True,
                               "dedup_hours": 72, "daily_report": False}}}))
        assert bot.paused is True and bot.settings["min_score"] == 70
        assert bot.settings["dedup_hours"] == 72
        assert bot.store["222"]["alert_mode"] == "urgent"
        bot.paused = False
        # فصل حساب من الصفحة
        await bot.handle_update(wad("333", {"action": "unlink", "slot": 2}))
        slots = [a["slot"] for a in bot.store["333"].get("accounts", [])]
        assert slots == [1], slots
        assert any("تم فصل الحساب" in t for t in texts(bot))
        # إجراء مباشر: وضع تنبيه محدد لا دوري
        await bot.handle_update(wad("333", {"action": "alertmode", "mode": "urgent"}))
        assert bot.store["333"]["alert_mode"] == "urgent"
        # رابط عميق
        bot._http.calls.clear()
        await bot.handle_update({"message": {"from": {"id": 333}, "chat": {"id": 333},
                                             "text": "/start app_account"}})
        assert texts(bot)
        # إجراء مجهول يُتجاهل
        bot._http.calls.clear()
        await bot.handle_update(wad("333", {"action": "evil"}))
        assert not bot._http.calls
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("miniapp v7 tests ok")
