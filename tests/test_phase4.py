"""اختبارات المرحلة الرابعة: قوالب، هروب، حدود، أزرار، RTL نصيًا، تباين."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import ui_format as ui  # noqa: E402
from main import classify_message, format_alert, menu_markup, client_menu, settings_markup  # noqa: E402

R = {"label": "confirmed", "service": "تصميم عروض تقديمية", "services": ["تصميم عروض تقديمية", "تنسيق"],
     "priority": "عالية", "score": 90, "confidence": 94, "ad_probability": 0,
     "reasons": ["طلب مباشر"]}


def test_card_escapes_and_no_percent_confidence():
    out = ui.format_opportunity(R, "نص <script>alert(1)</script> & خطر",
                                group="مجموعة <b>س</b>", who="طالب <i>ص</i>",
                                link_url="https://t.me/c/123/45")
    assert "&lt;script&gt;" in out and "<script>" not in out
    assert "الثقة: مرتفعة" in out and "94%" not in out
    assert "درجة الفرصة: 90/100" in out and "فتح الرسالة" in out
    assert len(out) <= ui.MAX_MESSAGE


def test_bad_link_dropped_and_optional_fields():
    out = ui.format_opportunity(R, "أبي عرض", link_url="https://evil.example/x")
    assert "evil" not in out and "المصدر" not in out and "المرسل" not in out


def test_long_mixed_rtl_text_clamped():
    long_text = ("أبي أحد يرتب لي العرض PowerPoint 😀 https://example.com " * 200)
    out = ui.format_opportunity(R, long_text, group="مجموعة " * 50, who="اسم " * 50)
    assert len(out) <= ui.MAX_MESSAGE
    assert ui.clamp_message("سطر\n" * 2000).__len__() <= ui.MAX_MESSAGE
    assert len(ui.clamp_message("x" * 9000, ui.MAX_CAPTION)) <= ui.MAX_CAPTION


def test_states_and_fallback():
    for kind in ("welcome", "help", "empty", "loading", "error", "success",
                 "failure", "review", "ad", "duplicate", "edited", "deleted", "mixed"):
        assert ui.format_state(kind, "تفصيل <b>خطر</b>").find("&lt;b&gt;") > 0
    assert ui.safe(lambda: 1 / 0).startswith("حدث خطأ")


def test_buttons_callback_compatible():
    m = ui.alert_markup("abc123", copy_text="نص الطلب", link_url="https://t.me/c/1/2")
    datas = [b.get("callback_data") for row in m["inline_keyboard"] for b in row]
    for expected in ("fb:ok:abc123", "fb:no:abc123", "fb:ad:abc123",
                     "fb:wrong:abc123", "fb:important:abc123",
                     "fb:unrelated:abc123", "fb:wrong_duplicate:abc123",
                     "fb:later:abc123"):
        assert expected in datas, expected
    assert ui.validate_markup(m) == []
    assert ui.validate_markup(menu_markup(False)) == []
    assert ui.validate_markup(client_menu({"expires": 0})) == []
    st = {"min_score": 50, "probable_alerts": True, "dedup_hours": 48,
          "daily_report": True, "report_hour": 21}
    assert ui.validate_markup(settings_markup(st)) == []
    assert "50" in ui.format_settings(st) and "مفعّل" in ui.format_settings(st)
    bad = {"inline_keyboard": [[{"text": "x", "callback_data": "y" * 100}]]}
    assert ui.validate_markup(bad)


def test_report_empty_and_filled():
    assert "لا توجد نتائج" in ui.format_report({}, 1)
    stats = {"2026-12-25": {"processed": 10, "alerts": 2, "confirmed": 2,
                             "probable": 0, "ad": 3, "review": 1, "weak": 1,
                             "duplicate": 1, "irrelevant": 2, "score_sum": 160,
                             "ms_sum": 4.0, "by_service": {"تصميم <b>": 2}}}
    out = ui.format_report(stats, 1)
    assert "تقرير اليوم" in out and "Asia/Aden" in out and "&lt;b&gt;" in out


def test_contrast_wcag_aa():
    c = ui.TOKENS["color"]
    assert ui.contrast_ratio(c["text_on_dark"], c["bg_dark"]) >= 4.5
    assert ui.contrast_ratio(c["text_on_light"], c["bg_light"]) >= 4.5
    assert ui.contrast_ratio("#FFFFFF", c["primary"]) >= 4.5


def test_classification_unchanged_samples():
    assert classify_message("أحد يعرف شخص يسوي عروض بوربوينت؟ عندي تسليم قريب")["label"] == "confirmed"
    assert classify_message("نقدم جميع الخدمات الطلابية للتواصل واتساب")["label"] == "ad"
    assert classify_message("ابي احد يحل واجبات")["label"] == "review"
    alert = format_alert(R, "نص <b>خطر</b>", "مجموعة", "طالب")
    assert "&lt;b&gt;" in alert and "/100" in alert


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("phase4 tests ok")
