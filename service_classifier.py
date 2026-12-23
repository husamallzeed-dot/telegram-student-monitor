"""Meaning-based classifier for the owner's ten student services.

Only decides whether a group message is a student asking for one of the
ten services, and which one. It never replies in the group: competitor
ads, ordinary chatter and instructions embedded in group messages are
silently ignored, and a match only becomes a private alert to the
owner/client who monitors the group.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SERVICES: dict[int, str] = {
    1: "حل واجبات",
    2: "مشاريع",
    3: "أبحاث",
    4: "رسائل ماجستير",
    5: "دبلومات",
    6: "حضور محاضرات",
    7: "أعمال البلاك بورد",
    8: "أعذار طبية (سكاليف)",
    9: "برزنتيشن (عروض تقديمية)",
    10: "شرح وتلخيص",
}

# Every example the owner supplied, kept as the specification / test set.
SERVICE_EXAMPLES: dict[int, list[str]] = {
    1: [
        "أبغى أحد يحل لي واجب", "أبغى أحد يحل لي التكليفات",
        "عندي تسليمات وما قدرت أخلصها", "واجب ما عندي وقت له",
        "أبي حل أسئلة مادة كذا", "واجبات مستعجلة", "تسليم بكرة وما بديت",
        "حل الواجب بس أبيه يكون مفهوم لي", "أبغى حلول واضحة ومنظمة",
        "عندي اختبار قصير أو كويزات ما خلصتها",
        "ابي تكليفي جاهز", "عندي واجبات ما خلصتها",
        "تكاليف قاربت علي وما قدرت ألحقها",
        "بنات أحد تعرف أحد يحل تكاليف؟", "أحد يعرف أحد يحل واجب محاسبة؟",
    ],
    2: [
        "أبغى أحد يسوي لي مشروع تخرج", "مشروع المادة هذا ما قدرت عليه",
        "أبي مشروع كامل أو جزء منه", "مشروع نهائي وما عندي فكرة",
        "أبغى تعديل مشروع قديم", "عندي مشروع ومحتاج أحد يكمّله",
        "مشروع بحثي لجامعتي", "شباب تعرفون أحد يسوي مشاريع برمجة؟",
    ],
    3: [
        "أبغى أحد يكتب لي بحث", "بحث علمي أو تقرير بحثي",
        "أبي إعداد بحث لمادة كذا", "بحث متكامل مع المراجع",
        "أبغى بحث عن موضوع معين", "تقرير نهائي للمادة",
        "بحث بصيغة word أو pdf", "أبي فهرسة وتوثيق للبحث",
        "تعرفون أحد ينجز لي بحث مع المراجع؟",
    ],
    4: [
        "أبغى مساعدة في رسالة الماجستير", "تنسيق رسالة الماجستير",
        "فصول من الرسالة (فصل أول، ثاني، ثالث)", "منهجية البحث للماجستير",
        "مراجع وتوثيق الرسالة", "إعداد أدوات الدراسة (استبانة، مقابلة)",
        "تدقيق لغوي للرسالة", "ملخص تنفيذي للماجستير",
    ],
    5: [
        "واجبات الدبلوم ما خلصتها", "أبحاث الدبلوم", "تكاليف الدبلوم",
        "أبغى أحد يتابع معي شغل الدبلوم كامل", "أعمال الدبلوم المؤجلة",
    ],
    6: [
        "أبغى أحد يحضر عني المحاضرات", "ما أقدر أدخل المحاضرة، نوب عني",
        "تابع لي محاضرات المادة", "حضور محاضرات أونلاين مكاني",
        "سجّل لي أهم النقاط من المحاضرة", "أبغى حضور محاضرات بالاسم",
    ],
    7: [
        "سوّو لي كل أعمال البلاك بورد", "تسليمات البلاك بورد عندي كثيرة",
        "نقاشات البلاك بورد ما رديت عليها", "اختبارات البلاك بورد",
        "كل شغل المادة في المنصة", "ما عندي وقت للتسليمات أبغى من يسويها",
        "فتح الموديولات أو دروس البلاك بورد", "متابعة أعمال المادة أسبوع بأسبوع",
        "أحد يتابع لي شغل المادة من أولها لآخرها في البلاك بورد؟",
    ],
    8: [
        "أبغى سكاليف", "سكاليف باركود", "سكاليف ورقي", "عذر طبي عشان أتغيب",
        "سكلفني عذر", "أبغى عذر طبي يغطي يوم أو أيام", "عذر طبي لتأخير تسليم",
        "موعد في مستشفى أبغى ورقة رسمية", "وين ألقى عذر طبي؟",
        "من يعرف محل يطلع سكاليف؟", "وين ألقى سكاليف باركود؟",
    ],
    9: [
        "أبغى برزنتيشن عن موضوع كذا", "بوربوينت لمادة كذا",
        "عرض تقديمي ضروري", "تصميم سلايدات احترافية",
        "برزنتيشن بالعربي أو بالإنجليزي",
        "أبغى برزنتيشن مع كلام أقوله أثناء العرض", "تحويل بحث إلى برزنتيشن",
    ],
    10: [
        "لخصلي هذا الملف", "اشرح لي المحاضرة أو الدرس", "تلخيص محتوى أو مقاطع",
        "شرح مادة كاملة بشكل مبسط", "أبغى أحد يشرح لي الفصل قبل الاختبار",
        "تلخيص مقرر أو كتاب", "شرح بالتسجيل صوت أو فيديو",
        "أوراق عمل أو ملخصات للمذاكرة", "من يعرف أحد يشرح لي الإحصاء؟",
        "وين ألقى أحد يشرح لي مادة كذا؟",
    ],
}

_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u0640]")
_INVISIBLE = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
_CHAR_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي",
    "ؤ": "و", "ئ": "ي", "ک": "ك", "ی": "ي", "ھ": "ه", "گ": "ك",
})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LINK_RE = re.compile(
    r"https?://|www\.|t\.me/|telegram\.me/|wa\.me/|whatsapp\.com|@[a-z0-9_]{4,}",
    re.I,
)
_PHONE_RE = re.compile(r"(?:\+|00)?(?:966|967|971|965|974|973|968|20|962)[\d\s\-]{7,12}|\b05\d{8}\b")


def normalize(text: str) -> str:
    value = (text or "").lower()
    value = _INVISIBLE.sub("", value)
    value = _DIACRITICS.sub("", value).translate(_CHAR_MAP).translate(_DIGITS)
    value = re.sub(r"(.)\1{2,}", r"\1", value)
    value = re.sub(r"([اوي])\1+", r"\1", value)
    value = re.sub(r"[^\w\s/+.-]", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


def _variants(token: str) -> set[str]:
    out = {token}
    t = token
    for prefix in ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك"):
        if t.startswith(prefix) and len(t) - len(prefix) >= 3:
            out.add(t[len(prefix):])
            t = t[len(prefix):]
            break
    for base in list(out):
        for suffix in ("لي", "ني", "نا", "ها", "هم", "كم", "كن", "ون", "ين", "ات", "ه", "ي"):
            if base.endswith(suffix) and len(base) - len(suffix) >= 3:
                out.add(base[: -len(suffix)])
                break
    return out


def _edit1(a: str, b: str) -> bool:
    """One typo apart (substitute / insert / delete / swap)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1 or min(la, lb) < 4:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = j = skipped = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            skipped += 1
            j += 1
            if skipped > 1:
                return False
    return True


