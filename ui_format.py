"""طبقة عرض مركزية لرسائل Telegram — إعادة تصميم حديثة (UI5).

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
    for tag in ("blockquote", "b", "i", "code"):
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


# --- أدوات الشكل الحديث ---
RLM = "\u200f"
BUTTON_STYLES = {"primary", "success", "danger"}


def bar(value, maximum=100, segments=5) -> str:
    """شريط تقدم نصي ▰▰▰▱▱."""
    try:
        ratio = max(0.0, min(1.0, float(value) / float(maximum or 1)))
    except Exception:
        ratio = 0.0
    filled = int(round(ratio * segments))
    return "▰" * filled + "▱" * (segments - filled)


def color_bar(value, maximum=100, segments=5) -> str:
    """شريط قوة ملوّن بمربعات: أخضر قوي، أصفر متوسط، برتقالي/أحمر ضعيف.
    Rich HTML لا يقبل ألوانًا حرة، فالمربعات و<mark> و<code> والروابط
    وأزرار primary/success/danger هي أدوات التلوين الفعلية في تيليجرام."""
    try:
        ratio = max(0.0, min(1.0, float(value) / float(maximum or 1)))
    except Exception:
        ratio = 0.0
    filled = max(1, int(round(ratio * segments))) if ratio > 0 else 0
    square = ("🟩" if ratio >= 0.75 else "🟨" if ratio >= 0.5
              else "🟧" if ratio >= 0.3 else "🟥")
    return square * filled + "⬜" * (segments - filled)


def _bdi(value) -> str:
    """عزل اتجاه الأسماء المختلطة عربي/إنجليزي داخل سطر عربي."""
    return "\u2068" + esc(clip(value, 80)) + "\u2069"


def _btn(text, callback=None, style=None, url=None, copy=None, disabled=False):
    b = {"text": text}
    if style in BUTTON_STYLES:
        b["style"] = style
    if disabled:
        b["disabled"] = {}
    elif url:
        b["url"] = url
    elif copy is not None:
        b["copy_text"] = {"text": clip(copy, 256)}
    else:
        b["callback_data"] = callback
    return b


def back_markup(callback="home") -> dict:
    return {"inline_keyboard": [[_btn("↩ رجوع", callback)]]}


# --- بطاقة الفرصة ---
def format_opportunity(result: dict, text: str, group: str = "", who: str = "",
                       link_url: str = "", when: str = "",
                       username: str = "", sender_id: str = "") -> str:
    label = result.get("label")
    priority = str(result.get("priority") or "متوسطة")
    score = int(result.get("score") or 0)
    urgent = label == "confirmed" and (priority == "عالية جدًا" or score >= 90)
    if label == "probable":
        head = "🟡👀 فرصة محتملة"
    elif urgent:
        head = "🚨🔴 فرصة عاجلة"
    else:
        head = "✨🟢 فرصة جديدة"
    services = [s for s in (result.get("services") or []) if s]
    service = result.get("service") or (services[0] if services else "طلب جامعي")
    extra = "، ".join(services[1:3])
    body = clip(text, 1200)
    expandable = len(body) > 180 or body.count("\n") > 3
    quote_tag = "<blockquote expandable>" if expandable else "<blockquote>"
    lines = [f"{RLM}<b>{head}</b>",
             f"{RLM}🎯 <b>{esc(service)}</b>"
             + (f" <i>+ {esc(extra)}</i>" if extra else ""),
             f"{quote_tag}{esc(body)}</blockquote>"]
    # سطر قوة واحد يجمع القوة/الأولوية والموعد دون إطالة
    strength = []
    if result.get("power") is not None:
        strength.append(f"🔥 قوة الفرصة {color_bar(int(result['power']))} "
                        f"{int(result['power'])}/100"
                        + (f" {esc(str(result['power_label']))}"
                           if result.get("power_label") else ""))
    else:
        strength.append(f"⭐ الأولوية {color_bar(score)} {esc(priority)} · {score}/100")
    if result.get("deadline"):
        dl = str(result["deadline"])
        dot = "🔴" if any(w in dl for w in ("اليوم", "الآن", "ضروري", "قبل التسليم")) else "🟠"
        strength.append(f"⏰ {dot} {esc(dl)}")
    lines.append(RLM + "  ·  ".join(strength))
    chips = [str(c) for c in (result.get("detail_chips") or []) if c]
    if chips:
        lines.append(f"{RLM}🧩 {esc(' · '.join(chips[:5]))}")
    notes = []
    if result.get("subject_match"):
        notes.append(f"🎓 من موادك: {esc(str(result['subject_match']))}")
    if result.get("sender_note"):
        notes.append(esc(str(result["sender_note"])))
    if label == "probable":
        notes.append("⚠️ تحقق قبل التواصل")
    if notes:
        lines.append(RLM + "  ·  ".join(notes))
    # المرسل بسطر واضح مستقل: الاسم + @username رابطًا إن وُجد،
    # وإلا الاسم رابطًا لحسابه، دون رقم هاتف أبدًا.
    uname = re.sub(r"[^A-Za-z0-9_]", "", str(username or "").lstrip("@"))[:32]
    name = str(who or "").strip()
    if uname and f"(@{uname})" in name:
        name = name.replace(f"(@{uname})", "").strip()
    if uname:
        who_html = (f"{_bdi(name)} " if name else "") + \
            f'<a href="https://t.me/{uname}">@{uname}</a>'
    elif name and str(sender_id or "").isdigit():
        who_html = f'<a href="tg://user?id={sender_id}">{_bdi(name)}</a>'
    else:
        who_html = _bdi(name) if name else ""
    if who_html:
        lines.append(f"{RLM}👤 {who_html}")
    meta = []
    if group:
        meta.append(f"👥 {_bdi(group)}")
    if when:
        meta.append(f"🕐 {esc(when)}")
    if meta:
        lines.append(RLM + "  ·  ".join(meta))
    return clamp_message("\n".join(lines))


def rich_opportunity_message(result: dict, text: str, group: str = "",
                             who: str = "", link_url: str = "",
                             when: str = "", username: str = "",
                             sender_id: str = "") -> dict:
    """بطاقة Rich Message (Bot API 10.2+): عنوان، تمييز، اقتباس قابل
    للتوسيع، جدول مدمج، تفاصيل قابلة للطي، وزر فتح داخلي ملوّن.
    ترجع InputRichMessage جاهزًا لـsendRichMessage/editMessageText.
    بلا زر نسخ طلب، والمرسل واسم مستخدمه ظاهران دائمًا إن وُجدا."""
    label = result.get("label")
    priority = str(result.get("priority") or "متوسطة")
    score = int(result.get("score") or 0)
    urgent = label == "confirmed" and (priority == "عالية جدًا" or score >= 90)
    if label == "probable":
        head, banner, btn_style = "🟡👀 فرصة محتملة", "🟨" * 8, "primary"
    elif urgent:
        head, banner, btn_style = "🚨🔴 فرصة عاجلة", "🟥" * 8, "danger"
    else:
        head, banner, btn_style = "✨🟢 فرصة جديدة", "🟩" * 8, "success"
    services = [s for s in (result.get("services") or []) if s]
    service = result.get("service") or (services[0] if services else "طلب جامعي")
    extra = "، ".join(services[1:3])
    body = clip(text, 3000)
    expandable = len(body) > 180 or body.count("\n") > 3
    quote = (f"<blockquote expandable>{esc(body)}"
             f"<cite>طلب الطالب</cite></blockquote>" if expandable
             else f"<blockquote>{esc(body)}</blockquote>")
    parts = [f"<p>{banner}</p>",
             f"<h2><mark>{head}</mark></h2>",
             f"<p><mark>🎯 {esc(service)}</mark>"
             + (f" <code>+ {esc(extra)}</code>" if extra else "") + "</p>",
             quote]
    rows = []  # (المفتاح، قيمة HTML جاهزة ملوّنة ومهربّة)
    if result.get("power") is not None:
        power = int(result["power"])
        rows.append(("🔥 قوة الفرصة",
                     f"<mark>{color_bar(power)} {power}/100"
                     + (f" {esc(str(result['power_label']))}"
                        if result.get("power_label") else "") + "</mark>"))
    else:
        rows.append(("⭐ الأولوية",
                     f"<mark>{color_bar(score)} {esc(priority)}"
                     f" · {score}/100</mark>"))
    if result.get("deadline"):
        dl = str(result["deadline"])
        dot = "🔴" if any(w in dl for w in
                          ("اليوم", "الآن", "ضروري", "قبل التسليم")) else "🟠"
        rows.append(("⏰ الموعد", f"<mark>{dot} {esc(clip(dl, 80))}</mark>"))
    chips = [str(c) for c in (result.get("detail_chips") or []) if c]
    if chips:
        rows.append(("🧩 التفاصيل", " ".join(
            f"<code>{esc(clip(c, 40))}</code>" for c in chips[:5])))
    if result.get("subject_match"):
        rows.append(("🎓 من موادك",
                     f"<code>{esc(clip(str(result['subject_match']), 60))}</code>"))
    if result.get("sender_note"):
        rows.append(("🤝 المرسل", esc(clip(str(result["sender_note"]), 80))))
    uname = re.sub(r"[^A-Za-z0-9_]", "", str(username or "").lstrip("@"))[:32]
    name = str(who or "").strip()
    if uname and f"(@{uname})" in name:
        name = name.replace(f"(@{uname})", "").strip()
    if uname:
        who_html = (f"{_bdi(name)} " if name else "") + \
            f'<a href="https://t.me/{uname}">@{uname}</a>'
    elif name and str(sender_id or "").isdigit():
        who_html = f'<a href="tg://user?id={sender_id}">{_bdi(name)}</a>'
    else:
        who_html = _bdi(name) if name else ""
    if who_html:
        rows.append(("👤 المرسل", "🔵 " + who_html))
    if group:
        rows.append(("👥 المجموعة", "🟣 " + _bdi(clip(group, 80))))
    if when:
        rows.append(("🕐 الوقت", f"<code>{esc(clip(when, 30))}</code>"))
    trs = [f"<tr><td><b>{esc(key)}</b></td><td>{value}</td></tr>"
           for key, value in rows]
    if trs:
        parts.append("<table bordered striped compact>"
                     "<caption>🎨 تفاصيل الفرصة</caption>"
                     + "".join(trs) + "</table>")
    if label == "probable":
        parts.append("<aside>🟡 <b>تحقق قبل التواصل</b></aside>")
    reasons = "، ".join(str(r) for r in (result.get("reasons") or [])[:4])
    if reasons:
        parts.append(
            "<details><summary>🔎 لماذا التقطناها؟</summary>"
            f"<p>{esc(clip(reasons, 300))} · الدرجة {score}/100 · "
            f"الثقة {confidence_label(result.get('confidence'))}</p></details>")
    if _valid_link(link_url):
        parts.append(
            '<tg-button-row align="center">'
            f'<tg-button type="url" style="{btn_style}" url="{link_url}">'
            "↗ فتح الرسالة</tg-button></tg-button-row>")
    return {"html": "".join(parts), "is_rtl": True,
            "skip_entity_detection": True}


def alert_markup(feedback_hash: str, copy_text: str = "", link_url: str = "",
                 expanded: bool = False, include_open: bool = True) -> dict:
    """أزرار ملونة رسمية (Bot API 9.4+) مع أيقونات كبديل بصري.
    callback_data القديمة كما هي؛ التقييمات الثانوية خلف «خيارات التقييم».
    include_open=False حين يكون زر الفتح داخل بطاقة Rich نفسها."""
    h = feedback_hash
    rows = []
    # بطلب المستخدم: لا زر «نسخ الطلب» في إشعار الفرصة.
    if include_open and _valid_link(link_url):
        rows.append([_btn("↗ فتح الرسالة", url=link_url, style="primary")])
    rows.append([_btn("📩 تم التواصل", f"fb:contact:{h}", "primary"),
                 _btn("🤝 تم الاتفاق", f"fb:deal:{h}", "success")])
    rating = [_btn("✓ مناسبة", f"fb:ok:{h}", "success"),
              _btn("✕ ليست طلبًا", f"fb:no:{h}", "danger")]
    if not expanded:
        rating.append(_btn("••• تقييم", f"fbmore:{h}", "primary"))
    rows.append(rating)
    if expanded:
        rows += [
            [_btn("📢 إعلان", f"fb:ad:{h}", "danger"),
             _btn("🏷 تصنيف خاطئ", f"fb:wrong:{h}", "primary"),
             _btn("⭐ مهمة جدًا", f"fb:important:{h}", "success")],
            [_btn("غير مرتبطة", f"fb:unrelated:{h}", "danger"),
             _btn("مكررة خطأً", f"fb:wrong_duplicate:{h}", "primary"),
             _btn("مراجعة لاحقًا", f"fb:later:{h}", "primary")],
        ]
    return {"inline_keyboard": rows}


def pipeline_markup(feedback_hash: str, stage: str) -> dict:
    """بعد تسجيل التواصل/الاتفاق: تبقى خطوة الاتفاق والتقييم متاحتين."""
    h = feedback_hash
    label = "🤝 تم الاتفاق ✓" if stage == "deal" else "📩 تم التواصل ✓"
    rows = [[_btn(label, disabled=True)]]
    if stage == "contact":
        rows.append([_btn("🤝 تم الاتفاق", f"fb:deal:{h}", "success")])
    rows.append([_btn("✓ مناسبة", f"fb:ok:{h}", "success"),
                 _btn("✕ ليست طلبًا", f"fb:no:{h}", "danger")])
    return {"inline_keyboard": rows}


def evaluated_markup() -> dict:
    return {"inline_keyboard": [[_btn("✓ تم التقييم", disabled=True)]]}


# --- قوالب الحالات ---
_STATE = {
    "welcome": ("👋 أهلًا بك", "نراقب الفرص المناسبة لك ونرسلها فور ظهورها."),
    "help": ("المساعدة", "من القائمة: آخر الفرص، حسابك، جملي، والإعدادات. الأوامر القديمة ما زالت تعمل."),
    "empty": ("📭 لا شيء بعد", "لا توجد نتائج لعرضها الآن."),
    "loading": ("⏳ جارٍ التحميل", "لحظة واحدة…"),
    "error": ("⚠️ حدث خطأ", "لم تكتمل العملية. جرّب مرة أخرى."),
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
    out = f"{RLM}<b>{title}</b>\n{RLM}{body}"
    if detail:
        out += f"\n{RLM}{esc(clip(detail, 300))}"
    return clamp_message(out)


def format_test_result(result: dict) -> str:
    labels = {"confirmed": "طلب مؤكد", "probable": "طلب محتمل", "weak": "طلب ضعيف",
              "review": "مستبعد للمراجعة", "ad": "إعلان", "irrelevant": "غير ذات صلة"}
    decisions = {"send": "إرسال تنبيه", "review": "مراجعة دون تنبيه",
                 "ad": "استبعاد إعلان", "ignore": "تجاهل"}
    reasons = "، ".join(result.get("reasons") or []) or "-"
    score = int(result.get("score") or 0)
    return clamp_message(
        f"{RLM}<b>🧪 نتيجة الاختبار</b>\n"
        f"{RLM}{esc(labels.get(result.get('label'), result.get('label')))}"
        f" · {esc(result.get('service') or '')}\n"
        f"{RLM}الدرجة {bar(score)} {score}/100 · الأولوية {esc(result.get('priority') or '-')}\n"
        f"{RLM}الثقة: {confidence_label(result.get('confidence'))} · "
        f"القرار: {esc(decisions.get(result.get('decision'), result.get('decision')))}\n"
        f"{RLM}السبب: {esc(clip(reasons, 300))}")


# --- الرئيسية والحساب ---
def format_status(connected: int, total: int, paused: bool, alerts_today: int = 0) -> str:
    if paused:
        return (f"{RLM}🔴 <b>المراقبة متوقفة</b>\n"
                f"{RLM}لن تصلك فرص جديدة حتى تشغّلها.\n"
                f"{RLM}الحسابات المتصلة: {connected} من {total} · تنبيهات اليوم: {alerts_today}")
    return (f"{RLM}🟢 <b>خدمتك تعمل الآن</b>\n"
            f"{RLM}نراقب الفرص المناسبة ونرسلها فور ظهورها.\n"
            f"{RLM}الحسابات المتصلة: {connected} من {total} · تنبيهات اليوم: {alerts_today}")


def format_client_status(active: bool, days_left: int = 0, linked: bool = False,
                         alerts_today: int = 0, muted: bool = False,
                         linked_count: int | None = None) -> str:
    if not active:
        return (f"{RLM}👋 <b>أهلًا بك</b>\n"
                f"{RLM}اشتراكك غير مفعّل بعد. اطلب التفعيل ونبدأ مراقبة الفرص لك.")
    mute = " · الكتم مفعّل ساعة" if muted else ""
    n = linked_count if linked_count is not None else (1 if linked else 0)
    link = f"حساباتك المربوطة: {n} من 5" if n else "لا حسابات مربوطة بعد"
    return (f"{RLM}🟢 <b>خدمتك تعمل الآن</b>\n"
            f"{RLM}نراقب الفرص المناسبة لك ونرسلها فور ظهورها.\n"
            f"{RLM}الاشتراك {bar(days_left, 30)} باقي {days_left} يومًا\n"
            f"{RLM}{link} · تنبيهات اليوم: {alerts_today}{mute}")


def format_account(active: bool, days_left: int = 0, linked: bool = False,
                   accounts: list | None = None) -> str:
    """accounts: [(slot, label, connected)] حتى 5 حسابات للمشترك."""
    if not active:
        return f"{RLM}👤 <b>حساباتي</b>\n{RLM}الاشتراك غير مفعّل بعد."
    rows = accounts or ([(1, "حساب مربوط", True)] if linked else [])
    lines = [f"{RLM}👤 <b>حساباتي</b> · {len(rows)} من 5",
             (f"{RLM}الاشتراك مفعّل دائمًا" if days_left > 365 else
              f"{RLM}الاشتراك مفعّل · المدة {bar(days_left, 30)} باقي {days_left} يومًا"), ""]
    if rows:
        for slot, label, connected in rows[:5]:
            lines.append(f"{RLM}{'🟢' if connected else '🟡'} {slot}. {_bdi(label)}"
                         f"{'' if connected else ' · غير متصل الآن'}")
    else:
        lines.append(f"{RLM}لا حسابات مربوطة بعد. اربط أول رقم لبدء المراقبة.")
    if len(rows) < 5:
        lines.append(f"{RLM}تقدر تربط {5 - len(rows)} حسابات إضافية.")
    return clamp_message("\n".join(lines))


def format_accounts(owner_connected: bool, clients: list) -> str:
    """clients: [(name, active, days_left, linked)] دون معرفات طويلة."""
    lines = [f"{RLM}👥 <b>الحسابات</b>",
             f"{RLM}حسابك: {'متصل 🟢' if owner_connected else 'غير متصل 🔴'}", ""]
    if clients:
        lines.append(f"{RLM}<b>العملاء</b>")
        for name, active, days, linked in clients:
            count = linked if isinstance(linked, int) else (1 if linked else 0)
            state = (f"مفعّل · باقي {days} يومًا · حسابات {count} من 5"
                     if active else "غير مفعّل")
            lines.append(f"{RLM}• {_bdi(name)} — {state}")
    else:
        lines.append(f"{RLM}لا عملاء بعد.")
    return clamp_message("\n".join(lines))


def format_recent(items: list) -> str:
    """items: [(service, score, text)] الأحدث أولًا."""
    if not items:
        return f"{RLM}🎯 <b>آخر الفرص</b>\n{RLM}لا فرص بعد. أول فرصة مناسبة ستصلك هنا فورًا."
    lines = [f"{RLM}🎯 <b>آخر الفرص</b>"]
    for service, score, text in items[:5]:
        lines.append(f"{RLM}• {esc(clip(service, 40))} · {int(score or 0)}/100\n"
                     f"{RLM}  {esc(clip(text, 90))}")
    return clamp_message("\n".join(lines))


# --- القوائم ---
def menu_markup(paused: bool) -> dict:
    """رئيسية المالك: 4 أزرار فقط."""
    toggle = (_btn("▶ تشغيل المراقبة", "toggle", "success") if paused
              else _btn("⏸ إيقاف المراقبة", "toggle_confirm", "danger"))
    return {"inline_keyboard": [
        [_btn("🎯 آخر الفرص", "recent", "primary"), _btn("👤 حسابي", "account")],
        [_btn("👥 العملاء", "clients"), _btn("🛠 الإدارة", "admin")],
        [toggle]]}


def client_menu(active: bool, muted: bool = False) -> dict:
    if not active:
        return {"inline_keyboard": [[_btn("طلب تفعيل الاشتراك", "reqact", "success")]]}
    return {"inline_keyboard": [
        [_btn("🎯 آخر الفرص", "recent", "primary"), _btn("👤 حسابي", "account")],
        [_btn("✍️ جملي", "myphrases"),
         _btn("🔔 إلغاء الكتم" if muted else "🔕 كتم ساعة", "mute")],
        [_btn("⚙️ الإعدادات", "csettings")]]}


def admin_markup() -> dict:
    return {"inline_keyboard": [
        [_btn("📋 تقرير اليوم", "report"), _btn("⚙️ الإعدادات", "settings")],
        [_btn("✍️ جملي", "myphrases"), _btn("🧪 اختبار رسالة", "testmsg")],
        [_btn("📝 مراجعة التعلم", "review"), _btn("🏷 التصنيفات", "categories")],
        [_btn("📡 صحة النظام", "health")],
        [_btn("↩ رجوع", "home")]]}


def confirm_pause_markup() -> dict:
    return {"inline_keyboard": [[_btn("⏸ إيقاف", "toggle", "danger"),
                                  _btn("إلغاء", "home")]]}


def account_markup(accounts: list | None = None, can_add: bool = True) -> dict:
    """أزرار حسابات المشترك: إضافة حتى 5 وفصل كل حساب على حدة."""
    rows = []
    if can_add:
        rows.append([_btn("＋ ربط رقم جديد", "link", "primary")])
    for slot, label, _connected in (accounts or [])[:5]:
        rows.append([_btn(f"فصل {slot}. {clip(label, 28)}", f"unlink:{slot}", "danger")])
    rows.append([_btn("↩ رجوع", "home")])
    return {"inline_keyboard": rows}


def phrases_markup(page: int = 1, pages: int = 1) -> dict:
    rows = [[_btn("＋ إضافة جملة", "addphrase", "primary")]]
    if pages > 1:
        nav = []
        if page > 1: nav.append(_btn("‹ السابق", f"myphrases:{page - 1}"))
        nav.append(_btn(f"{page}/{pages}", "noop"))
        if page < pages: nav.append(_btn("التالي ›", f"myphrases:{page + 1}"))
        rows.append(nav)
    rows.append([_btn("↩ رجوع", "home")])
    return {"inline_keyboard": rows}


_MODE_LABELS = {"all": "🎯 كل الفرص", "strong": "💪 القوية فقط",
                "urgent": "🔴 العاجلة فقط"}

def client_settings_markup(muted: bool = False, linked_count: int = 0,
                           alert_mode: str = "all") -> dict:
    return {"inline_keyboard": [
        [_btn(_MODE_LABELS.get(alert_mode, _MODE_LABELS["all"]), "alertmode", "primary")],
        [_btn("🔔 الكتم ●━━ مفعّل" if muted else "🔕 الكتم ━━● موقف", "mute")],
        [_btn("✍️ جملي", "myphrases"),
         _btn(f"👤 حساباتي ({linked_count} من 5)", "account")],
        [_btn("↩ رجوع", "home")]]}


def _onoff(v) -> str:
    return "مفعّل" if v else "موقف"


def _switch(v) -> str:
    return "●━━ مفعّلة" if v else "━━● موقفة"


def format_settings(st: dict, advanced: bool = False) -> str:
    if advanced:
        return (f"{RLM}⚙️ <b>إعدادات متقدمة</b>\n"
                f"{RLM}حد الإرسال: {st['min_score']}/100\n"
                f"{RLM}منع التكرار: {st['dedup_hours']} ساعة")
    return (f"{RLM}⚙️ <b>الإعدادات</b>\n"
            f"{RLM}تنبيهات الفرص المحتملة: {_onoff(st['probable_alerts'])}\n"
            f"{RLM}التقرير اليومي: {_onoff(st['daily_report'])} · {st['report_hour']}:00")


def settings_markup(st: dict, advanced: bool = False) -> dict:
    if advanced:
        return {"inline_keyboard": [
            [_btn("−", "set:min:-5"), _btn(f"حد الإرسال {st['min_score']}", "noop"),
             _btn("＋", "set:min:5")],
            [_btn(f"♻️ منع التكرار: {st['dedup_hours']} ساعة", "set:dedup")],
            [_btn("↩ رجوع", "settings")]]}
    return {"inline_keyboard": [
        [_btn(f"🟡 الفرص المحتملة {_switch(st['probable_alerts'])}", "set:probable")],
        [_btn(f"📋 التقرير اليومي {_switch(st['daily_report'])}", "set:report")],
        [_btn("••• إعدادات متقدمة", "settings_adv")],
        [_btn("↩ رجوع", "admin")]]}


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
    title = "تقرير اليوم" if days == 1 else f"تقرير آخر {days} أيام"
    if not agg["processed"]:
        return f"{RLM}📋 <b>{title}</b>\n{RLM}{esc(_STATE['empty'][1])}"
    avg_score = round(agg["score_sum"] / agg["alerts"]) if agg["alerts"] else 0
    avg_ms = round(agg["ms_sum"] / agg["processed"], 2)
    top = "، ".join(f"{k} ({v})" for k, v in
                    sorted(services.items(), key=lambda x: -x[1])[:5]) or "لا تنبيهات بعد"
    period = keys[0] if len(keys) == 1 else f"{keys[0]} إلى {keys[-1]}"
    return clamp_message(
        f"{RLM}📋 <b>{title}</b>\n"
        f"{RLM}الفترة: {esc(period)} ({esc(timezone)})\n"
        f"{RLM}رسائل معالجة: {agg['processed']} · تنبيهات: {agg['alerts']}"
        f" (مؤكد {agg['confirmed']}، محتمل {agg['probable']})\n"
        f"{RLM}إعلانات مستبعدة: {agg['ad']} · مراجعة: {agg['review']} · مكررة: {agg['duplicate']}\n"
        f"{RLM}متوسط الدرجة: {avg_score}/100 · متوسط المعالجة: {avg_ms}ms\n"
        f"{RLM}أكثر التصنيفات: {esc(top)}")


def report_markup(days: int = 1) -> dict:
    rows = []
    if days == 1:
        rows.append([_btn("📋 آخر 7 أيام", "report7")])
    rows.append([_btn("↩ رجوع", "admin")])
    return {"inline_keyboard": rows}


def validate_markup(markup: dict) -> list:
    """أخطاء أزرار: callback طويل، زر بلا فعل/بأكثر من فعل، style غير معروف."""
    errors = []
    for row in (markup or {}).get("inline_keyboard", []):
        for btn in row:
            data = btn.get("callback_data")
            if data is not None and len(data.encode()) > MAX_CALLBACK_BYTES:
                errors.append(f"callback طويل: {data[:30]}")
            actions = [k for k in ("callback_data", "url", "copy_text", "web_app", "disabled")
                       if k in btn]
            if len(actions) != 1:
                errors.append(f"زر بفعل غير واحد: {btn.get('text')}")
            if btn.get("style") and btn["style"] not in BUTTON_STYLES:
                errors.append(f"style غير معروف: {btn['style']}")
            if btn.get("url") and not _valid_link(btn["url"]):
                errors.append(f"رابط غير موثوق: {btn['url'][:40]}")
            if btn.get("copy_text") and len(btn["copy_text"].get("text", "")) > 256:
                errors.append("copy_text أطول من 256")
    return errors


# --- نماذج أحدث (تجريبية، غير موصولة بمسار الإرسال) ---
def rich_opportunity_payload(result: dict, text: str, group: str = "", who: str = "",
                             link_url: str = "", feedback_hash: str = "") -> dict:
    """Rich Message (Bot API 10.1+): عنوان/جدول/اقتباس قابل للتوسع/أزرار داخل الرسالة.
    is_rtl صريح. لا زر نسخ بطلب المستخدم. غير مفعّل افتراضيًا."""
    label = result.get("label")
    score = int(result.get("score") or 0)
    urgent = label == "confirmed" and (str(result.get("priority")) == "عالية جدًا" or score >= 90)
    head = "🟡 فرصة محتملة" if label == "probable" else "🔴 فرصة عاجلة" if urgent else "🟢 فرصة جديدة"
    service = result.get("service") or "طلب جامعي"
    blocks = [
        {"type": "section_heading", "text": f"{head} · {service}", "size": 3},
        {"type": "paragraph", "text": f"الأولوية {bar(score)} {result.get('priority') or 'متوسطة'} · {score}/100"},
        {"type": "expandable_block_quotation",
         "blocks": [{"type": "paragraph", "text": clip(text, 3000)}]},
    ]
    rows = []
    if group:
        rows.append([{"text": "المصدر"}, {"text": clip(group, 80)}])
    if who:
        rows.append([{"text": "المرسل"}, {"text": clip(who, 60)}])
    if rows:
        blocks.append({"type": "table", "is_compact": True, "rows": rows})
    buttons = []
    if _valid_link(link_url):
        buttons.append({"text": "↗ فتح الرسالة", "url": link_url, "style": "primary"})
    if feedback_hash:
        buttons += [{"text": "✓ مناسبة", "callback_data": f"fb:ok:{feedback_hash}", "style": "success"},
                    {"text": "✕ ليست طلبًا", "callback_data": f"fb:no:{feedback_hash}", "style": "danger"}]
    if buttons:
        blocks.append({"type": "buttons", "buttons": buttons})
    return {"rich_message": {"blocks": blocks, "is_rtl": True,
                             "skip_entity_detection": True}}


def widget_dashboard_html(active: bool, days_left: int = 0, alerts_today: int = 0) -> str:
    """Widget HTML داخل الرسالة (Bot API 10.4+، خاص فقط، بلا شبكة/استضافة).
    نموذج تجريبي: الأزرار تطلب من البوت عبر TelegramWidget.request."""
    pct = max(0, min(100, round(days_left / 30 * 100))) if active else 0
    title = "🟢 خدمتك تعمل الآن" if active else "👋 أهلًا بك"
    sub = "نراقب الفرص المناسبة لك ونرسلها فور ظهورها." if active else "اشتراكك غير مفعّل بعد."
    return (
        '<div dir="rtl" style="font-family:system-ui">'
        f"<h3>{title}</h3><p>{sub}</p>"
        f'<div style="height:8px;border-radius:4px;background:var(--tg-theme-secondary-bg-color)">'
        f'<div style="height:8px;border-radius:4px;width:{pct}%;'
        'background:var(--tg-theme-button-color)"></div></div>'
        f"<p>الاشتراك: باقي {int(days_left)} يومًا · تنبيهات اليوم: {int(alerts_today)}</p>"
        '<button onclick="TelegramWidget.request(\'recent\')">🎯 آخر الفرص</button> '
        '<button onclick="TelegramWidget.request(\'account\')">👤 حسابي</button> '
        '<button onclick="TelegramWidget.request(\'settings\')">⚙️ الإعدادات</button>'
        "</div>")
