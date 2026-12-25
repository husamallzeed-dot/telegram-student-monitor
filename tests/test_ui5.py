"""اختبارات UI5: قائمة حديثة، إشعار بلا نسخ، تنقل، Mini App، initData."""
import asyncio
import hashlib
import hmac
import json
import os
import pathlib
import sys
import time
import zlib
from urllib.parse import urlencode

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("BOT_TOKEN", "123456:TESTTOKEN")
os.environ.setdefault("ALERT_BOT_CHAT_ID", "111")
import ui_format as ui  # noqa: E402
import main as M  # noqa: E402

R = {"label": "confirmed", "service": "تصميم عروض", "priority": "عالية",
     "score": 80, "confidence": 90, "reasons": []}


def datas(m):
    return [b.get("callback_data") for row in m["inline_keyboard"] for b in row]


def test_home_menus_short():
    owner = M.menu_markup(False)
    assert datas(owner) == ["recent", "clients", "toggle_confirm", "admin"]
    client = M.client_menu({"expires": time.time() + 86400 * 20})
    assert datas(client) == ["recent", "account", "myphrases", "mute", "csettings"]
    assert datas(M.client_menu({"expires": 0})) == ["reqact"]
    txt = ui.format_client_status(True, 24, True, 3)
    assert "خدمتك تعمل الآن" in txt and "▰▰▰▰▱" in txt
    assert ui.validate_markup(owner) == [] and ui.validate_markup(client) == []


def test_opportunity_no_copy_and_colors():
    out = ui.format_opportunity(R, "أبي <b>عرضًا</b> للمادة", group="قروب", who="طالب")
    assert "🟢" in out and "<blockquote>" in out and "&lt;b&gt;" in out
    long = ui.format_opportunity(R, "أبي عرضًا " * 60)
    assert "<blockquote expandable>" in long
    prob = ui.format_opportunity({**R, "label": "probable"}, "يمكن أحتاج عرض")
    assert "🟡" in prob and "تحقق منها" in prob
    urgent = ui.format_opportunity({**R, "score": 95}, "أبي عرض الآن")
    assert "🔴" in urgent
    m = ui.alert_markup("h1", link_url="https://t.me/c/1/2")
    flat = [b for row in m["inline_keyboard"] for b in row]
    assert all("copy_text" not in b and "نسخ" not in b["text"] for b in flat)
    assert datas(m) == [None, "fb:ok:h1", "fb:no:h1", "fbmore:h1"]
    styles = {b.get("callback_data"): b.get("style") for b in flat}
    assert styles["fb:ok:h1"] == "success" and styles["fb:no:h1"] == "danger"
    exp = ui.alert_markup("h1", expanded=True)
    for cb in ("fb:ad:h1", "fb:wrong:h1", "fb:important:h1", "fb:unrelated:h1",
               "fb:wrong_duplicate:h1", "fb:later:h1"):
        assert cb in datas(exp)
    assert ui.validate_markup(m) == [] and ui.validate_markup(exp) == []
    ev = ui.evaluated_markup()
    assert ev["inline_keyboard"][0][0].get("disabled") == {}
    assert ui.validate_markup(ev) == []


def test_accounts_hide_ids_and_settings():
    out = ui.format_accounts(True, [("عميل <b>", True, 10, True)])
    assert "&lt;b&gt;" in out and "123456789" not in out
    st = {"min_score": 50, "probable_alerts": True, "dedup_hours": 48,
          "daily_report": False, "report_hour": 21}
    assert "●━━" in str(ui.settings_markup(st))
    assert ui.validate_markup(ui.settings_markup(st)) == []
    assert ui.validate_markup(ui.settings_markup(st, advanced=True)) == []
    assert datas(ui.report_markup(1)) == ["report7", "admin"]
    assert datas(ui.report_markup(7)) == ["admin"]


