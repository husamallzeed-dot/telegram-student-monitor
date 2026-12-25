# اختبارات النسخة الخامسة: بيانات صناعية/مجهولة فقط، لا جلسة ولا إنتاج.
import json, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import phase3
import main
from main import classify_message, alert_mode_allows, next_alert_mode


def test_ledger_journal_no_full_rewrite():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "processing_ledger.json"
        # snapshot قديم ضخم كما في الإنتاج
        old = {f"k{i}": {"state": "classified", "attempts": 0,
                          "ts": int(time.time()) - 3 * 86400} for i in range(5000)}
        p.write_text(json.dumps(old), encoding="utf-8")
        led = phase3.ProcessingLedger(p)
        assert len(led.items) < 100, "classified القديم يُضغط عند الترحيل"
        k, new = led.begin("u1", -100, 42)
        assert new
        led.transition(k, "processing")
        led.transition(k, "notified", label="confirmed", score=90)
        snap_size = p.stat().st_size
        for i in range(200):
            kk, _ = led.begin("u1", -100, 1000 + i)
            led.transition(kk, "classified", label="irrelevant")
        assert p.stat().st_size == snap_size, "الانتقالات لا تعيد كتابة الـsnapshot"
        assert led.journal.stat().st_size > 0
        # إعادة تحميل: idempotency محفوظة من الـjournal
        led2 = phase3.ProcessingLedger(p)
        assert led2.begin("u1", -100, 42)[1] is False
        assert led2.already_notified(k)
        # سطر journal ناقص لا يكسر التحميل
        with led2.journal.open("a", encoding="utf-8") as fh:
            fh.write('{"k": "broken", "v": {')
        led3 = phase3.ProcessingLedger(p)
        assert led3.already_notified(k)
    print("ok ledger journal")


def test_real_feedback_guards():
    # أمثلة مجهولة من تقييمات حقيقية كانت تنبيهات خاطئة
    dua = "جمعة مباركة يا شباب اللهم اني اسالك في هذه الساعة المباركة ان تيسر لي امري وترزقني"
    assert classify_message(dua)["label"] == "irrelevant"
    job = "السلام عليكم من يبي وظيفه يدخل بي مبلغ بسيط يكلمني على الخاص وادله على شخص يشرح له طريقه الاشتراك"
    assert classify_message(job)["label"] == "ad"
    steps = "خطوات اصدار شهادة مدد واجور 1 الدخول الى موقع التامينات الاجتماعية 2 اختيار تسجيل الدخول افراد"
    assert classify_message(steps)["label"] == "irrelevant"
    offer = "اول شي التاسيس عندك تاسيس اكتمال بس باشتراك ب 290 وبعد كل قاعده خشي المنصه تدربي عليها"
    assert classify_message(offer)["label"] in ("ad", "irrelevant", "weak")
    # طلبات حقيقية لا تتأثر بالحراس
    assert classify_message("ابي احد يصمم لي عرض بوربوينت ضروري تسليمي بكره")["label"] == "confirmed"
    assert classify_message("مين يعرف احد يدقق البحث لغويا")["label"] in ("confirmed", "probable")
    assert classify_message("ابي احد يحل الواجب عني")["label"] == "review"
    print("ok feedback guards")


def test_alert_modes():
    strong = {"label": "confirmed", "score": 85, "priority_score": 80}
    weak = {"label": "probable", "score": 55, "priority_score": 40}
    assert alert_mode_allows({}, weak)
    assert alert_mode_allows({"alert_mode": "strong"}, strong)
    assert not alert_mode_allows({"alert_mode": "strong"}, weak)
    assert alert_mode_allows({"alert_mode": "urgent"}, strong)
    assert not alert_mode_allows({"alert_mode": "urgent"}, weak)
    assert alert_mode_allows({"alert_mode": "urgent"}, weak, custom=True)
    rec = {}
    assert [next_alert_mode(rec) for _ in range(3)] == ["strong", "urgent", "all"]
    print("ok alert modes")


def test_candidate_cache_and_rotation():
    with tempfile.TemporaryDirectory() as d:
        old_file, old_cache = main.CANDIDATES_FILE, main._CANDIDATE_HASHES
        try:
            main.CANDIDATES_FILE = Path(d) / "candidates.jsonl"
            main._CANDIDATE_HASHES = None
            r = {"label": "weak", "service": "تصميم عام", "score": 40}
            main.record_candidate("نص مرشح للاختبار", r)
            main.record_candidate("نص مرشح للاختبار", r)  # مكرر: لا يُكتب ثانية
            lines = main.CANDIDATES_FILE.read_text(encoding="utf-8").splitlines()
            assert len(lines) == 1
            # تدوير jsonl عند تجاوز الحجم
            big = Path(d) / "recent.jsonl"
            for i in range(50):
                main._append_jsonl(big, {"i": i, "x": "y" * 100},
                                   max_bytes=2000, keep_lines=10)
            assert len(big.read_text(encoding="utf-8").splitlines()) <= 20
            assert big.stat().st_size <= 2000 + 200
        finally:
            main.CANDIDATES_FILE, main._CANDIDATE_HASHES = old_file, old_cache
    print("ok candidate cache")


def test_no_copy_button_and_version():
    import ui_format
    markup = ui_format.client_settings_markup(False, 2, "strong")
    datas = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
    assert "alertmode" in datas
    assert not any("copy" in d for d in datas)
    assert classify_message("ابي احد يصمم عرض بوربوينت")["version"] == "5.0.0"
    print("ok ui/version")


if __name__ == "__main__":
    test_ledger_journal_no_full_rewrite()
    test_real_feedback_guards()
    test_alert_modes()
    test_candidate_cache_and_rotation()
    test_no_copy_button_and_version()
    print("phase5 tests ok")
