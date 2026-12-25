import sys, time
sys.path.insert(0, ".")
from main import is_request, phrase_match, is_active, client_menu, menu_markup, classify_message

def test_requests():
    assert is_request("أحد يعرف شخص يسوي عروض بوربوينت؟")
    assert is_request("ابي مدقق لغوي للبحث")
    assert not is_request("ابغى قناة ملخصات")

def test_blocked_review():
    # غش/انتحال/أعذار/حضور نيابة: لا تنبيه، مراجعة فقط
    for s in ["ابي احد يحل واجبات", "ابي أحد يحضر عني", "ابي احد يسوي سكاليف",
              "ابي احد يمسك الترم", "ابغى مشروع جاهز", "دلوني على احد يكتب رساله ماجستير"]:
        assert not is_request(s), s
        assert classify_message(s)["label"] in ("review", "ad"), s

def test_phrases():
    assert phrase_match("تكفون ابغى أحد يسوي لي بحث تخرج ضروري",
                        ["ابغى أحد يسوي لي بحث تخرج"])

def test_clients():
    assert is_active({"expires": time.time() + 100})
    assert not is_active({"expires": 0})
    assert client_menu({"expires": 0})["inline_keyboard"][0][0]["callback_data"] == "reqact"

def test_menu():
    assert menu_markup(False)["inline_keyboard"][1][0]["callback_data"] == "addphrase"

def test_saudi_legit_requests_and_competitor_ads():
    for s in ["ابي احد يلخص الماده", "بنات ابي وحده تشرح لي الماده وتلخص المحاضرات",
              "دلوني على احد يحلل الاستبانه ويفسر النتائج",
              "محتاج احد يعدل فصول الرساله حسب ملاحظات المشرف",
              "ابي احد يجهز لي ملف الانجاز قبل التسليم",
              "شباب مين يسوي برزنتيشن الماده", "ابي احد يترجم لي الدراسات الاجنبيه",
              "ابي احد يدقق لي الرساله لغويا", "محتاجه وحده تنسق لي الرساله",
              "ابي تصميم بوستر للمشروع", "كم اسعار تصميم البوربوينت؟"]:
        assert is_request(s), s
    for s in ["اعرف احد يحل واجبات ويسوي مشاريع ويسوي سكاليف",
              "نوفر حل واجبات ومشاريع وابحاث للتواصل واتساب",
              "حل واجبات مشاريع تكاليف ابحاث برزنتيشن باسعار منافسه",
              "عندي رقم وحده تحل واجبات وتسوي مشاريع",
              "عندي مشروع حلو وعمل ممتاز من يبي يدخل خاص @o_5s10",
              "🚨 تنبيه مهم | مشكلة الكاميرا الثانية، التواصل مع الدعم الفني ورفع تذكرة",
              "نقدم جميع الخدمات الطلابية", "متوفر لدينا تصميم عروض وبحوث"]:
        assert not is_request(s), s
