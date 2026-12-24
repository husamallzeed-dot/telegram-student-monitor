import main

def test_requests():
    assert main.is_request("احد يسوي مشاريع")
    assert main.is_request("بنات أحد تعرف أحد يحل واجب محاسبة؟")
    assert main.is_request("وين ألقى سكاليف باركود؟")
    assert main.is_request("ابي عذر طبي صحتي")

def test_rejects():
    assert not main.is_request("سلام عليكم كيف الحال")
    assert not main.is_request("خصم على حل الواجبات تواصل واتساب")
    assert not main.is_request("https://t.me/example")
    assert not main.is_request("واجبات")

def test_menu_only_two_buttons():
    buttons = main.menu_markup(False)["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == ["status", "toggle"]