def test_rich_and_widget_prototypes_no_copy():
    payload = ui.rich_opportunity_payload(R, "أبي عرضًا", "قروب", "طالب",
                                          "https://t.me/c/1/2", "h1")
    assert payload["rich_message"]["is_rtl"] is True and payload["rich_message"]["blocks"]
    blob = json.dumps(payload, ensure_ascii=False)
    assert "نسخ" not in blob and "copy" not in blob
    html = ui.widget_dashboard_html(True, 24, 3)
    assert 'dir="rtl"' in html and "نسخ" not in html
    assert len(html.encode()) <= 32768
    assert len(zlib.compress(html.encode(), 9)) <= 4096


def test_miniapp_file_and_initdata():
    html = (pathlib.Path(__file__).resolve().parents[1] /
            "miniapp" / "index.html").read_text(encoding="utf-8")
    assert 'dir="rtl"' in html and "telegram-web-app.js" in html
    assert "نسخ الطلب" not in html and "BOT_TOKEN" not in html
    token = "123456:TESTTOKEN"
    pairs = {"auth_date": str(int(time.time())),
             "user": json.dumps({"id": 111, "first_name": "Remal"})}
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    assert M.validate_init_data(urlencode(pairs), token) is not None
    pairs["user"] = json.dumps({"id": 999})
    assert M.validate_init_data(urlencode(pairs), token) is None


class FakeResp:
    status_code = 200

    def json(self):
        return {"ok": True, "result": True}


class FakeHTTP:
    def __init__(self):
        self.calls = []

    async def post(self, url, json=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[-1], json or {}))
        return FakeResp()


def cb(data, uid=111, mid=10):
    return {"callback_query": {"id": "cb1", "data": data,
                               "from": {"id": uid},
                               "message": {"message_id": mid, "chat": {"id": uid}}}}


def test_navigation_simulation():
    async def run():
        bot = M.SimpleBot()
        bot.bot_token = "123456:TESTTOKEN"
        bot.owner_id = "111"
        bot._http = FakeHTTP()
        bot.connected = 2
        for data in ("home", "admin", "settings", "settings_adv", "settings",
                     "admin", "clients", "recent", "toggle_confirm", "home",
                     "report", "report7", "health", "review", "categories"):
            await bot.handle_update(cb(data))
        methods = [m for m, _ in bot._http.calls]
        assert "editMessageText" in methods  # تنقل في نفس الرسالة
        texts = [p.get("text", "") for _, p in bot._http.calls]
        assert any("خدمتك تعمل الآن" in t for t in texts)
        assert any("إيقاف المراقبة؟" in t for t in texts)
        assert bot.paused is False  # التأكيد لم يوقف شيئًا
        # توسيع التقييم ثم تقييم: toast + زر معطّل، بلا قائمة كاملة
        bot.pending_fb["h9"] = {"text": "x", "label": "confirmed",
                                "service": "عروض", "link": "https://t.me/c/1/2"}
        bot._http.calls.clear()
        await bot.handle_update(cb("fbmore:h9", mid=20))
        await bot.handle_update(cb("fb:ok:h9", mid=20))
        methods = [m for m, _ in bot._http.calls]
        assert "editMessageReplyMarkup" in methods
        assert "answerCallbackQuery" in methods
        last_markup = [p for m, p in bot._http.calls
                       if m == "editMessageReplyMarkup"][-1]["reply_markup"]
        assert last_markup["inline_keyboard"][0][0].get("disabled") == {}
        # Mini App: زر web_app عند ضبط رابط HTTPS + بيانات إجراء
        bot.miniapp_url = "https://example.github.io/app/"
        home = bot.home_markup("111", True)
        assert home["inline_keyboard"][0][0]["web_app"]["url"].startswith(
            "https://example.github.io/app/?d=")
        bot._http.calls.clear()
        await bot.handle_update({"message": {
            "from": {"id": 111}, "chat": {"id": 111},
            "web_app_data": {"data": json.dumps({"action": "recent"})}}})
        assert bot._http.calls  # رد على إجراء التطبيق
        await bot.handle_update({"message": {
            "from": {"id": 111}, "chat": {"id": 111},
            "web_app_data": {"data": json.dumps({"action": "evil"})}}})
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("ui5 tests ok")
