# اختبارات المرحلة الثالثة على بيانات صناعية/مجهولة فقط؛ لا جلسة ولا إنتاج.
import sys, tempfile, time, statistics
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase3
from main import classify_message, _classify_message_v2, normalize
from phase3_dataset import CASES

def main():
    # مقارنة ظل على نفس البيانات + بوابة تراجع
    rep = phase3.shadow_compare(CASES, _classify_message_v2, classify_message)
    print("shadow old", rep["old"]); print("shadow new", rep["new"])
    print("disagreements", len(rep["disagreements"]))
    assert rep["new"]["f1"] >= rep["old"]["f1"]
    assert phase3.regression_gate(rep["old"], rep["new"])["accept"]
    worse = dict(rep["new"], precision=0.5, recall=0.5, f1=0.5, fp=99)
    assert not phase3.regression_gate(rep["new"], worse)["accept"]

    # سياق/مختلط/متخفٍ/متعدد/محظور
    assert classify_message("مين يعرف أحد؟", "احتاج مصمم لمشروع الجامعة")["label"] == "probable"
    assert classify_message("مين يعرف أحد؟", "وين قاعة المحاضرة؟")["label"] == "irrelevant"
    assert classify_message("أبي أحد يصمم لي عرض، هذا رقمي للتواصل")["label"] in ("confirmed", "probable")
    assert classify_message("جربت واحد يسوي عروض وطلع شغله ممتاز، اللي يبي رقمه يكلمني خاص")["label"] == "ad"
    r = classify_message("أحتاج تنسيق وورد وتدقيق لغوي وتوثيق مراجع")
    assert len(r["services"]) >= 2 and r["trace"] and "priority_score" in r
    for blocked in ["أبي أحد يحل الواجب عني", "مين يدخل الاختبار بدالي؟",
                    "أحتاج عذر طبي بباركود", "أبي وحدة تحضر عني وتثبت حضوري"]:
        assert classify_message(blocked)["label"] == "review", blocked
    assert phase3.rule_conflicts() == []
    assert phase3.uncertainty_zone(52) and not phase3.uncertainty_zone(80)

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # سجل معالجة: idempotency وحالات وفشل نهائي وترحيل/احتفاظ
        led = phase3.ProcessingLedger(td / "ledger.json", max_attempts=2)
        k, new = led.begin("u", 1, 10); assert new
        k2, new2 = led.begin("u", 1, 10); assert k == k2 and not new2
        led.transition(k, "processing"); led.transition(k, "classified", label="probable")
        led.transition(k, "notified"); assert led.already_notified(k)
        led2 = phase3.ProcessingLedger(td / "ledger.json")  # إعادة تشغيل تقرأ الحالة
        assert led2.already_notified(k)
        kf, _ = led.begin("u", 1, 11)
        led.transition(kf, "failed", error="x"); item = led.transition(kf, "failed", error="x")
        assert item["state"] == "dead" and len(led.dead()) == 1
        st = phase3.migrate_settings({"min_score": 65, "dedup_hours": 72})
        assert st["min_score"] == 65 and st["dedup_hours"] == 72 and st["phase3_enabled"] is False

        # سجل أخطاء مجهول + ملخص
        phase3.record_error(td / "err.jsonl", "request_missed", "نص خاص", "weak", "probable")
        assert phase3.error_summary(td / "err.jsonl") == {"request_missed": 1}
        assert "نص خاص" not in (td / "err.jsonl").read_text(encoding="utf-8")

        # احتفاظ/إخفاء
        old = td / "recent.jsonl"
        old.write_text('{"ts": %d, "text": "قديم"}\n{"ts": %d, "text": "جديد"}\n'
                       % (time.time() - 40 * 86400, time.time()), encoding="utf-8")
        out = phase3.prune_jsonl(old, retention_days=30)
        assert out == {"kept": 1, "dropped": 1, "anonymized": 0}

    # تكرار متقدم: نفس الرسالة/تشابه، وخدمة مختلفة لا تُحجب
    store = [{"uid": "u", "ts": time.time(), "norm": normalize("أبي مصمم عرض بوربوينت"),
              "tokens": ["مصمم", "عرض", "بوربوينت"], "service": "تصميم عروض تقديمية",
              "chat_id": 1, "msg_id": 5, "simhash": phase3.simhash(normalize("أبي مصمم عرض بوربوينت"))}]
    assert phase3.dedup_decision(store, "u", normalize("أبي مصمم عرض بوربوينت"),
                                 "تصميم عروض تقديمية", 48, chat_id=1, msg_id=5)["duplicate"]
    assert not phase3.dedup_decision(store, "u", normalize("أبي مدقق لغوي للبحث"),
                                     "تدقيق لغوي", 48)["duplicate"]

    # سياق نافذة/معدلة/صحة/طابور/تنبيه/مراجعة
    ctx = phase3.ContextWindow(per_chat=2)
    ctx.add(1, 1, "احتاج مصمم"); assert ctx.referenced(1, 1) == "احتاج مصمم"
    assert ctx.referenced(1, 99) == ""
    assert phase3.edited_decision("irrelevant", {"label": "probable"}) == "notify"
    assert phase3.edited_decision("probable", {"label": "probable"}) == "record_same"
    h = phase3.HealthMonitor(stall_seconds=10)
    assert h.check(connected=2)["ok"]  # هدوء مجموعات ليس عطلًا
    h.received(); h.last_received -= 100
    chk = h.check(connected=2); assert not chk["ok"] and chk["admin_alert"]
    assert not h.check(connected=2)["admin_alert"]  # تهدئة إنذارات
    q = phase3.BoundedQueue(2)
    assert q.put(1) and q.put(2) and not q.put(3) and q.depth() == 2
    assert phase3.alert_route({"label": "probable", "priority": "متوسطة"}, 12) == "digest"
    assert phase3.alert_route({"label": "confirmed", "priority": "عالية"}, 2, (23, 6)) == "quiet_hold"
    assert phase3.review_entry("u", "wrong_duplicate", {"text": "x"})["verdict"] == "wrong_duplicate"

    # ضغط آمن: نصوص فريدة لتجنب ذاكرة التصنيف، قياس p95 فعلي هنا
    times = []
    for i in range(600):
        text = CASES[i % len(CASES)][0] + f" رقم{i}"
        t0 = time.perf_counter(); classify_message(text); times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    print(f"load n=600 mean={statistics.mean(times):.3f} p50={times[300]:.3f} "
          f"p95={times[570]:.3f} p99={times[594]:.3f} ms/msg")
    assert times[570] < 20
    print("phase3 test ok")

if __name__ == "__main__":
    main()
