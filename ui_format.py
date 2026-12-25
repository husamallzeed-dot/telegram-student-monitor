"""طبقة عرض مركزية لرسائل Telegram — المرحلة الرابعة (UI/UX).

تفصل البيانات عن العرض: كل قالب هنا يستقبل قيمًا خامًا ويهربها بنفسه،
ويحترم حد Telegram (4096 محرفًا)، ويرجع نصًا بديلًا آمنًا عند أي فشل.
لا منطق تصنيف هنا، ولا تغيير في callback_data الحالية.
لغة عربية مهنية بسيطة، أيقونات باعتدال، دون أسماء مزخرفة.
"""
from __future__ import annotations

import html
import re
import time

MAX_MESSAGE = 4096
MAX_CAPTION = 1024
MAX_CALLBACK_BYTES = 64
DIVIDER = "━━━━━━━━━━━━━━"

# --- رموز التصميم (للوحة اختيارية مستقبلية؛ Telegram يتحكم في ثيمه) ---
TOKENS = {
    "color": {
        "bg_dark": "#111827", "primary": "#4F46E5", "accent": "#06B6D4",
        "success": "#10B981", "warning": "#F59E0B", "danger": "#EF4444",
        "bg_light": "#F8FAFC", "text_muted": "#64748B",
        "text_on_dark": "#F8FAFC", "text_on_light": "#111827",
    },
    "spacing": [4, 8, 12, 16, 24, 32],
    "radius": {"sm": 6, "md": 10, "lg": 16},
    "font": {"family": "'Tajawal','Cairo',system-ui,sans-serif",
             "note": "خط نظام بديل؛ لا تحميل خارجي في Telegram"},
    "icon": {"opportunity": "🎯", "probable": "🔎", "urgent": "🔥",
             "review": "📝", "ad": "📢", "duplicate": "♻️", "edited": "✏️",
             "deleted": "🗑", "error": "⚠️", "report": "📊",
             "settings": "⚙️", "status": "📡", "empty": "📭", "ok": "✅"},
}


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast_ratio(fg: str, bg: str) -> float:
    """نسبة تباين WCAG بين لونين سداسيين."""
    l1, l2 = sorted((_lum(fg), _lum(bg)), reverse=True)
    return round((l1 + 0.05) / (l2 + 0.05), 2)


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=False)


def clip(text: str, limit: int) -> str:
    """قص آمن على النص الخام قبل الهروب، مع علامة حذف واضحة."""
    t = "" if text is None else str(text)
    return t if len(t) <= limit else t[: max(0, limit - 1)].rstrip() + "…"


