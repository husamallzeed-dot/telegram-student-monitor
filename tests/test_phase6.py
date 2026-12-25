"""اختبارات النسخة السادسة: صفحة Mini App حديثة + تعلّم آمن من الاقتراحات."""
import base64
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("BOT_TOKEN", "123456:TESTTOKEN")
os.environ.setdefault("ALERT_BOT_CHAT_ID", "111")
import main as M  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_page_modern_light_no_copy_no_secrets():
    for rel in ("docs/index.html", "miniapp/index.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        assert 'dir="rtl"' in html and "telegram-web-app.js" in html
        assert "النسخة السادسة" in html and "حساباتي" in html
        assert "وضع التنبيه" in html and "التعلم من اقتراحاتك" in html
        assert "نسخ الطلب" not in html and "BOT_TOKEN" not in html
        assert "966568197943" not in html
        assert len(html.encode()) < 32768  # خفيفة على الجوال


def _payload(bot, uid, is_owner):
    bot.miniapp_url = "https://example.github.io/app/"
    url = bot.home_markup(uid, is_owner)["inline_keyboard"][0][0]["web_app"]["url"]
    d = url.split("d=", 1)[1]
    d += "=" * (-len(d) % 4)
    return json.loads(base64.urlsafe_b64decode(d))


def test_payload_v6_admin_and_client():
    bot = M.SimpleBot()
    bot.owner_id = "111"
    bot.deputy_ids = {"222"}
    bot.connected = 2
    bot.store["222"] = {"phrases": ["أبي عرض"], "expires": 9999999999,
                        "alert_mode": "strong",
                        "accounts": [{"slot": 1, "phone_masked": "+966•••7943"}]}
    admin = _payload(bot, "222", True)
    assert admin["v"] == 6 and admin["role"] == "deputy"
    assert admin["alert_mode"] == "strong" and admin["phrases"] == 1
    assert admin["accounts_list"] and "966568197943" not in json.dumps(admin)
    assert set(admin["learning"]) == {"ok", "no", "candidates"}
    client = _payload(bot, "333", False)
    assert client["role"] == "client" and client["learning"] is None
    assert client["connected"] is None  # لا إحصاءات إدارة للمشترك


def test_learning_summary_counts_only():
    bot = M.SimpleBot()
    s = bot.learning_summary()
    assert set(s) == {"ok", "no", "candidates"}
    assert all(isinstance(v, int) and v >= 0 for v in s.values())


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("phase6 tests ok")