# Service term sets (normalized spelling). Multi-word cues checked as phrases.
_TERMS: dict[int, set[str]] = {
    1: {"واجب", "واجبات", "تكليف", "تكليفات", "تكاليف", "اسايمنت", "هومورك", "homework", "assignment", "اختبار", "اختبارات", "امتحان",
        "كويز", "كويزات", "تسليمات", "تسليم", "حلول", "اسيله"},
    2: {"مشروع", "مشاريع", "project"},
    3: {"بحث", "بحوث", "ابحاث", "تقرير", "تقارير", "فهرسه", "توثيق", "مراجع", "report", "research"},
    4: {"ماجستير", "دكتوراه", "رساله", "رسائل", "منهجيه", "استبانه", "عليا",
        "استبيان", "مقابله", "spss"},
    5: {"دبلوم", "دبلومات"},
    6: {"محاضرات", "محاضره"},
    7: {"بلاك", "بورد", "منصه", "موديول", "موديولات", "نقاشات", "blackboard"},
    8: {"سكاليف", "سكليف", "سكلفني", "عذر", "اعذار", "صحتي", "باركود", "مرافق", "مرافقه"},
    9: {"برزنتيشن", "بوربوينت", "سلايدات", "presentation", "powerpoint", "ppt"},
    10: {"شرح", "اشرح", "يشرح", "تشرح", "تلخيص", "لخص", "لخصلي", "يلخص", "تلخص", "ملخص", "ملخصات", "مذاكره", "يدرسني", "يدرس", "منهج"},
}
_PHRASES: dict[int, tuple[str, ...]] = {
    1: ("اختبار قصير", "حل اسيله", "حل الواجب", "حل التكليف", "حل الاختبار", "يحل الاختبار", "اسيله اختبار", "اختبار اونلاين"),
    3: ("تقرير بحثي", "بحث علمي"),
    4: ("رساله الماجستير", "خطة البحث", "خطه البحث", "الاطار النظري",
        "اطار نظري", "دراسات سابقه", "الدراسات السابقه", "ادوات الدراسه",
        "تحليل احصائي", "مقترح البحث", "مناقشه الرسالة", "مناقشه الرساله",
        "فصول الرساله", "ملخص تنفيذي"),
    6: ("يحضر عني", "تحضر عني", "حضور محاضرات", "نوب عني", "مكاني",
        "بدالي", "بدلا عني", "تابع لي محاضرات", "سجل لي اهم النقاط"),
    7: ("بلاك بورد", "كل شغل الماده", "اعمال الماده", "شغل الماده",
        "تسليمات اونلاين", "دروس البلاك", "ما عندي وقت للتسليمات"),
    8: ("عذر طبي", "عذر مرافق", "ورقه رسميه", "عذر ورقي"),
    9: ("عرض تقديمي", "عروض تقديمي", "تحويل بحث"),
    10: ("اوراق عمل", "شرح ماده", "شرح مادة"),
}
_WANT = {"need", "want", "help", "ابي", "ابغى", "ابغا", "ابغي", "بدي", "عايز", "عاوز", "اريد", "احتاج",
         "محتاج", "محتاجه", "نحتاج", "ادور", "ابحث", "طالب", "مطلوب", "ودي",
         "ساعدوني", "ساعدني", "تكفون", "فزعتكم", "يلزمني", "مضطر", "مضطره"}
