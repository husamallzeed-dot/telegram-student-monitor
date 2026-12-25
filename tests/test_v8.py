"""اختبارات النسخة الثامنة: مواعيد، اهتمامات، هدوء، مسار فرص، صحة، صفحة."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import main
import ui_format
import v8


def test_deadline_extraction_and_card():
    r = main.classify_message("ابي احد يسوي لي عرض بوربوينت اليوم قبل التسليم ضروري")
    assert r["label"] == "confirmed" and r.get("deadline") == "اليوم"
    card = ui_format.format_opportunity(r, "نص", group="قروب", who="أحمد",
                                        username="ahmad")
    assert "⏰ الموعد المذكور: اليوم" in card and "@ahmad" in card
    r2 = main.classify_message("احتاج مدقق لغوي للرسالة بكره")
    assert r2.get("deadline") == "غدًا"
    r3 = main.classify_message("احتاج مدقق لغوي للرسالة")
    assert not r3.get("deadline")


def test_pipeline_buttons_no_copy():
    m = ui_format.alert_markup("abc123", link_url="https://t.me/c/1/2")
    flat = [b for row in m["inline_keyboard"] for b in row]
    cbs = [b.get("callback_data", "") for b in flat]
    assert "fb:contact:abc123" in cbs and "fb:deal:abc123" in cbs
    assert not any("copy" in c or "نسخ" in b.get("text", "") for b, c in zip(flat, cbs))
    pm = ui_format.pipeline_markup("abc123", "contact")
    pcbs = [b.get("callback_data", "") for row in pm["inline_keyboard"] for b in row]
    assert "fb:deal:abc123" in pcbs


def test_interests_filter():
    rec = {"interests": ["عروض وتصميم"]}
    pres = {"service": "تصميم عروض تقديمية", "services": ["تصميم عروض تقديمية"]}
    proof = {"service": "تدقيق لغوي", "services": ["تدقيق لغوي"]}
    assert v8.interests_allow(rec, pres)
    assert not v8.interests_allow(rec, proof)
    assert v8.interests_allow(rec, proof, custom=True)  # جملة مخصصة تمر
    assert v8.interests_allow({}, proof)  # فارغ = الكل
    assert v8.clean_interests(["عروض وتصميم", "غير موجود"]) == ["عروض وتصميم"]


def test_quiet_hours():
    rec = {"quiet": {"on": True, "start": 1, "end": 7}}
    normal = {"score": 75, "priority_score": 50}
    urgent = {"score": 95, "priority_score": 50}
    today = {"score": 75, "priority_score": 50, "deadline": "اليوم"}
    assert v8.in_quiet_hours(rec, hour=3)
    assert not v8.in_quiet_hours(rec, hour=12)
    assert not v8.quiet_allows(rec, normal, hour=3)   # يُحفظ
    assert v8.quiet_allows(rec, urgent, hour=3)       # العاجل يمر
    assert v8.quiet_allows(rec, today, hour=3)        # طلب اليوم يمر
    assert v8.quiet_allows(rec, normal, custom=True, hour=3)
    assert v8.quiet_allows({}, normal, hour=3)        # مغلق افتراضيًا
    wrap = {"quiet": {"on": True, "start": 23, "end": 6}}
    assert v8.in_quiet_hours(wrap, hour=0) and v8.in_quiet_hours(wrap, hour=23)
    assert not v8.in_quiet_hours(wrap, hour=10)


def test_funnel_trend_health():
    stats = {"2026-12-25": {"alerts": 10, "contacted": 4, "deals": 2,
                             "by_hour": {"20": 5, "21": 2},
                             "by_service": {"تصميم عروض تقديمية": 6}},
             "2026-12-26": {"alerts": 5, "contacted": 1, "deals": 1,
                             "by_hour": {"20": 3}, "by_service": {"تدقيق لغوي": 2}}}
    f = v8.funnel(stats, 7)
    assert f == {"alerts": 15, "contacted": 5, "deals": 3, "conv": 20}
    assert v8.trend(stats, 7)[-1] == ["12-26", 5]
    assert v8.peak_hour(stats, 7) == "20:00"
    assert v8.top_services(stats, 7)[0][0] == "تصميم عروض تقديمية"
    assert v8.precision(44, 6) == 88
    assert v8.health_score(2, 2, 0, 0, False) == 100
    assert v8.health_score(1, 2, 0, 0, False) == 75
    assert v8.health_score(2, 2, 0, 0, True) == 80


def test_classify_cache_consistent():
    a = main.classify_message("مين يعرف مصمم انفوجرافيك للمادة")
    b = main.classify_message("مين يعرف مصمم انفوجرافيك للمادة")
    assert a["label"] == b["label"] == "confirmed" and a["score"] == b["score"]
    # الاستبعاد لا يتجاوزه أي شيء جديد
    assert main.classify_message("ابي احد يحل واجباتي اليوم")["label"] == "review"
    assert main.classify_message("نقدم جميع الخدمات للتواصل واتساب")["label"] == "ad"


def test_page_v8():
    root = pathlib.Path(__file__).resolve().parent.parent
    html = (root / "docs" / "index.html").read_text(encoding="utf-8")
    for marker in ("مسار فرصك", "اهتمامات الخدمة", "ساعات الهدوء",
                   "صحة التشغيل", "النسخة الثامنة", "interestChips",
                   "quietTrack", "funDeals"):
        assert marker in html, marker
    assert "نسخ الطلب" not in html
    import xml.etree.ElementTree as ET
    ET.fromstring((root / "docs" / "app.xhtml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("v8 tests passed")