def clamp_message(text: str, limit: int = MAX_MESSAGE) -> str:
    """ضمان عدم تجاوز حد Telegram؛ القص على حدود سطر قدر الإمكان."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 20]
    nl = cut.rfind("\n")
    if nl > limit // 2:
        cut = cut[:nl]
    # إغلاق وسوم مفتوحة بسيطة حتى لا يرفض Telegram الرسالة
    for tag in ("b", "i", "code"):
        if cut.count(f"<{tag}>") > cut.count(f"</{tag}>"):
            cut += f"</{tag}>"
    return cut + "\n… (مختصر)"


def safe(render, fallback: str = "حدث خطأ في عرض الرسالة. جرّب «الحالة».") -> str:
    """فشل تنسيق رسالة واحدة لا يوقف المعالجة: نص بديل آمن."""
    try:
        return clamp_message(render())
    except Exception:
        return fallback


def confidence_label(value) -> str:
    """الثقة غير معايرة ميدانيًا، فلا تُعرض كنسبة مئوية مضللة."""
    try:
        v = int(value)
    except Exception:
        return "غير مؤكدة"
    return "مرتفعة" if v >= 80 else "متوسطة" if v >= 55 else "منخفضة"


def _valid_link(url: str) -> bool:
    return bool(re.fullmatch(r"https://t\.me/[A-Za-z0-9_/\-]+", url or ""))


# --- بطاقة الفرصة الموحدة ---
def format_opportunity(result: dict, text: str, group: str = "", who: str = "",
                       link_url: str = "", when: str = "") -> str:
    label = result.get("label")
    urgent = str(result.get("priority", "")) in ("عالية جدًا", "عالية") and label == "confirmed"
    if label == "probable":
        title = f"{TOKENS['icon']['probable']} فرصة محتملة — تحتاج تحقق"
    elif urgent:
        title = f"{TOKENS['icon']['urgent']} فرصة طلابية — أولوية عالية"
    else:
        title = f"{TOKENS['icon']['opportunity']} فرصة طلابية جديدة"
    services = [s for s in (result.get("services") or []) if s]
    service = result.get("service") or (services[0] if services else "طلب جامعي")
    extra = "، ".join(services[1:3])
    reasons = "، ".join(clip(r, 60) for r in (result.get("reasons") or [])[:3])
    lines = [f"<b>{title}</b>", DIVIDER,
             f"الخدمة: {esc(service)}" + (f" (+ {esc(extra)})" if extra else ""),
             f"الأولوية: {esc(result.get('priority') or 'متوسطة')}",
             f"درجة الفرصة: {int(result.get('score') or 0)}/100",
             f"الثقة: {confidence_label(result.get('confidence'))}"]
    if group:
        lines.append(f"المصدر: {esc(clip(group, 80))}")
    if who:
        lines.append(f"المرسل: {esc(clip(who, 60))}")
    lines.append(f"الوقت: {esc(when or time.strftime('%Y-%m-%d %H:%M'))}")
    lines += [DIVIDER, f"«{esc(clip(text, 700))}»"]
    if reasons:
        lines.append(f"سبب الالتقاط: {esc(reasons)}")
    if _valid_link(link_url):
        lines.append(f'<a href="{html.escape(link_url, quote=True)}">فتح الرسالة</a>')
    return clamp_message("\n".join(lines))


def alert_markup(feedback_hash: str, copy_text: str = "", link_url: str = "") -> dict:
    """أزرار التنبيه: الأساسي أولًا، وcallback_data كما هي حاليًا تمامًا."""
    h = feedback_hash
    rows = []
    top = []
    if _valid_link(link_url):
        top.append({"text": "فتح الرسالة", "url": link_url})
    if copy_text:
        top.append({"text": "نسخ الطلب", "copy_text": {"text": clip(copy_text, 256)}})
    if top:
        rows.append(top)
    rows += [
        [{"text": "✅ مناسبة", "callback_data": f"fb:ok:{h}"},
         {"text": "🚫 ليست طلبًا", "callback_data": f"fb:no:{h}"}],
        [{"text": "📢 إعلان", "callback_data": f"fb:ad:{h}"},
         {"text": "🏷 تصنيف خاطئ", "callback_data": f"fb:wrong:{h}"},
         {"text": "⭐ مهمة جدًا", "callback_data": f"fb:important:{h}"}],
        [{"text": "غير مرتبطة", "callback_data": f"fb:unrelated:{h}"},
         {"text": "مكررة خطأً", "callback_data": f"fb:wrong_duplicate:{h}"},
         {"text": "مراجعة لاحقًا", "callback_data": f"fb:later:{h}"}],
    ]
    return {"inline_keyboard": rows}


# --- قوالب الحالات ---
_STATE = {
    "welcome": ("👋 أهلًا بك", "هذا البوت يرصد طلبات الخدمات الطلابية المشروعة وينبّهك فورًا. اختر من القائمة."),
    "help": ("المساعدة", "الحالة لعرض الاتصال، تقرير اليوم للإحصائيات، الإعدادات لضبط الحد والتنبيهات، واختبر رسالة لتجربة التصنيف."),
    "empty": ("📭 لا شيء بعد", "لا توجد نتائج لعرضها الآن."),
    "loading": ("⏳ جارٍ التحميل", "لحظة واحدة…"),
    "error": ("⚠️ حدث خطأ", "لم تكتمل العملية. جرّب مرة أخرى، وإذا تكرر الخطأ راجع «الحالة»."),
    "success": ("✅ تم", "اكتملت العملية."),
    "failure": ("⚠️ لم يكتمل", "لم تُنفذ العملية. لم يتغير شيء."),
    "review": ("📝 تحتاج مراجعة", "رسالة غير مؤكدة، محفوظة للمراجعة دون تنبيه فوري."),
    "ad": ("📢 إعلان مستبعد", "صُنفت الرسالة إعلان مقدم خدمة ولم يُرسل تنبيه."),
    "duplicate": ("♻️ مكررة", "سبق التنبيه عن طلب مشابه، فلم يُكرر التنبيه."),
    "edited": ("✏️ رسالة معدّلة", "تغيّر نص رسالة سابقة وأعيد تقييمها."),
    "deleted": ("🗑 رسالة محذوفة", "حُذفت الرسالة من المصدر."),
    "mixed": ("🔎 رسالة مختلطة", "فيها طلب وإعلان معًا؛ عُرض جزء الطلب فقط للتحقق."),
}


def format_state(kind: str, detail: str = "") -> str:
    title, body = _STATE.get(kind, _STATE["error"])
    out = f"<b>{title}</b>\n{body}"
    if detail:
        out += f"\n{esc(clip(detail, 300))}"
    return clamp_message(out)


def format_test_result(result: dict) -> str:
    labels = {"confirmed": "طلب مؤكد", "probable": "طلب محتمل", "weak": "طلب ضعيف",
              "review": "مستبعد للمراجعة", "ad": "إعلان", "irrelevant": "غير ذات صلة"}
    decisions = {"send": "إرسال تنبيه", "review": "مراجعة دون تنبيه",
                 "ad": "استبعاد إعلان", "ignore": "تجاهل"}
    reasons = "، ".join(result.get("reasons") or []) or "-"
    return clamp_message(
        "<b>🧪 نتيجة الاختبار</b>\n"
        f"التصنيف: {esc(labels.get(result.get('label'), result.get('label')))}"
        f" — {esc(result.get('service') or '')}\n"
        f"درجة الفرصة: {int(result.get('score') or 0)}/100"
        f" | الأولوية: {esc(result.get('priority') or '-')}\n"
        f"الثقة: {confidence_label(result.get('confidence'))}\n"
        f"القرار: {esc(decisions.get(result.get('decision'), result.get('decision')))}\n"
        f"السبب: {esc(clip(reasons, 300))}")


def format_status(connected: int, total: int, paused: bool) -> str:
    return (f"<b>{TOKENS['icon']['status']} مراقبة المجموعات</b>\n"
            f"الحالة: {'متوقفة' if paused else 'تعمل'}\n"
            f"الحسابات المتصلة: {connected} من {total}\n"
            "التنبيه: عند وصول طلب كامل فقط")


def format_client_status(active: bool, days_left: int = 0, linked: bool = False,
                         alerts_today: int = 0) -> str:
    if not active:
        return ("<b>مراقبة المجموعات</b>\nاشتراكك غير مفعّل بعد. "
                "اضغط «طلب تفعيل الاشتراك».")
    return (f"<b>مراقبة المجموعات</b>\nالاشتراك: مفعّل، باقي {days_left} يوم\n"
            f"حسابك: {'مربوط' if linked else 'غير مربوط'}\n"
            f"تنبيهات اليوم: {alerts_today}")


# --- القوائم والإعدادات (القيم الحالية ظاهرة قبل أي تعديل) ---
def menu_markup(paused: bool) -> dict:
    toggle = "تشغيل المراقبة" if paused else "إيقاف المراقبة"
    return {"inline_keyboard": [
        [{"text": "الحالة", "callback_data": "status"},
         {"text": toggle, "callback_data": "toggle"}],
        [{"text": "إضافة جملة", "callback_data": "addphrase"},
         {"text": "جملي", "callback_data": "myphrases"}],
        [{"text": "العملاء", "callback_data": "clients"},
         {"text": "ربط حسابي", "callback_data": "link"}],
        [{"text": "تجربة تنبيه", "callback_data": "test"},
         {"text": "مراجعة التعلم", "callback_data": "review"}],
        [{"text": "📊 تقرير اليوم", "callback_data": "report"},
         {"text": "⚙️ الإعدادات", "callback_data": "settings"}],
        [{"text": "🧪 اختبر رسالة", "callback_data": "testmsg"},
         {"text": "التصنيفات", "callback_data": "categories"}]]}


def client_menu(active: bool, muted: bool = False) -> dict:
    if not active:
        return {"inline_keyboard": [[{"text": "طلب تفعيل الاشتراك",
                                      "callback_data": "reqact"}]]}
    return {"inline_keyboard": [
        [{"text": "الحالة", "callback_data": "status"},
         {"text": "ربط حسابي", "callback_data": "link"}],
        [{"text": "إضافة جملة", "callback_data": "addphrase"},
         {"text": "جملي", "callback_data": "myphrases"}],
        [{"text": "إلغاء الكتم" if muted else "كتم ساعة", "callback_data": "mute"},
         {"text": "تجربة تنبيه", "callback_data": "test"}]]}


def _onoff(v) -> str:
    return "مفعّل" if v else "موقف"


def format_settings(st: dict) -> str:
    return (f"<b>{TOKENS['icon']['settings']} الإعدادات</b>\n"
            f"حد الإرسال: {st['min_score']}/100\n"
            f"تنبيهات المحتمل: {_onoff(st['probable_alerts'])}\n"
            f"منع التكرار: {st['dedup_hours']} ساعة\n"
            f"التقرير اليومي: {_onoff(st['daily_report'])}"
            f" الساعة {st['report_hour']}:00\n"
            "اضغط أي زر للتغيير، وتظهر القيمة الجديدة فورًا.")


def settings_markup(st: dict) -> dict:
    return {"inline_keyboard": [
        [{"text": f"الحد {st['min_score']} −5", "callback_data": "set:min:-5"},
         {"text": f"الحد {st['min_score']} +5", "callback_data": "set:min:5"}],
        [{"text": f"المحتمل: {_onoff(st['probable_alerts'])}", "callback_data": "set:probable"},
         {"text": f"التكرار: {st['dedup_hours']} ساعة", "callback_data": "set:dedup"}],
        [{"text": f"التقرير اليومي: {_onoff(st['daily_report'])}", "callback_data": "set:report"},
         {"text": "رجوع", "callback_data": "status"}]]}


# --- التقارير ---
def format_report(stats: dict, days: int = 1, timezone: str = "Asia/Aden") -> str:
    keys = sorted(stats)[-days:] if stats else []
    agg = {k: 0 for k in ("processed", "confirmed", "probable", "weak", "review",
                          "ad", "irrelevant", "duplicate", "alerts",
                          "score_sum", "ms_sum")}
    services: dict = {}
    for k in keys:
        d = stats.get(k, {})
        for f in agg:
            agg[f] += d.get(f, 0)
        for svc, n in (d.get("by_service") or {}).items():
            services[svc] = services.get(svc, 0) + n
    if not agg["processed"]:
        title = "تقرير اليوم" if days == 1 else f"تقرير آخر {days} أيام"
        return f"<b>{TOKENS['icon']['report']} {title}</b>\n{esc(_STATE['empty'][1])}"
    avg_score = round(agg["score_sum"] / agg["alerts"]) if agg["alerts"] else 0
    avg_ms = round(agg["ms_sum"] / agg["processed"], 2)
    top = "، ".join(f"{k} ({v})" for k, v in
                    sorted(services.items(), key=lambda x: -x[1])[:5]) or "لا تنبيهات بعد"
    title = "تقرير اليوم" if days == 1 else f"تقرير آخر {days} أيام"
    period = keys[0] if len(keys) == 1 else f"{keys[0]} إلى {keys[-1]}"
    return clamp_message(
        f"<b>{TOKENS['icon']['report']} {title}</b>\n"
        f"الفترة: {esc(period)} ({esc(timezone)})\n"
        f"رسائل معالجة: {agg['processed']}\n"
        f"تنبيهات مرسلة: {agg['alerts']} (مؤكد {agg['confirmed']}، محتمل {agg['probable']})\n"
        f"إعلانات مستبعدة: {agg['ad']} | مراجعة/مستبعد: {agg['review']} | ضعيفة: {agg['weak']}\n"
        f"مكررة: {agg['duplicate']} | غير ذات صلة: {agg['irrelevant']}\n"
        f"متوسط درجة الفرصة: {avg_score}/100 | متوسط المعالجة: {avg_ms}ms\n"
        f"أكثر التصنيفات: {esc(top)}")


def validate_markup(markup: dict) -> list:
    """أخطاء أزرار: callback أطول من حد Telegram أو زر بلا فعل."""
    errors = []
    for row in (markup or {}).get("inline_keyboard", []):
        for btn in row:
            data = btn.get("callback_data")
            if data is not None and len(data.encode()) > MAX_CALLBACK_BYTES:
                errors.append(f"callback طويل: {data[:30]}")
            if not any(k in btn for k in ("callback_data", "url", "copy_text")):
                errors.append(f"زر بلا فعل: {btn.get('text')}")
            if btn.get("url") and not _valid_link(btn["url"]):
                errors.append(f"رابط غير موثوق: {btn['url'][:40]}")
    return errors