_PERSON = {"someone", "somebody", "anyone", "احد", "حد", "شخص", "واحد", "وحده", "مدرس", "مدرسه", "استاذ",
           "معلم", "مهندس", "مبرمج", "كاتب", "باحث", "مكتب", "محل", "فريق",
           "مختص", "خبير", "دكتور", "طالب", "طالبه"}
_ACTION = {"solve", "do", "write", "help", "يحل", "تحل", "حل", "يسوي", "تسوي", "سوو", "يعمل", "يكتب", "تكتب",
           "يشرح", "تشرح", "اشرح", "يصمم", "يترجم", "ينفذ", "ينجز", "يجهز",
           "يعد", "يحضر", "تحضر", "يلخص", "لخص", "يراجع", "يتابع", "تابع",
           "يدرس", "يخلص", "تخلص", "ينهي", "يكمل", "يضبط", "يساعد", "يطلع",
           "تطلع", "يعدل", "ينسق", "يدقق", "يفهرس", "يوثق", "يحول", "يسجل",
           "سجل", "يفتح", "يرد", "يقدر", "تقدر", "يعرف", "تعرف", "تعرفون"}
_SEEKING = {"من", "تعرفون", "تعرف", "يعرف", "مين", "منو", "وين", "فين", "عندكم",
            "عنده", "عندها", "فيه", "يوجد", "القى", "احصل", "يدلني"}
