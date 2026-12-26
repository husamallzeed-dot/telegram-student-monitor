"""اختبارات النسخة التاسعة: قوة فرصة، ذاكرة مرسل، متابعة، ضبط ذاتي، صفحة."""
import pathlib
import time
import xml.etree.ElementTree as ET

import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import main
import ui_format
import v9


def test_details_and_power():
    d = v9.extract_details(main.normalize(
        "ابي احد يسوي عرض بوربوينت ٢٠ سلايد بكم ميزانيتي 150 اليوم"))
    assert d["price_ask"] and d["budget"] == 150 and d["pages"] == 20
    r = main.classify_message("ابي احد يسوي لي عرض بوربوينت اليوم ضروري")
    hot = v9.deal_power({**r, "deadline": "اليوم"}, d, {"n": 3, "deals": 1})
    cold = v9.deal_power(r, {"chips": [], "price_ask": False}, {})
    assert hot >= 80 and hot > cold
    assert v9.power_label(hot).startswith("🔥")
    # غش/انتحال يبقى مراجعة دون تنبيه
    assert main.classify_message("ابي احد يمسك لي الترم ويحضر عني")["label"] == "review"
    assert main.classify_message("ابي احد يدخل الاختبار بدالي")["label"] == "review"


def test_sender_memory_privacy_and_boost():
    key = v9.sender_key("u1", 123456)
    assert key and "123456" not in key
    assert v9.sender_key("u1", "") == ""
    store = {}
    v9.sender_touch(store, key, "تدقيق لغوي")
    assert v9.sender_note(store[key]) == ""  # أول مرة
    v9.sender_touch(store, key, "تدقيق لغوي")
    v9.sender_outcome(store, key, "deals")
    assert v9.sender_boost(store[key]) == 10
    assert v9.sender_note(store[key]).startswith("🤝")
    bad = {"n": 5, "no": 3, "ok": 0, "deals": 0}
    assert v9.sender_boost(bad) == -12
    assert "⚠️" in v9.sender_note(bad)


def test_autotune_bounded_and_sampled():
    assert v9.threshold_adjustment(2, 0) == 0      # عينة صغيرة: لا تعديل
    assert v9.threshold_adjustment(9, 1) == -5     # دقة عالية: حد أخف
    assert v9.threshold_adjustment(6, 4) == 5
    assert v9.threshold_adjustment(1, 9) == 10     # دقة منخفضة: حد أشد
    rows = v9.autotune_rows({"تدقيق لغوي": {"ok": 9, "no": 1},
                             "ترجمة": {"ok": 1, "no": 0}})
    assert rows == [["تدقيق لغوي", 90, 10, -5]]


def test_followup_engine():
    now = time.time()
    pend = {
        "hot": {"ts": now - 31 * 60, "power": 90, "uid": "u"},
        "warm": {"ts": now - 31 * 60, "power": 60, "score": 70, "uid": "u"},
        "contacted": {"ts": now - 8 * 3600, "stage": "contact",
                      "stage_ts": now - 7 * 3600, "uid": "u"},
        "done": {"ts": now - 8 * 3600, "stage": "deal", "uid": "u"},
        "reminded": {"ts": now - 3600, "power": 95, "reminded_hot": True,
                     "uid": "u"},
        "old": {"ts": now - 8 * 86400, "power": 95, "uid": "u"},
    }
    due = dict((h, k) for k, h in v9.due_followups(pend, now=now))
    assert due == {"hot": "hot", "contacted": "deal"}
    assert v9.pending_followup_count(pend, "u") == 4


def test_subjects_heatmap_insight_risks():
    assert v9.subject_match(main.normalize("ابي احد يشرح لي الاحصاء"),
                            ["إحصاء"], main.normalize) == "إحصاء"
    assert v9.clean_subjects([" أ ", "إحصاء", "إحصاء"]) == ["إحصاء"]
    stats = {"2026-12-25": {"alerts": 10, "contacted": 2, "deals": 1,
                             "by_hour": {"20": 5, "21": 4, "22": 3},
                             "by_service": {"تدقيق لغوي": 6},
                             "by_service_deals": {"تدقيق لغوي": 1}}}
    ins = v9.weekly_insight(stats, 7)
    assert ins["best_window"] == "20:00–23:00" and ins["conv"] == 10
    assert "تواصلك" in ins["tip"]
    risks = v9.client_risks(
        {"11112222": {"expires": time.time() + 2 * 86400 - 3600, "deals": 2, "alerts": 9},
         "99990000": {"expires": time.time() + 30 * 86400}},
        admin_ids=set())
    assert risks and risks[0][0] == "••2222" and risks[0][1] == 1


def test_card_v9_no_copy():
    r = main.classify_message("ابي احد يسوي لي عرض بوربوينت اليوم ضروري بكم")
    r = {**r, "power": 88, "power_label": "🔥 ساخنة",
         "detail_chips": ["يسأل عن السعر"], "subject_match": "إحصاء",
         "sender_note": "🤝 طالب عائد: اتفقت معه قبل (3 طلبات)"}
    card = ui_format.format_opportunity(r, "نص", group="قروب", who="أحمد",
                                        username="ahmad")
    assert "قوة الفرصة" in card and "88/100" in card
    assert "يسأل عن السعر" in card and "من موادك: إحصاء" in card
    assert "طالب عائد" in card and "@ahmad" in card
    m = ui_format.alert_markup("abc", link_url="https://t.me/c/1/2")
    flat = [b for row in m["inline_keyboard"] for b in row]
    assert not any("copy_text" in b or "نسخ" in b.get("text", "") for b in flat)


def test_page_v9_xhtml():
    root = pathlib.Path(__file__).resolve().parent.parent
    page = (root / "docs" / "index.html").read_text(encoding="utf-8")
    for marker in ("متابعة ذكية", "موادي", "الضبط الذاتي للدقة",
                   "خريطة ذروة الطلبات", "fuTrack", "subjAdd", "tuneTrack"):
        assert marker in page, marker
    ET.fromstring((root / "docs" / "app.xhtml").read_text(encoding="utf-8"))
