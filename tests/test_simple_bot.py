import sys, time
sys.path.insert(0, ".")
from main import is_request, phrase_match, is_active, client_menu, menu_markup

def test_requests():
    assert is_request("ابغى مشروع جاهز")
    assert not is_request("ابغى قناة ملخصات")

def test_phrases():
    assert phrase_match("تكفون ابغى أحد يسوي لي بحث تخرج ضروري",
                        ["ابغى أحد يسوي لي بحث تخرج"])

def test_clients():
    assert is_active({"expires": time.time() + 100})
    assert not is_active({"expires": 0})
    assert client_menu({"expires": 0})["inline_keyboard"][0][0]["callback_data"] == "reqact"

def test_menu():
    assert menu_markup(False)["inline_keyboard"][1][0]["callback_data"] == "addphrase"