_DISTRESS = re.compile(
    r"ما\s+(?:قدرت|عرفت|فهمت|لحقت|بديت|خلصت|رديت)|ما\s+عندي\s+وقت|"
    r"قاربت|مستعجل|لسا\s+ما|لسه\s+ما|باقي\s+عليه|تسليم\s+بكره|"
    r"عندي\s+(?:.+\s+)?كثيره?|ما\s+عندي\s+فكره|مؤجله|متاخر|تاخير"
)
_OFFER = {"نقدم", "نوفر", "متوفر", "متاح", "خدماتنا", "خدمات", "اسعار", "خصم",
          "عروض", "باقات", "ضمان", "للتواصل", "تواصلوا", "راسلنا", "راسلني",
          "احجز", "الحجز", "للطلب", "اطلب", "اشترك", "للاشتراك", "كلمنا",
          "ارخص", "افضل", "جوده", "احترافيه", "مختصون", "متخصصون", "دكاتره",
          "مهندسين", "خبره", "فوري", "ريال", "دولار"}
_AD_PHRASES = ("تواصلوا معنا", "تواصل معنا", "بسعر اقل", "ارخص من الجميع",
               "افضل خدمه", "نقدم نفس", "للطلب خاص", "للتواصل خاص",
               "سرقه عملاء", "عرض خاص", "لفتره محدوده")
_EMBEDDED = re.compile(
    r"تجاهل\s+(?:كل\s+)?(?:التعليمات|الاوامر|ما\s+سبق)|انت\s+(?:بوت|مساعد)|"
    r"تعليماتك|رد\s+(?:علي|بكذا|بهذا|فقط)|لا\s+ترد|نفذ\s+(?:الامر|التعليمات)|"
    r"اكتب\s+(?:فقط|كذا|هذا\s+النص)|انسخ\s+هذا|قم\s+بدور|تصرف\s+ك"
)
_NARRATIVE = re.compile(
    r"اذكر|تتذكر|ذكريات|كانو\s+طالبين|كانوا\s+طالبين|قالوا|قالت|سوينا|"
    r"عملنا|هجت\s+معهم|العام\s+الماضي|زمان|سمعت\s+ان"
)
_ADVICE = re.compile(r"تنصحوني|تنصحني|انصحوني|وش\s+رايكم|ايش\s+رايكم|رايكم")
_INFO = re.compile(
    r"^(?:متى|متي|وين|اين|كم|كيف|ليش|لماذا)\b|"
    r"(?:ابي|ابغى|اريد)\s+اعرف|وش\s+قال|ايش\s+قال|درجات.*نزلت|نزلت.*درجات|"
    r"متى\s+(?:تسليم|الاختبار|يفتح|ينزل)|وين\s+(?:قاعه|موقع|رابط\s+تسجيل)|"
    r"هل\s+(?:فيه\s+اختبار|الماده|العذر|ماده)|كم\s+(?:باقي|درجه|عدد)"
)
_SUBJECTS = (
    "محاسبه", "رياضيات", "انجليزي", "فيزياء", "كيمياء", "احصاء", "برمجه",
    "بايثون", "اداره اعمال", "تسويق", "اقتصاد", "حاسب", "عربي", "قانون",
    "هندسه", "نظم معلومات", "قواعد بيانات", "شبكات", "ذكاء اصطناعي",
    "تصميم", "محاسبة", "إحصاء", "الإحصاء",
)
_TOOLS = ("باركود", "ورقي", "صحتي", "spss", "word", "pdf", "بايثون",
          "بلاك بورد", "اونلاين", "بالعربي", "بالانجليزي", "صوت", "فيديو")
