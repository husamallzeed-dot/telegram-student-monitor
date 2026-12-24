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

def test_menu_simple_buttons():
    rows = main.menu_markup(False)["inline_keyboard"]
    assert [b["callback_data"] for b in rows[0]] == ["status", "toggle"]
    assert rows[1][0]["callback_data"] == "test"
    assert "تعمل" in main.status_text(2, 2, False)

def test_abgha_and_rejects():
    assert main.is_request("ابغى مشروع جاهز")
    assert main.is_request("ابغى عذر طبي صحتي كم سعره")
    assert main.is_request("احتاج احد يسوي مشاريع")
    assert not main.is_request("ابغى قناة ملخصات قون")
    assert not main.is_request("تنصحوني انزل المواد ولا لا مين يكتب اسئلة الفاينل")
    assert not main.is_request("اذكر اول موضوع كانو طالبين تسوي بوستر")
