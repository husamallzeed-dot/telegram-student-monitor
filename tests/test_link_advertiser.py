# تركيز الروابط + بصمة المعلن (>6 قروبات مرصودة). أمثلة مصنوعة للاختبار.
import sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent.parent))
from main import (analyze_links, classify_message as c, advertiser_verdict,
                  advertiser_count, ADVERTISER_TTL_SECONDS)

WA = "https://chat.whatsapp.com/AbCdEfGhIjKlMnOp"
TG = "https://t.me/+AbCdEfGhIjKlMn"

def label(x): return c(x)["label"]

def main():
    # روابط دعوة/تواصل وحدها أو مع دعوة/عرض = إعلان
    assert label(WA) == "ad"
    assert label(TG) == "ad"
    assert label(f"انضموا قروبنا {TG}") == "ad"
    assert label("قروبنا للخدمات chat whatsapp com/AbCdEfGhIjKlMnOp") == "ad"
    assert label("حياكم انضموا t . me / + AbCdEfGhIjKl") == "ad"
    assert label("hxxps://t[.]me/joinchat/AbCdEfGh حياكم") == "ad"
    assert label("للتواصل واتساب wa.me/966500000000 نسوي مشاريع ونحل واجبات") == "ad"
    assert label("ابي احد يسوي لي برزنتيشن للتواصل wa.me/966500000000") == "ad"
    assert label("اشترك في قناتنا https://whatsapp.com/channel/AbCdEfGh") == "ad"
    assert label("رابط القروب https://t.me/studentgroup123") == "ad"
    assert label("نوفر حل واجبات ومشاريع وتكاليف للتواصل واتساب") == "ad"
    # طلب مشروع واضح مع رابط محتوى/مرفق يمر
    assert label("ابي احد يراجع بحثي ويدققه لغويا هذا ملف البحث "
                 "https://drive.google.com/file/d/abc") in ("confirmed", "probable")
    assert label("ابي احد ينسق لي البحث هذا رابط الملف "
                 "https://example.com/file.pdf") in ("confirmed", "probable")
    assert label("ابي احد يصمم لي بوستر للمشروع") in ("confirmed", "probable")
    # طلب واضح مع رابط دعوة وبلا كلمات انضمام/تواصل: يمر أولًا ويُرصد
    disguised = f"ابي احد يشرح لي الماده قبل الفاينل {TG}"
    assert label(disguised) in ("confirmed", "probable")
    # الغش يبقى مراجعة بلا تنبيه حتى مع رابط
    assert label(f"ابي احد يحل واجباتي {WA}") == "review"
    assert label("تنبيه مهم مشكلة الكاميرا الثانية تواصل مع الدعم الفني") == "irrelevant"
    # تحليل الأنواع
    assert analyze_links(WA)["invite"] and analyze_links(TG)["invite"]
    assert analyze_links("wa.me/966500000000")["contact"]
    assert analyze_links("https://drive.google.com/file/d/x")["content"]
    assert not analyze_links("ابي احد يشرح لي الماده")["any"]

    # بصمة المعلن: 6 قروبات لا تحظر، السابع يحظر رسائل الروابط/الإعلانات
    store, now = {}, time.time()
    for g in range(1, 7):
        count, reject, new = advertiser_verdict(
            store, "admin", "777", -1000 - g, disguised, c(disguised), now)
        assert count == g and not reject and new, (g, count, reject)
    # نفس القروب مرة أخرى لا يُحسب مرتين (حسابا المالك/النائب نفس النطاق)
    count, reject, new = advertiser_verdict(
        store, "admin", "777", -1001, disguised, c(disguised), now)
    assert count == 6 and not reject and not new
    # القروب السابع: معلن، تُرفض رسالة رابطه حتى لو صيغت كطلب
    count, reject, new = advertiser_verdict(
        store, "admin", "777", -1007, disguised, c(disguised), now)
    assert count == 7 and reject and new
    # طلب مشروع واضح بلا رابط/عرض من نفس المرسل لا يُحظر حظرًا أعمى
    plain = "ابي احد يشرح لي الماده قبل الفاينل"
    count, reject, _ = advertiser_verdict(store, "admin", "777", -1008,
                                          plain, c(plain), now)
    assert count == 7 and not reject
    # عزل مشترك آخر: عدّه مستقل من الصفر
    count, reject, _ = advertiser_verdict(store, "client-9", "777", -1001,
                                          disguised, c(disguised), now)
    assert count == 1 and not reject
    # رسالة عادية بلا رابط/إعلان لا تُعدّ (منع تسميم العدّ لطالب نشط)
    store2 = {}
    for g in range(1, 10):
        count, reject, _ = advertiser_verdict(
            store2, "admin", "888", -2000 - g,
            "السلام عليكم متى موعد المحاضره", c("السلام عليكم متى موعد المحاضره"), now)
    assert count == 0 and not reject
    # هوية غير موثوقة (قناة/مشرف مجهول) لا تُعدّ
    count, reject, _ = advertiser_verdict(store2, "admin", "-100123", -2001,
                                          disguised, c(disguised), now)
    assert count == 0 and not reject
    # انتهاء الرصد القديم
    old = now - ADVERTISER_TTL_SECONDS - 10
    store3 = {}
    advertiser_verdict(store3, "admin", "999", -3001, disguised, c(disguised), old)
    assert advertiser_count(store3, "admin", "999", now) == 0
    # لا أرقام/معرفات خام في التخزين: بصمات فقط
    blob = repr(store)
    assert "777" not in blob and "1007" not in blob

    # سرعة
    samples = [disguised, WA, plain,
               "ابي احد يراجع بحثي https://drive.google.com/file/d/abc"] * 250
    t0 = time.perf_counter()
    for x in samples: c(x)
    ms = (time.perf_counter() - t0) / len(samples) * 1000
    print(f"link/advertiser tests ok; classify {ms:.3f} ms/msg")
    assert ms < 5

if __name__ == "__main__":
    main()