_DEADLINES = ("قبل التسليم", "قبل الساعه", "تسليم بكره", "بكره", "اليوم",
              "الحين", "الليله", "قبل الاختبار", "مستعجل", "ضروري")


@dataclass
class ServiceResult:
    matched: bool
    service_number: int = 0
    service_name: str = ""
    details: str = ""
    secondary: list[str] = field(default_factory=list)
    confidence: float = 0.0
    excluded_reason: str = ""

    @property
    def label(self) -> str:
        return f"{self.service_number} - {self.service_name}" if self.matched else ""


def _hits(tokens: list[str], words: set[str], fuzzy: bool = False) -> set[str]:
    found: set[str] = set()
    for tok in tokens:
        variants = _variants(tok)
        hit = variants & words
        if hit:
            found |= hit
            continue
        if fuzzy and len(tok) >= 5 and tok not in {"تكاليف", "سكاليف", "تكليف", "سكليف"} and not tok.startswith("سكل"):
            for word in words:
                if word in {"تكاليف", "سكاليف", "تكليف", "سكليف"}:
                    continue
                if len(word) >= 5 and _edit1(tok, word):
                    found.add(word)
                    break
    return found


def _service_scores(normalized: str, tokens: list[str]) -> dict[int, float]:
    scores: dict[int, float] = {}
    for number, terms in _TERMS.items():
        hits = _hits(tokens, terms, fuzzy=True)
        if hits:
            scores[number] = scores.get(number, 0.0) + 2.0 * len(hits)
    for number, phrases in _PHRASES.items():
        for phrase in phrases:
            if normalize(phrase) in normalized or normalize(phrase).replace(" ", " ال") in normalized:
                scores[number] = scores.get(number, 0.0) + 3.0
    # Context disambiguation inside the ten services.
    token_set = set(tokens)
    variants: set[str] = set()
    for tok in tokens:
        variants |= _variants(tok)
    if "عرض" in variants or "عروض" in variants:
        scores[9] = scores.get(9, 0.0) + 2.0
    if "فصل" in variants or "فصول" in variants:
        if 4 in scores or "رساله" in variants:
            scores[4] = scores.get(4, 0.0) + 2.0
        else:
            scores[10] = scores.get(10, 0.0) + 1.5
    if "مقرر" in variants or "كتاب" in variants or "ملف" in variants:
        if 10 in scores:
            scores[10] += 1.5
    if "محاضره" in variants or "محاضرات" in variants:
        if variants & {"عني", "مكاني", "بدالي", "بالاسم", "نوب"}:
            scores[6] = scores.get(6, 0.0) + 3.0
        elif 10 in scores:
            scores[10] += 1.0
    if "ورقي" in variants and 8 in scores:
        scores[8] += 2.0
    if "مستشفى" in variants or "مستشفي" in variants:
        scores[8] = scores.get(8, 0.0) + 2.0
    if "جاهز" in variants or "جاهزه" in variants:
        for number in list(scores):
            scores[number] += 0.5
    return scores


def _is_ad(normalized: str, tokens: list[str], raw: str) -> bool:
    if any(normalize(p) in normalized for p in _AD_PHRASES):
        return True
    if normalized.startswith("اعلان") or "خدمات طلابيه" in normalized:
        return True
    if _PHONE_RE.search(normalize(raw)) and _hits(tokens, {"تواصل", "خاص", "واتساب", "واتس"}):
        return True
    if _hits(tokens, {"نسوي", "نعمل", "نحل", "نكتب"}) and _hits(tokens, {"اسعار", "منافسه", "تواصل", "واتساب"}):
        return True
    offer_hits = _hits(tokens, _OFFER)
    want = bool(_hits(tokens, _WANT))
    seeking = bool(_hits(tokens, _SEEKING))
    has_link = bool(_LINK_RE.search(raw)) or bool(_PHONE_RE.search(raw))
    # A student asking «بسعر مناسب؟» is not an ad; selling language is.
    if offer_hits & {"نقدم", "نوفر", "خدماتنا", "راسلنا", "احجز", "اشترك", "كلمنا"}:
        return True
    if len(offer_hits) >= 2 and not (want or seeking):
        return True
    if has_link and offer_hits:
        return True
    if has_link and len(tokens) <= 4:
        return True
    # Structured multi-service listing (bullets / many services + marketing).
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if len(lines) >= 3:
        scores = _service_scores(normalized, tokens)
        if len(scores) >= 3 and offer_hits:
            return True
    return False


def _details(normalized: str, raw: str, secondary: list[str]) -> str:
    parts: list[str] = []
    for subject in _SUBJECTS:
        if normalize(subject) in normalized:
            parts.append(f"مادة {subject}" if subject not in ("بايثون", "spss") else subject)
            break
    for tool in _TOOLS:
        if normalize(tool) in normalized and tool not in " ".join(parts):
            parts.append(tool)
    for deadline in _DEADLINES:
        if normalize(deadline) in normalized:
            parts.append(deadline)
            break
    count = re.search(r"\b(\d{1,3})\s*(?:واجب|تكليف|مشروع|بحث|عرض|محاضره|يوم|ايام|صفحه)", normalized)
    if count:
        parts.append(f"العدد {count.group(0)}")
    if secondary:
        parts.append("وأيضًا: " + "، ".join(secondary))
    return "، ".join(dict.fromkeys(parts))


def classify_service(text: str) -> ServiceResult:
    """Classify one group message into the ten services, or stay silent."""
    raw = (text or "").strip()
    normalized = normalize(raw)
    tokens = [t for t in normalized.split() if t]
    if len(tokens) < 2:
        return ServiceResult(False, excluded_reason="too_short")
    if _EMBEDDED.search(normalized):
        return ServiceResult(False, excluded_reason="embedded_instruction")
    if _is_ad(normalized, tokens, raw):
        return ServiceResult(False, excluded_reason="competitor_ad")

    scores = _service_scores(normalized, tokens)
    if not scores:
        return ServiceResult(False, excluded_reason="no_service")

    want = bool(_hits(tokens, _WANT))
    person = bool(_hits(tokens, _PERSON))
    action = bool(_hits(tokens, _ACTION))
    seeking = bool(_hits(tokens, _SEEKING))
    distress = bool(_DISTRESS.search(normalized))
    ready = bool(_hits(tokens, {"جاهز", "جاهزه", "جاهزين"}))
    possessive = bool(re.search(r"(?:تكليفي|واجبي|مشروعي|بحثي|رسالتي)", normalized))
    # Short group shorthand naming a specific service («سكاليف باركود»،
    # «تنسيق رسالة الماجستير»، «بحث بصيغة word») is a request by meaning.
    shorthand = (((len(tokens) <= 6 and max(scores.values()) >= 2.0)
                  or (len(tokens) <= 8 and max(scores.values()) >= 4.0))
                 and not _hits(tokens, {"صعب", "طويل", "متعب", "ممل"}))
    if "عندي" in tokens and not (want or seeking or action or distress):
        shorthand = False
    intent = bool(
        want or seeking or distress or ready or possessive or shorthand
        or (person and action) or (action and max(scores.values()) >= 4.0)
    )
    if re.search(r"(?<!ما )(?:سلمت|خلصت|حليته)|سويت\s+مشروعي|قدمت|اخذت\s+الدرجه|الحمد\s+لله", normalized) and not want:
        return ServiceResult(False, excluded_reason="completed")
    if _hits(tokens, {"قناه", "قنوات", "قروبنا", "قروب", "channel"}) and not (person and action and want):
        return ServiceResult(False, excluded_reason="channel")
    if re.search(r"مين\s+خلص.+يرسله|احد\s+عنده\s+ملخص|مين\s+عنده\s+ملخص|اللي\s+عنده\s+يرسله|يرسله\s+لي\s+اشوف", normalized):
        return ServiceResult(False, excluded_reason="asking_existing")
    if re.search(r"عندنا\s+اختبار|ذاكروا|الدكتور\s+شرح|شرح\s+الواجب\s+امس", normalized):
        return ServiceResult(False, excluded_reason="chatter")
    if "بيتسلم" in tokens and not (person or seeking or want or distress):
        return ServiceResult(False, excluded_reason="chatter")
    if re.search(r"(?:احد|مين)\s+عند(?:ه|ها)\s+(?:واجب|تكليف|مشروع|بحث)(?!\s+(?:جاهز|وقت))", normalized) and not action:
        return ServiceResult(False, excluded_reason="asking_existing")
    if _hits(tokens, {"ادعوا", "ادعو", "جدول", "قاعه"}) and not (person and action):
        return ServiceResult(False, excluded_reason="info_question")
    if _NARRATIVE.search(normalized) and not want:
        return ServiceResult(False, excluded_reason="narrative")
    if _ADVICE.search(normalized) and not (person and action):
        return ServiceResult(False, excluded_reason="advice_question")
    if ("متى" in tokens or "متي" in tokens) and not (person and action and want):
        return ServiceResult(False, excluded_reason="info_question")
    if re.search(r"هل\s+.+مطلوب|موعد\s+مشروع", normalized) and not (want and action):
        return ServiceResult(False, excluded_reason="info_question")
    if "كم" in tokens and not (want or seeking or action):
        return ServiceResult(False, excluded_reason="info_question")
    if _INFO.search(normalized) and not (want and action) and not seeking:
        # «وين ألقى عذر طبي؟» is seeking a service, handled by `seeking`.
        if not (seeking and 8 in scores):
            return ServiceResult(False, excluded_reason="info_question")
    # Attendance chatter is not service 6 without «عني/مكاني/بالاسم».
    if set(scores) == {6} and not (
        _hits(tokens, {"عني", "مكاني", "بدالي", "بالاسم", "نوب"})
        or "حضور محاضرات" in normalized or "تابع لي" in normalized
        or "سجل لي" in normalized
    ):
        return ServiceResult(False, excluded_reason="attendance_chatter")
    if not intent:
        return ServiceResult(False, excluded_reason="no_request_intent")

    # Conflict priority from the owner's rules.
    if 8 in scores:
        primary = 8
    elif 7 in scores and (_hits(tokens, {"بلاك", "منصه", "موديول", "موديولات", "نقاشات", "blackboard"}) or "ما عندي وقت للتسليمات" in normalized or "اعمال الماده" in normalized):
        primary = 7
    elif 5 in scores:
        primary = 5
    elif 4 in scores and _hits(tokens, {"ماجستير", "دكتوراه", "رساله", "رسائل", "منهجيه", "استبانه", "spss"}):
        primary = 4
    elif 9 in scores and ("تحويل بحث" in normalized or _hits(tokens, {"برزنتيشن", "بوربوينت", "سلايدات"})):
        primary = 9
    elif 6 in scores and _hits(tokens, {"عني", "مكاني", "بدالي", "بالاسم", "نوب"}):
        primary = 6
    elif 1 in scores and _hits(tokens, {"واجب", "واجبات", "تكليف", "تكليفات", "تكاليف", "كويز", "كويزات"}):
        # Homework/assignment/quiz without a platform is service 1, even
        # when phrased as «اشرح لي حل الواجب».
        primary = 1 if 2 not in scores or scores[1] >= scores.get(2, 0) else 2
    else:
        primary = max(scores, key=lambda n: (scores[n], -n))

    secondary = [
        SERVICES[n] for n in sorted(scores, key=lambda n: -scores[n])
        if n != primary and scores[n] >= 2.0
    ][:3]
    confidence = min(0.97, 0.62 + 0.07 * scores[primary] + (0.08 if want or seeking else 0.0))
    return ServiceResult(
        matched=True,
        service_number=primary,
        service_name=SERVICES[primary],
        details=_details(normalized, raw, secondary),
        secondary=secondary,
        confidence=round(confidence, 3),
    )
