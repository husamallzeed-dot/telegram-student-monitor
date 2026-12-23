from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ai_classifier import get_local_classifier
from service_classifier import classify_service

# Unicode ranges for Arabic diacritics (tashkeel), tatweel, and invisible formatting chars
_ARABIC_DIACRITICS_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670]")
_TATWEEL_RE = re.compile(r"\u0640+")
_INVISIBLE_CHARS_RE = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
_MULTISPACE_RE = re.compile(r"\s+")
# Collapse 3+ repeated characters (e.g., "مشرووووع" -> "مشروع", "احتاااااج" -> "احتاج")
_ELONGATED_CHAR_RE = re.compile(r"(.)\1{2,}")

# Competitor ad indicators (WhatsApp links / marketing phone numbers / promo handles)
_WHATSAPP_RE = re.compile(
    r"(?:wa\.me/|api\.whatsapp\.com|whatsapp\.com/send|واتس(?:اب)?\s*[:：\-]?\s*\+?\d{7,})",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?:\+|00)?(?:966|967|971|965|974|973|968|20|962)\s*[\d\s\-]{7,12}|\b05\d{8}\b|\b7[01378]\d{7}\b"
)
_PROMO_HANDLE_RE = re.compile(
    r"(?:للتواصل|تواصل(?:وا)?|راسلنا|راسلني|للطلب|للحجز|كلمنا|استفسار)\s*(?:عبر|على|مع)?\s*@[a-z0-9_]{4,}",
    re.IGNORECASE,
)
_AD_EMOJI_RE = re.compile(r"[✅✔☑📌🔹🔸💠💯⭐🌟🔥⚡🎯📢📣🚀]")
_AD_MARKETING_HINT_RE = re.compile(
    r"(?:للطلب|للتواصل|للحجز|متوفر|متاح|اسعار|خصم|ضمان|فوري|جاهز|خدمات|عروض|باقات|مختص|دكاتره|مهندسين|خاص)"
)
_SERVICE_BULLET_TERMS_RE = re.compile(
    r"(?:واجب|واجبات|مشروع|مشاريع|بحث|بحوث|تقرير|تقارير|عرض|عروض|بوربوينت|برزنتيشن|ترجمه|اختبار|اختبارات|تكليف|اسايمنت|سيره\s+ذاتيه|برمجه|تلخيص)"
)
_PAID_CUE_RE = re.compile(
    r"(?:بمقابل|مقابل\s+مادي|بفلوس|مدفوع|بدفع|ادفع|بسعر|paid|willing\s+to\s+pay|hire\s+someone)"
)

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_ARABIC_CHAR_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ؤ": "و",
        "ئ": "ي",
        "ک": "ك",
        "ی": "ي",
        "ھ": "ه",
        "گ": "ك",
    }
)

_IS_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")

STRICTNESS_LABELS = {
    "strict": "صارم (أقل إزعاج)",
    "balanced": "متوازن (موصى به)",
    "broad": "شامل (أكثر التقاط)",
}
VALID_STRICTNESS = ("strict", "balanced", "broad")
SENSITIVITY_LABELS = {
    "conservative": "محافظة (أقل إزعاج)",
    "balanced": "متوازنة (موصى بها)",
    "broad": "واسعة (أكثر التقاط)",
}
VALID_SENSITIVITY = tuple(SENSITIVITY_LABELS)
LINK_LABELS = {
    "whatsapp": "رابط واتساب",
    "telegram_invite": "رابط دعوة تليجرام",
    "telegram": "رابط تليجرام",
}
# Keyword/rule aliases: adding one of these as a keyword matches every link
# of that type, not only the literal phrase.
LINK_RULE_ALIASES = {
    "whatsapp": {
        "روابط واتساب", "رابط واتساب", "روابط الواتساب", "واتساب",
        "whatsapp links", "whatsapp link", "chat.whatsapp.com", "wa.me",
    },
    "telegram_invite": {
        "روابط دعوه تليجرام", "رابط دعوه تليجرام", "دعوه تليجرام",
        "روابط دعوه", "telegram invite", "telegram invite links", "t.me/+",
    },
    "telegram": {
        "روابط تليجرام", "رابط تليجرام", "روابط التليجرام",
        "telegram links", "telegram link", "t.me",
    },
}


def normalize_digits(text: str) -> str:
    """Convert Arabic-Indic and Persian digits to ASCII digits."""
    return text.translate(_DIGIT_MAP) if text else ""


def normalize_text(text: str) -> str:
    """Normalize Arabic, Persian, digit, and Latin text for resilient keyword matching."""
    if not text:
        return ""
    value = text.lower()
    value = _INVISIBLE_CHARS_RE.sub("", value)
    value = _ARABIC_DIACRITICS_RE.sub("", value)
    value = _TATWEEL_RE.sub("", value)
    value = value.translate(_ARABIC_CHAR_MAP)
    value = value.translate(_DIGIT_MAP)
    value = _ELONGATED_CHAR_RE.sub(r"\1", value)
    # Doubled long vowels are almost always emphasis: واجباات/ابيي -> واجبات/ابي
    value = re.sub(r"([اوي])\1+", r"\1", value)
    value = re.sub(r"[،؛؟!؛:«»\"'()\[\]{}<>|\\_~^=*.,…·\-]+", " ", value)
    value = _MULTISPACE_RE.sub(" ", value).strip()
    return value


def _contains_term(normalized_text: str, raw_term: str) -> bool:
    """Check if term exists with sensible Arabic prefix handling and Latin word boundaries."""
    ct = _compile_term(raw_term)
    return ct.matches(normalized_text) if ct is not None else False


@dataclass(frozen=True)
class MatchOptions:
    """Per-owner/client feature switches, edited from the bot."""

    smart_enabled: bool = True
    ai_enabled: bool = True
    external_ai_enabled: bool = False
    whatsapp_links: bool = False
    telegram_invite_links: bool = False
    sensitivity: str = "conservative"  # conservative | balanced | broad
    show_reason: bool = True
    positive_feedback: tuple[str, ...] = ()
    negative_feedback: tuple[str, ...] = ()

    def normalized(self) -> "MatchOptions":
        return MatchOptions(
            smart_enabled=bool(self.smart_enabled),
            ai_enabled=bool(self.ai_enabled),
            external_ai_enabled=bool(self.external_ai_enabled),
            whatsapp_links=bool(self.whatsapp_links),
            telegram_invite_links=bool(self.telegram_invite_links),
            sensitivity=self.sensitivity if self.sensitivity in VALID_SENSITIVITY else "conservative",
            show_reason=bool(self.show_reason),
            positive_feedback=tuple(self.positive_feedback or ()),
            negative_feedback=tuple(self.negative_feedback or ()),
        )


@dataclass(frozen=True)
class LinkHit:
    kind: str  # whatsapp | telegram_invite | telegram
    url: str

    @property
    def label(self) -> str:
        return LINK_LABELS.get(self.kind, self.kind)


@dataclass
class MatchResult:
    matched: bool
    score: int = 0
    confidence: str = ""
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    intent_words: list[str] = field(default_factory=list)
    strong_phrases: list[str] = field(default_factory=list)
    strong_intent_words: list[str] = field(default_factory=list)
    excluded_reason: str = ""
    score_breakdown: str = ""
    strictness: str = "balanced"
    ai_category: str = ""
    ai_confidence: float = 0.0
    ai_reason: str = ""
    link_types: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    reason: str = ""
    service_number: int = 0
    service_name: str = ""
    service_details: str = ""


class _CompiledTerm:
    __slots__ = ("raw", "norm", "pattern")

    def __init__(self, raw: str, norm: str, pattern: re.Pattern[str] | None) -> None:
        self.raw = raw
        self.norm = norm
        self.pattern = pattern

    def matches(self, normalized_text: str) -> bool:
        if self.pattern is not None:
            return self.pattern.search(normalized_text) is not None
        return self.norm in normalized_text


def _compile_term(raw_term: str) -> _CompiledTerm | None:
    term = normalize_text(raw_term)
    if not term:
        return None
    if " " in term or "/" in term or "+" in term or "#" in term or "@" in term:
        return _CompiledTerm(raw_term, term, None)
    if not _IS_ARABIC_RE.search(term):
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])")
        return _CompiledTerm(raw_term, term, pat)
    prefix = r"(?:وال|بال|فال|كال|لل|ال|و|ف|ب|ل|ك)?"
    pat = re.compile(rf"(?<![\u0600-\u06FF0-9]){prefix}{re.escape(term)}(?![\u0600-\u06FF0-9])")
    return _CompiledTerm(raw_term, term, pat)


def _compile_list(terms: list[str]) -> list[_CompiledTerm]:
    compiled: list[_CompiledTerm] = []
    seen_norm: set[str] = set()
    for raw in terms:
        ct = _compile_term(raw)
        if ct is None or ct.norm in seen_norm:
            continue
        seen_norm.add(ct.norm)
        compiled.append(ct)
    return compiled


# --- Link understanding -------------------------------------------------
# People paste links broken up to dodge filters: "chat. WhatsApp. com/AbC",
# "t . me / +AbC", "chat[dot]whatsapp[dot]com", "hxxps://wa . me/967...".
def _squash_link_text(text: str) -> str:
    value = normalize_digits(text or "").lower()
    value = _INVISIBLE_CHARS_RE.sub("", value)
    value = value.replace("hxxps", "https").replace("hxxp", "http")
    value = re.sub(r"[\[\(\{]\s*(?:dot|نقطه|نقطة)\s*[\]\)\}]", ".", value)
    value = re.sub(r"\s+(?:dot|نقطه|نقطة)\s+", ".", value)
    # Remove spaces around URL punctuation so broken links rejoin.
    value = re.sub(r"\s*([./?=&+#])\s*", r"\1", value)
    value = re.sub(r"(https?):/+", r"\1://", value)
    return value


_LINK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("whatsapp", re.compile(r"(?:https?://)?chat\.whatsapp\.com/[a-z0-9_-]{6,}", re.I)),
    ("whatsapp", re.compile(r"(?:https?://)?wa\.me/(?:\+?\d{7,15}|qr/[a-z0-9_-]+|message/[a-z0-9_-]+)", re.I)),
    ("whatsapp", re.compile(r"(?:https?://)?api\.whatsapp\.com/send(?:\?[^\s]*)?", re.I)),
    ("whatsapp", re.compile(r"(?:https?://)?(?:www\.)?whatsapp\.com/send(?:\?[^\s]*)?", re.I)),
    ("whatsapp", re.compile(r"whatsapp://(?:send|chat)(?:\?[^\s]*)?", re.I)),
    ("telegram_invite", re.compile(r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/\+[a-z0-9_-]{5,}", re.I)),
    ("telegram_invite", re.compile(r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/joinchat/[a-z0-9_-]{5,}", re.I)),
    ("telegram_invite", re.compile(r"tg://join\?invite=[a-z0-9_-]{5,}", re.I)),
    ("telegram", re.compile(r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/(?!\+|joinchat/)[a-z][a-z0-9_]{3,31}(?:/\d+)?", re.I)),
    ("telegram", re.compile(r"tg://resolve\?domain=[a-z][a-z0-9_]{3,31}", re.I)),
]


def detect_links(text: str) -> list[LinkHit]:
    """Classify WhatsApp / Telegram-invite / Telegram links, even broken up."""
    if not text:
        return []
    squashed = _squash_link_text(text)
    hits: list[LinkHit] = []
    seen: set[tuple[str, str]] = set()
    for kind, pattern in _LINK_PATTERNS:
        for m in pattern.finditer(squashed):
            url = m.group(0).rstrip(".,،؛)")
            key = (kind, url.lower())
            if key in seen:
                continue
            # A public t.me/<name> inside an invite URL is the same link.
            if kind == "telegram" and any(url.lower() in h.url.lower() for h in hits):
                continue
            seen.add(key)
            hits.append(LinkHit(kind=kind, url=url))
    return hits


# --- Semantic (meaning-based) student-request understanding --------------
# Local, free, no external API: concept groups + Arabic morphology-lite.
# A request is understood from its parts (want / person / action / task),
# so «ابي احد يحل واجبات» and its many paraphrases all match.
_CONCEPTS: dict[str, set[str]] = {
    "want": {
        "ابي", "ابغى", "ابغا", "ابغي", "بدي", "اريد", "عايز", "عاوز", "احتاج",
        "محتاج", "محتاجه", "نحتاج", "يبغى", "يبغي", "يبي", "طالب", "مطلوب",
        "ابحث", "ادور", "دوروا", "ساعدوني", "ساعدني", "مساعده", "help",
        "need", "want", "looking", "abi", "abgha", "ahtaj", "mhtaj", "ودي", "نفسي", "ياليت",
    },
    "person": {
        "احد", "حد", "شخص", "واحد", "وحده", "مدرس", "مدرسه", "استاذ", "استاذه",
        "معلم", "معلمه", "مهندس", "مهندسه", "مبرمج", "مصمم", "مصممه", "كاتب",
        "باحث", "مترجم", "دكتور", "خبير", "مختص", "طالب", "طالبه", "شاب",
        "بنت", "ولد", "فريق", "مكتب", "someone", "somebody", "tutor",
        "teacher", "a7d", "wa7d",
    },
    "action": {
        "يحل", "تحل", "حل", "يحللي", "يسوي", "تسوي", "يسويلي", "يعمل", "تعمل",
        "يكتب", "تكتب", "يشرح", "تشرح", "يصمم", "تصمم", "يترجم", "تترجم",
        "يبرمج", "ينفذ", "ينجز", "يجهز", "يعد", "يحضر", "يلخص", "يراجع",
        "يدرس", "يذاكر", "يخلص", "تخلص", "ينهي", "يكمل", "يضبط", "يساعد", "يساعدني", "يشتغل", "يقدر", "تقدر",
        "يعرف", "تعرف", "يطلع", "تطلع", "يجهز", "تجهز", "يعدل", "تعدل", "ينسق", "تنسق", "solve", "do", "write", "explain", "make", "finish",
        "y7l", "yswi",
    },
    "task": {
        "واجب", "واجبات", "تكليف", "تكاليف", "اسايمنت", "هومورك", "بحث",
        "بحوث", "مشروع", "مشاريع", "تقرير", "تقارير", "عرض", "بوربوينت",
        "برزنتيشن", "اختبار", "اختبارات", "امتحان", "كويز", "شيت", "لاب",
        "برمجه", "كود", "موقع", "تطبيق", "تصميم", "بوستر", "ترجمه", "تلخيص",
        "ملخص", "مقال", "ماده", "مواد", "سيره", "ذاتيه", "تحليل", "احصائي", "spss",
        "عذر", "اعذار", "صحتي", "باركود", "ورقي", "مرافق", "مرافقه", "مريض",
        "ماجستير", "دكتوراه", "رساله", "خطه", "دراسات", "عليا", "تدقيق", "تنسيق", "بوستر", "شعار", "محاضره", "منهج", "لغوي", "استبيان", "اطار", "نظري", "مناقشه", "cv", "ماد", "محاضر", "انجليزي", "رياضي", "رياضيات", "تعديل", "سير", "ذاتي", "دراس", "علي", "سابقه", "سابق", "homework",
        "assignment", "project", "report", "essay", "exam", "quiz", "task",
        "wajb", "wajbat",
    },
    "question": {"مين", "منو", "من", "هل", "فيه", "في", "يوجد", "عندكم", "عنده", "عندها", "تعرفون", "يقدر"},
}
# Words that turn a message into a competitor *offer* rather than a request.
_OFFER_WORDS = {
    "نقدم", "نعمل", "نوفر", "متوفر", "متاح", "خدمات", "خدماتنا", "اسعار",
    "سعر", "خصم", "عروض", "باقات", "ضمان", "للتواصل", "تواصلوا", "راسلنا",
    "احجز", "الحجز", "للطلب", "اطلب", "فوري", "جاهز", "جاهزه", "مختصون",
    "متخصصون", "دكاتره", "مهندسين", "خبره", "جوده", "دقه", "فل", "مارك",
}
_INFO_QUESTION_WORDS = {"متى", "متي", "وين", "اين", "كم", "كيف", "ليش", "لماذا"}


def _stem_token(token: str) -> str:
    t = token.strip(".,،؛:!?؟()[]{}\"'«»")
    # Attached conjunction/preposition/definite article.
    for prefix in ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك"):
        if t.startswith(prefix) and len(t) - len(prefix) >= 3:
            t = t[len(prefix):]
            break
    # Attached pronouns / plural endings (يحللي، واجباتي، يسوون).
    for suffix in ("لي", "ني", "نا", "ها", "هم", "كم", "كن", "ون", "ين", "ات", "ه", "ي"):
        if t.endswith(suffix) and len(t) - len(suffix) >= 3:
            t = t[: -len(suffix)]
            break
    return t


def _token_variants(token: str) -> set[str]:
    """Stem variants; «واجباتي» must not lose its first و as a conjunction."""
    variants = {token, _stem_token(token)}
    t = token
    for suffix in ("لي", "ني", "نا", "ها", "هم", "كم", "كن", "ون", "ين", "ات", "ه", "ي"):
        if t.endswith(suffix) and len(t) - len(suffix) >= 3:
            variants.add(t[: -len(suffix)])
            break
    return variants


def _concept_hits(normalized: str) -> dict[str, list[str]]:
    tokens = [t for t in re.split(r"\s+", normalized) if t]
    hits: dict[str, list[str]] = {}
    for concept, words in _CONCEPTS.items():
        found = [t for t in tokens if _token_variants(t) & words]
        if found:
            hits[concept] = found
    return hits


def _is_offer(normalized: str) -> bool:
    tokens = {_stem_token(t) for t in normalized.split()}
    offer_hits = tokens & _OFFER_WORDS
    # «متوفر/نقدم + للتواصل/أسعار» style ads; a lone word is not enough.
    return len(offer_hits) >= 2 or bool(
        offer_hits & {"نقدم", "نوفر", "خدماتنا", "للتواصل", "احجز"}
    )


# Greetings/filler carry no request meaning: «السلام عليكم يا شباب، ابي احد
# يحل واجبات، الله يعطيكم العافية» is the same request as its core phrase.
_FILLER_PHRASES = (
    "السلام عليكم ورحمه الله وبركاته", "السلام عليكم", "وعليكم السلام",
    "صباح الخير", "مساء الخير", "الله يعطيكم العافيه", "الله يعطيك العافيه",
    "يعطيكم العافيه", "يعطيك العافيه", "جزاكم الله خير", "جزاك الله خير",
    "لو سمحت", "لو سمحتم", "من فضلك", "من فضلكم", "يا شباب", "يا جماعه",
    "يا اخوان", "يا بنات", "يا طلاب", "تكفون", "الله يخليكم",
)
_FILLER_WORDS = {
    "مرحبا", "هلا", "اهلا", "اهلين", "السلام", "عليكم", "رجاء", "بليز",
    "please", "شكرا", "مشكور", "مشكورين", "يعني", "بس", "طيب", "اوكي",
    "تمام", "ضروري", "بسرعه", "اليوم", "بكره", "الحين", "الان", "مره",
    "جدا", "كثير", "شوي", "شويه", "الله", "يوفقكم", "يوفقك",
}
_STOP_WORDS = _FILLER_WORDS | {
    "في", "من", "على", "الى", "عن", "ان", "ما", "لا", "لو", "هذا", "هذه",
    "هو", "هي", "عندي", "عندك", "عنده", "لي", "لك", "له", "لها", "مع",
    "بدون", "بعد", "قبل", "يا", "اي", "كل", "ايضا", "كمان", "او", "و",
    "the", "a", "an", "to", "for", "me", "my", "i",
}


def core_tokens(text: str) -> list[str]:
    """Meaning-bearing tokens: greetings, filler and punctuation removed."""
    normalized = normalize_text(text)
    for phrase in _FILLER_PHRASES:
        normalized = normalized.replace(phrase, " ")
    return [t for t in normalized.split() if t and t not in _STOP_WORDS]


def _token_signature(token: str) -> str:
    stem = _stem_token(token)
    for concept in ("want", "person", "action", "task", "question"):
        if _token_variants(token) & _CONCEPTS[concept]:
            return f"concept:{concept}"
    return f"word:{stem}"


def example_match(text: str, examples: list[str]) -> tuple[bool, str, int]:
    """Generalise a user-taught example sentence to similar phrasings."""
    msg_sig = {_token_signature(t) for t in core_tokens(text)}
    if len(msg_sig) < 2:
        return False, "", 0
    best: tuple[float, str] | None = None
    for example in examples:
        ex_sig = {_token_signature(t) for t in core_tokens(example)}
        if len(ex_sig) < 2:
            continue
        overlap = len(msg_sig & ex_sig)
        containment = overlap / len(ex_sig)
        if overlap >= 3 and containment >= 0.8:
            if best is None or containment > best[0]:
                best = (containment, example)
    if best is None:
        return False, "", 0
    return True, f"مثال مدرّب: «{best[1]}»", 8


# Precise service gate: an alert needs a clear request for a wanted service.
# «ابي» alone, university/admin questions, and bare links are not leads.
_SERVICE_CATEGORIES: dict[str, set[str]] = {
    "واجبات": {"واجب", "واجبات", "هومورك", "homework"},
    "مشاريع": {"مشروع", "مشاريع", "project"},
    "تكاليف": {"تكليف", "تكاليف", "اسايمنت", "assignment"},
    "عذر طبي": {"صحتي", "باركود", "اعذار"},
    "عذر مرافق مريض": {"مرافق", "مرافقه"},
    "دراسات عليا": {"ماجستير", "دكتوراه", "رساله", "رسائل", "spss", "اطار", "نظري", "مناقشه", "سابقه", "سابق", "سابق"},
    "بحوث": {"بحث", "بحوث", "research"},
    "تقارير": {"تقرير", "تقارير", "report"},
    "عروض تقديمية": {"عرض", "عروض", "بوربوينت", "برزنتيشن", "presentation"},
    "اختبارات وكويزات": {"اختبار", "اختبارات", "امتحان", "كويز", "quiz", "exam"},
    "شرح مواد": {"شرح", "ماده", "ماد", "مواد", "درس", "دروس", "محاضره", "محاضر", "محاضرات", "رياضيات", "رياضي", "منهج"},
    "ملخصات": {"ملخص", "ملخصات", "تلخيص", "منهج"},
    "ترجمة": {"ترجمه", "ترجمات", "مترجم", "انجليزي"},
    "تنسيق وتدقيق": {"تنسيق", "تدقيق", "مراجعه", "تصحيح", "لغوي", "تعديل"},
    "تحليل إحصائي": {"تحليل", "احصائي", "احصائيه", "spss", "استبيان", "نتائج"},
    "برمجة": {"برمجه", "كود", "موقع", "تطبيق", "قواعد", "بيانات", "شبكات"},
    "تصميم": {"تصميم", "بوستر", "شعار", "انفوجرافيك"},
    "سيرة ذاتية": {"cv"},
}
_SERVICE_ACTIONS = {
    "يحل", "تحل", "حل", "يسوي", "تسوي", "يكتب", "تكتب", "يخلص", "تخلص",
    "ينقذ", "تنقذ", "ينقذني", "تنقذني", "يفزع", "تفزع",
    "يجهز", "تجهز", "يطلع", "تطلع", "يراجع", "ينسق", "يعدل", "يترجم",
    "ينفذ", "ينجز", "يكمل", "ينهي", "يضبط", "يساعد", "تساعد", "يشرح", "تشرح",
    "يلخص", "تلخص", "يدقق", "تدقق", "يصمم", "تصمم", "يبرمج", "تبرمج",
    "يحضر", "تحضر", "يعد", "تعد", "يحلل", "تحلل", "يدرس", "تدرس", "يصلح", "تصلح", "يساعدني",
}
_ADMIN_INFO = {
    "انزل", "تنزيل", "قيد", "مجال", "نقل", "قبول", "جدول", "تسجيل",
    "شعبه", "حذف", "اضافه", "انسحاب", "معدل", "مكافاه", "سكن", "مواصلات",
}

_NARRATIVE_RE = re.compile(
    r"(?:اذكر|تتذكر|تتذكرون|ذكريات|كانو\s+طالبين|كانوا\s+طالبين|كان\s+طالب|"
    r"قالو|قالوا|قالت|سوينا|عملنا|هجت\s+معهم|الشباب\s+هجت|اول\s+موضوع)"
)
_AD_RE = re.compile(
    r"(?:iptv|اشتراك\s+قنوات|قنوات\s+رياضيه|بث\s+مباشر|مباريات|افلام|مسلسلات|"
    r"(?<![a-z])bein(?![a-z])|(?<![\u0600-\u06FF])بي\s+ان(?![\u0600-\u06FF])|"
    r"(?<![a-z])ssc(?![a-z])|اشترك\s+الان|للاشتراك|شاهد\s+الان)"
)
_ADVICE_RE = re.compile(
    r"(?:تنصحوني|تنصحني|انصحوني|وش\s+رايكم|ايش\s+رايكم|رايكم|"
    r"انزل\s+المواد|انزل\s+ماده|مواد\s+ذاتيه|المعدل\s+مهم|اسئله\s+الفاينل)"
)
_FIRST_PERSON_WANT = {"ابي", "ابغى", "ابغا", "ابغي", "احتاج", "محتاج", "محتاجه", "اريد", "ادور", "ابحث"}


def irrelevant_reason(text: str) -> str:
    """Hard-reject stories, ads, advice questions and bare links.

    Only the sender asking *now* for a clear student service may alert.
    """
    normalized = normalize_text(text)
    if not normalized:
        return "empty"
    tokens = set(normalized.split())
    # Bare link / link with no request sentence.
    links = detect_links(text)
    if links:
        rest = normalized
        for hit in links:
            rest = rest.replace(normalize_text(hit.url), " ")
        rest_tokens = [t for t in core_tokens(rest) if "://" not in t and "." not in t]
        if len(rest_tokens) < 3:
            return "link_only"
    if _AD_RE.search(normalized):
        return "advertisement"
    # Asking for / describing a channel is not asking a person for a service,
    # even when the channel contains summaries or exams. Keep a genuine
    # person-service request that merely mentions where to send the result.
    if tokens & {"قناه", "قناة", "قنوات", "channel"}:
        explicit_person_service = bool(
            tokens & {"احد", "شخص", "مين", "من"}
            and tokens & _SERVICE_ACTIONS
            and tokens & _FIRST_PERSON_WANT
        )
        if not explicit_person_service:
            return "channel_request_or_description"
    # Descriptive chatter about existing summaries/exams («فيها بعض
    # الملخصات والاختبارات») is not a request unless the sender explicitly
    # asks a person to make/provide the service now.
    if (
        tokens & {"فيه", "فيها", "وفيها", "وفيه", "تحتوي", "تشمل"}
        and tokens & {"ملخصات", "الملخصات", "اختبارات", "الاختبارات", "دروس", "الدروس"}
        and not (tokens & _FIRST_PERSON_WANT and tokens & {"احد", "شخص", "مين", "من"})
    ):
        return "descriptive_content"
    if _NARRATIVE_RE.search(normalized):
        # A present first-person request in the same message still counts,
        # unless it is explicitly about what others asked for in the past.
        if re.search(r"كانو\s+طالبين|كانوا\s+طالبين", normalized):
            return "narrative_past"
        if not (tokens & _FIRST_PERSON_WANT):
            return "narrative_past"
    # Info-seeking («ابي اعرف درجات الواجب نزلت ولا لا», «وش قال الدكتور
    # عن المشروع») is not a service request, even with «ابي» + task word.
    if re.search(r"(?:ابي|ابغى|ابغي|اريد)\s+اعرف|وش\s+قال|ايش\s+قال|درجات.*نزلت|نزلت.*درجات", normalized):
        explicit = bool(tokens & {"احد", "شخص", "مين", "من"}) and bool(tokens & _SERVICE_ACTIONS)
        if not explicit:
            return "info_question"
    # Attendance chatter («مين راح يحضر محاضرة المشاريع») is not a request
    # to prepare anything.
    if tokens & {"محاضره", "المحاضره", "محاضرات"} and tokens & {"يحضر", "تحضر", "حاضر", "راح", "بيحضر", "بحضر"}:
        if not (tokens & _FIRST_PERSON_WANT and tokens & {"احد", "شخص"}):
            return "attendance_chatter"
    if _ADVICE_RE.search(normalized):
        core = {"واجب", "واجبات", "مشروع", "مشاريع", "تكليف", "تكاليف", "عذر", "ماجستير", "دكتوراه"}
        explicit = bool(tokens & {"احد", "شخص"}) and bool(tokens & _SERVICE_ACTIONS) and bool(tokens & core)
        if not explicit:
            return "advice_question"
    return ""


def clear_service_request(text: str) -> tuple[bool, str]:
    if irrelevant_reason(text):
        return False, ""
    normalized = " ".join(core_tokens(text))
    tokens = normalized.split()
    variants = set()
    for t in tokens:
        variants |= _token_variants(t)
    hits = _concept_hits(normalized)
    want = bool(hits.get("want"))
    person = bool(hits.get("person"))
    # core_tokens drops «من» as a stop word, but «من تحل لي واجب؟» is a
    # clear seeking-person question — read it from the raw text.
    raw_tokens = set(normalize_text(text).split())
    question = bool(hits.get("question")) or bool(raw_tokens & {"من", "مين", "منو"})
    action = bool(variants & _SERVICE_ACTIONS)
    category = ""
    if "مرافق" in variants or "مرافقه" in variants:
        category = "عذر مرافق مريض"
    elif "عذر" in variants:
        category = "عذر طبي"
    elif variants & {"دراسات", "دراس"} and variants & {"عليا", "علي"}:
        category = "دراسات عليا"
    elif variants & {"سيره", "سير"} and variants & {"ذاتيه", "ذاتي"}:
        category = "سيرة ذاتية"
    for label, words in _SERVICE_CATEGORIES.items():
        if category:
            break
        if variants & words:
            category = label
            break
    if not category:
        # Phrases whose parts are meaningful only together.
        if "عذر" in variants:
            category = "عذر طبي"
        elif variants & {"دراسات", "دراس"} and variants & {"عليا", "علي"}:
            category = "دراسات عليا"
        elif "خطه" in variants and "بحث" in variants:
            category = "دراسات عليا"
        elif "تحليل" in variants and variants & {"احصائي", "احصائيه"}:
            category = "دراسات عليا"
    if not category:
        return False, ""
    if variants & _ADMIN_INFO and not action:
        return False, ""
    ready = bool(variants & {"جاهز", "جاهزه"})
    # Want + wanted category is clear («ابي عذر طبي», «ابغى مشروع محاسبة»);
    # otherwise require a service action with a person/question/want.
    core = category in {"واجبات", "مشاريع", "تكاليف", "عذر طبي", "عذر مرافق مريض", "دراسات عليا"}
    # Distress-implicit: «عندي واجب بيتسلم بعد ساعة وما عرفت احله» /
    # «مشروعي باقي عليه يوم ولسا ما بديت فيه احد ينقذني» — no «ابي»,
    # but the sender clearly needs someone to do it now.
    distress = bool(
        re.search(r"ما\s+(?:عرفت|فهمت|لحقت|قدرت)|لسا\s+ما\s+بديت|لسه\s+ما\s+بديت|باقي\s+عليه|بيتسلم|تسليمه\s+قريب|ما\s+بديت\s+فيه", normalize_text(text))
        and (action or person or question or "عندي" in raw_tokens)
    )
    clear = bool(
        distress
        or (want and (core or action or person))
        or (action and (person or question))
        or (question and ready)
        or (person and ready)
    )
    return clear, category if clear else ""


def semantic_request(normalized: str, sensitivity: str = "conservative") -> tuple[bool, str, int]:
    """Return (matched, human reason, score) for a paraphrased request."""
    clear, category = clear_service_request(normalized)
    if not clear:
        return False, "", 0
    normalized = " ".join(core_tokens(normalized))
    hits = _concept_hits(normalized)
    want = bool(hits.get("want"))
    person = bool(hits.get("person"))
    action = bool(hits.get("action"))
    task = bool(hits.get("task"))
    question = bool(hits.get("question"))
    if not task:
        return False, "", 0
    # Weak/ambiguous tasks with a weak verb are usually info questions:
    # «احد يعرف موقع الجامعة؟» is not a service request.
    weak_tasks = {"موقع", "تطبيق", "ملخص", "اختبار", "كويز", "امتحان"}
    weak_actions = {"يعرف", "تعرف", "يقدر", "تقدر"}
    if (
        all(_stem_token(t) in weak_tasks for t in hits.get("task", []))
        and hits.get("action")
        and all(_stem_token(a) in weak_actions for a in hits["action"])
        and not want
    ):
        return False, "", 0
    parts = []
    labels = {"want": "طلب", "person": "شخص", "action": "فعل", "task": "مهمة", "question": "سؤال"}
    for key in ("want", "person", "action", "task", "question"):
        if hits.get(key):
            parts.append(f"{labels[key]} «{hits[key][0]}»")
    reason = "فهم ذكي: " + " + ".join(parts)
    strong = (want or question) and action and (person or want)
    if sensitivity == "conservative":
        matched = clear
        score = 8 if matched else 0
    elif sensitivity == "broad":
        matched = bool(task and (want or person or action or question))
        # Pure info questions («متى الاختبار؟») stay out even when broad.
        tokens = {_stem_token(t) for t in normalized.split()}
        if tokens & _INFO_QUESTION_WORDS and not (want or person or action):
            matched = False
        score = 7 if strong else 5
    else:  # balanced
        strong_tasks = {
            "واجب", "واجبات", "مشروع", "مشاريع", "تكليف", "تكاليف", "عذر",
            "اعذار", "صحتي", "باركود", "مرافق", "ماجستير", "دكتوراه", "رساله",
        }
        want_task = want and any(
            _token_variants(t) & strong_tasks for t in hits.get("task", [])
        )
        tokens = set(normalized.split()) | {_stem_token(t) for t in normalized.split()}
        matched = bool(
            (want and (action or person))
            or want_task
            or (person and action)
            or (question and action)
            or (question and task and bool(tokens & {"جاهز", "جاهزه", "حل"}))
        )
        # Info questions stay out: «احد يعرف متى تسليم الواجب؟»
        if tokens & _INFO_QUESTION_WORDS and not want:
            matched = False
        score = 8 if strong else 6
    return matched, (reason if matched else ""), (score if matched else 0)


def _detect_competitor_listing(raw_text: str, normalized: str) -> bool:
    """Detect structured multi-service promotional ads from competitors."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if len(lines) < 3:
        return False
    emoji_count = len(_AD_EMOJI_RE.findall(raw_text))
    service_hits = {m.group(0) for m in _SERVICE_BULLET_TERMS_RE.finditer(normalized)}
    marketing_hits = len(_AD_MARKETING_HINT_RE.findall(normalized))
    if len(service_hits) >= 3 and marketing_hits >= 2:
        return True
    if emoji_count >= 3 and len(service_hits) >= 2 and marketing_hits >= 1:
        return True
    return False


class StudentLeadMatcher:
    def __init__(
        self,
        keywords_file: Path,
        ignore_competitor_ads: bool = True,
        strictness: str | None = None,
        options: MatchOptions | None = None,
    ) -> None:
        self.keywords_file = Path(keywords_file)
        self.ignore_competitor_ads = ignore_competitor_ads
        self.options = (options or MatchOptions()).normalized()
        self.require_intent: bool = True
        self.strictness: str = "strict"
        self.strong_intent_words: list[str] = []
        self.intent_words: list[str] = []
        self.ambiguous_keywords: list[str] = []
        self.categories: dict[str, list[str]] = {}
        self.strong_phrases: list[str] = []
        self.noise_phrases: list[str] = []
        self.exclude_words: list[str] = []

        self._c_strong_intent: list[_CompiledTerm] = []
        self._c_intent: list[_CompiledTerm] = []
        self._ambiguous_norms: set[str] = set()
        self._c_categories: list[tuple[str, list[_CompiledTerm]]] = []
        self._c_strong: list[_CompiledTerm] = []
        self._c_noise: list[_CompiledTerm] = []
        self._c_exclude: list[_CompiledTerm] = []
        self.load()
        if strictness in VALID_STRICTNESS:
            self.strictness = strictness

    def _compile(self) -> None:
        self._c_exclude = _compile_list(self.exclude_words)
        self._c_noise = _compile_list(self.noise_phrases)
        self._c_strong = _compile_list(self.strong_phrases)
        self._c_strong_intent = _compile_list(self.strong_intent_words)
        self._c_intent = _compile_list(self.intent_words)
        self._ambiguous_norms = {normalize_text(w) for w in self.ambiguous_keywords if normalize_text(w)}
        self._c_categories = [
            (cat, _compile_list(words)) for cat, words in self.categories.items()
        ]

    def load(self) -> None:
        data = json.loads(self.keywords_file.read_text(encoding="utf-8"))
        self.require_intent = bool(data.get("require_intent", True))
        file_strictness = str(data.get("strictness", "strict")).strip().lower()
        if file_strictness in VALID_STRICTNESS:
            self.strictness = file_strictness
        self.strong_intent_words = list(data.get("strong_intent_words", []))
        self.intent_words = list(data.get("intent_words", []))
        self.ambiguous_keywords = list(data.get("ambiguous_keywords", []))
        self.categories = {
            str(cat): list(words) for cat, words in data.get("categories", {}).items()
        }
        self.strong_phrases = list(data.get("strong_phrases", []))
        self.noise_phrases = list(data.get("noise_phrases", []))
        self.exclude_words = list(data.get("exclude_words", []))
        self.examples = [str(e) for e in data.get("examples", []) if str(e).strip()]
        self._compile()

    def save(self) -> None:
        data = {
            "require_intent": self.require_intent,
            "strictness": self.strictness,
            "strong_intent_words": self.strong_intent_words,
            "intent_words": self.intent_words,
            "ambiguous_keywords": self.ambiguous_keywords,
            "categories": self.categories,
            "strong_phrases": self.strong_phrases,
            "noise_phrases": self.noise_phrases,
            "exclude_words": self.exclude_words,
            "examples": self.examples,
        }
        self.keywords_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._compile()

    def set_strictness(self, mode: str) -> bool:
        cleaned = mode.strip().lower()
        if cleaned not in VALID_STRICTNESS:
            return False
        self.strictness = cleaned
        return True

    def match(
        self,
        text: str,
        min_length: int = 10,
        strictness: str | None = None,
        options: MatchOptions | None = None,
    ) -> MatchResult:
        mode = strictness if strictness in VALID_STRICTNESS else self.strictness
        opts = (options or self.options).normalized()
        if not text or not text.strip():
            return MatchResult(matched=False, strictness=mode)
        link_hits = detect_links(text)
        if len(text.strip()) < min_length and not clear_service_request(text)[0]:
            return MatchResult(matched=False, strictness=mode)

        normalized = normalize_text(text)
        digit_norm_text = normalize_digits(text)
        # Ten-service meaning classifier: ads, embedded instructions and
        # non-request chatter are silently ignored, never answered in group.
        service = classify_service(text)
        if service.excluded_reason in {
            "competitor_ad", "embedded_instruction", "completed", "channel",
            "asking_existing", "chatter",
        }:
            return MatchResult(matched=False, excluded_reason=service.excluded_reason, strictness=mode)
        service_ok = service.matched and (opts.smart_enabled or opts.ai_enabled)
        hard_reject = irrelevant_reason(text)
        if hard_reject:
            return MatchResult(matched=False, excluded_reason=hard_reject, strictness=mode)

        # Link rules: a keyword like «روابط واتساب» matches every such link.
        all_terms = (
            [w for words in self.categories.values() for w in words]
            + self.strong_phrases + self.strong_intent_words + self.intent_words
        )
        term_norms = {normalize_text(t) for t in all_terms}
        rule_kinds = {
            kind for kind, aliases in LINK_RULE_ALIASES.items()
            if term_norms & {normalize_text(a) for a in aliases}
        }

        def _link_wanted(hit: LinkHit) -> bool:
            if hit.kind == "whatsapp":
                return opts.whatsapp_links or "whatsapp" in rule_kinds
            if hit.kind == "telegram_invite":
                return opts.telegram_invite_links or bool(
                    rule_kinds & {"telegram_invite", "telegram"}
                )
            return "telegram" in rule_kinds

        wanted_links = [h for h in link_hits if _link_wanted(h)]
        semantic_ok, semantic_reason, semantic_score = (
            semantic_request(normalized, opts.sensitivity)
            if opts.smart_enabled else (False, "", 0)
        )
        example_ok, example_reason, example_score = example_match(text, self.examples)
        ai_result = (
            get_local_classifier(
                self.examples, list(opts.positive_feedback),
                list(opts.negative_feedback),
            ).classify(text, opts.sensitivity)
            if opts.ai_enabled else None
        )
        ai_ok = bool(ai_result and ai_result.matched)

        # 1. Exclude competitor ads first
        for ex in self._c_exclude:
            # Legacy link fragments in exclude_words must not veto an
            # explicitly wanted link type (ads are still caught below).
            if wanted_links and ex.norm in {"wa.me/", "api.whatsapp.com", "t.me/+"}:
                continue
            if ex.matches(normalized):
                return MatchResult(
                    matched=False,
                    excluded_reason=f"exclude_word:{ex.raw}",
                    strictness=mode,
                )

        if self.ignore_competitor_ads:
            if _is_offer(normalized):
                return MatchResult(matched=False, excluded_reason="competitor_offer", strictness=mode)
            if _WHATSAPP_RE.search(digit_norm_text) and not wanted_links:
                return MatchResult(matched=False, excluded_reason="whatsapp_link", strictness=mode)
            if _PROMO_HANDLE_RE.search(normalized):
                return MatchResult(matched=False, excluded_reason="competitor_handle", strictness=mode)
            # Phone number inside an ad-like message (supports Arabic-Indic digits too)
            if not wanted_links and _PHONE_RE.search(digit_norm_text) and (
                "للتواصل" in normalized
                or "خاص" in normalized
                or "واتس" in normalized
                or "للطلب" in normalized
                or len(text) > 110
            ):
                return MatchResult(matched=False, excluded_reason="competitor_phone", strictness=mode)
            if _detect_competitor_listing(text, normalized):
                return MatchResult(matched=False, excluded_reason="competitor_listing", strictness=mode)

        # Precise gate: only a clear wanted-service request, a very similar
        # taught example, or an explicitly enabled link type may alert.
        clear_ok, clear_category = clear_service_request(text)
        # High-confidence local AI may generalise beyond the rule gate;
        # hard rejects (ads/narrative/advice/links) already ran above.
        ai_gate_ok = bool(ai_ok and ai_result and ai_result.confidence >= 0.8)
        if not clear_ok and not example_ok and not ai_gate_ok and not service_ok:
            return MatchResult(
                matched=False,
                excluded_reason="not_clear_service_request",
                strictness=mode,
            )

        # 2. Match strong phrases (highest-confidence student requests)
        matched_strong = [p.raw for p in self._c_strong if p.matches(normalized)]

        # 3. Match strong intent words & general intent words
        matched_strong_intent = [w.raw for w in self._c_strong_intent if w.matches(normalized)]
        matched_intent = [w.raw for w in self._c_intent if w.matches(normalized)]
        has_paid_cue = _PAID_CUE_RE.search(normalized) is not None

        # 4. Reject obvious non-lead student chatter (dates, grades, links, free summaries)
        if not matched_strong and not has_paid_cue and not semantic_ok and not example_ok and not ai_ok and not wanted_links:
            for ns in self._c_noise:
                if ns.matches(normalized):
                    return MatchResult(
                        matched=False,
                        excluded_reason=f"non_lead_context:{ns.raw}",
                        strictness=mode,
                    )

        # Fast short-circuit before scanning all categories
        if (
            self.require_intent and not matched_strong and not matched_strong_intent
            and not matched_intent and not semantic_ok and not example_ok and not ai_ok and not wanted_links and not service_ok
        ):
            return MatchResult(matched=False, strictness=mode)

        # 5. Match categories & service keywords
        matched_categories: list[str] = []
        matched_keywords: list[str] = []
        matched_keyword_norms: list[str] = []
        for category, compiled_words in self._c_categories:
            hits = [w for w in compiled_words if w.matches(normalized)]
            if hits:
                matched_categories.append(category)
                for h in hits:
                    if h.raw not in matched_keywords:
                        matched_keywords.append(h.raw)
                        matched_keyword_norms.append(h.norm)

        for hit in wanted_links:
            if hit.label not in matched_categories:
                matched_categories.append(hit.label)
            if hit.label not in matched_keywords:
                matched_keywords.append(hit.label)
        if semantic_ok and not matched_categories:
            matched_categories.append("طلب")
        if example_ok and "مثال مدرّب" not in matched_categories:
            matched_categories.append("مثال مدرّب")
        if ai_ok and ai_result and ai_result.label not in matched_categories:
            matched_categories.append(ai_result.label)
        if service_ok and service.label not in matched_categories:
            matched_categories.append(service.label)

        # Decide if this message has enough signal
        if not matched_strong and not matched_keywords and not semantic_ok and not example_ok and not ai_ok and not wanted_links and not service_ok:
            return MatchResult(matched=False, strictness=mode)
        # Outside the ten services: silent, unless the owner explicitly
        # taught this example or enabled that link type.
        if not service_ok and not example_ok and not wanted_links:
            return MatchResult(matched=False, excluded_reason="outside_ten_services", strictness=mode)

        # Track whether all matched keywords are ambiguous chatter words (e.g. "اختبار", "تخرج", "موقع")
        only_ambiguous = not semantic_ok and not example_ok and not ai_ok and not wanted_links and bool(matched_keyword_norms) and all(
            norm in self._ambiguous_norms for norm in matched_keyword_norms
        )

        # 6. Compute weighted precision score (capped cleanly out of 10 for display)
        unique_cats = len(set(matched_categories))
        raw_score = (
            len(matched_strong) * 5
            + len(matched_strong_intent) * 3
            + unique_cats * 2
            + len(matched_keywords)
            + len(matched_intent)
            + semantic_score
            + example_score
            + (ai_result.score if ai_ok and ai_result else 0)
            + (6 if wanted_links else 0)
        )
        if only_ambiguous and not matched_strong and not matched_strong_intent and not has_paid_cue:
            raw_score = max(1, raw_score - 3)

        # Enforce strictness mode gates to kill false positives
        if mode == "strict":
            if not matched_strong and not matched_strong_intent and not has_paid_cue and not semantic_ok and not example_ok and not ai_ok and not wanted_links and not service_ok:
                return MatchResult(
                    matched=False,
                    score=raw_score,
                    excluded_reason="strict_mode:يحتاج_عبارة_طلب_مباشرة",
                    strictness=mode,
                )
        elif mode == "balanced":
            if only_ambiguous and not matched_strong and not matched_strong_intent and not has_paid_cue:
                return MatchResult(
                    matched=False,
                    score=raw_score,
                    excluded_reason=f"ambiguous_keyword:{matched_keywords[0]}",
                    strictness=mode,
                )
            if not matched_strong and not matched_strong_intent and not semantic_ok and not example_ok and not ai_ok and not wanted_links and raw_score < 4:
                return MatchResult(
                    matched=False,
                    score=raw_score,
                    excluded_reason="low_confidence",
                    strictness=mode,
                )

        if matched_strong or (matched_strong_intent and matched_keywords) or raw_score >= 7:
            confidence = "عالية 🔥"
        elif raw_score >= 5:
            confidence = "متوسطة ✨"
        else:
            confidence = "محتملة 🔎"

        parts: list[str] = []
        if semantic_ok:
            parts.append("فهم ذكي")
        if example_ok:
            parts.append("مثال مدرّب")
        if ai_ok:
            parts.append("ذكاء محلي")
        if wanted_links:
            parts.append("رابط ×" + str(len(wanted_links)))
        if matched_strong:
            parts.append(f"عبارة قوية ×{len(matched_strong)}")
        if matched_strong_intent:
            parts.append(f"نية مباشرة ×{len(matched_strong_intent)}")
        if matched_intent:
            parts.append(f"طلب ×{len(matched_intent)}")
        if matched_keywords:
            parts.append(f"خدمة ×{len(matched_keywords)}")
        if only_ambiguous and not matched_strong and not matched_strong_intent:
            parts.append("كلمة عامة (-3)")

        combined_intents = []
        for item in matched_strong_intent + matched_intent:
            if item not in combined_intents:
                combined_intents.append(item)

        return MatchResult(
            matched=True,
            score=min(10, raw_score),
            confidence=confidence,
            categories=matched_categories or ["طلب مباشر"],
            keywords=matched_keywords[:8],
            intent_words=combined_intents[:6],
            strong_phrases=matched_strong[:3],
            strong_intent_words=matched_strong_intent[:4],
            score_breakdown=" • ".join(parts),
            strictness=mode,
            link_types=[h.kind for h in link_hits],
            links=[h.url for h in link_hits],
            ai_category=ai_result.category if ai_result else "",
            ai_confidence=ai_result.confidence if ai_result else 0.0,
            ai_reason=ai_result.reason if ai_result else "",
            service_number=service.service_number if service_ok else 0,
            service_name=service.service_name if service_ok else "",
            service_details=service.details if service_ok else "",
            reason="؛ ".join(
                x for x in (
                    f"الخدمة: {service.label}" if service_ok else "",
                    ai_result.reason if ai_ok and ai_result else "",
                    semantic_reason,
                    example_reason,
                    "، ".join(dict.fromkeys(h.label for h in link_hits)),
                ) if x
            ),
        )

    # --- Persistence helpers ---
    def add_keyword(self, keyword: str, category: str = "مخصصة") -> bool:
        cleaned = keyword.strip()
        if not cleaned:
            return False
        norm = normalize_text(cleaned)
        bucket = self.categories.setdefault(category, [])
        if any(normalize_text(existing) == norm for existing in bucket):
            return False
        bucket.append(cleaned)
        self.save()
        return True

    def remove_keyword(self, keyword: str) -> list[str]:
        norm = normalize_text(keyword.strip())
        removed_from: list[str] = []
        for category, words in list(self.categories.items()):
            new_words = [w for w in words if normalize_text(w) != norm]
            if len(new_words) != len(words):
                removed_from.append(category)
                if new_words:
                    self.categories[category] = new_words
                else:
                    del self.categories[category]
        if removed_from:
            self.save()
        return removed_from

    def clear_all_keywords(self) -> int:
        """Remove every user-trained word/phrase, keeping settings and structure."""
        removed = (
            len(self.strong_intent_words) + len(self.intent_words)
            + len(self.ambiguous_keywords) + len(self.strong_phrases)
            + len(self.noise_phrases) + len(self.exclude_words)
            + sum(len(words) for words in self.categories.values())
            + len(self.examples)
        )
        self.strong_intent_words = []
        self.intent_words = []
        self.ambiguous_keywords = []
        self.categories = {category: [] for category in self.categories}
        self.strong_phrases = []
        self.noise_phrases = []
        self.exclude_words = []
        self.examples = []
        self.save()
        return removed

    def add_exclude(self, phrase: str) -> bool:
        cleaned = phrase.strip()
        if not cleaned:
            return False
        norm = normalize_text(cleaned)
        if any(normalize_text(existing) == norm for existing in self.exclude_words):
            return False
        self.exclude_words.append(cleaned)
        self.save()
        return True

    def remove_exclude(self, phrase: str) -> bool:
        norm = normalize_text(phrase.strip())
        new_list = [w for w in self.exclude_words if normalize_text(w) != norm]
        if len(new_list) == len(self.exclude_words):
            return False
        self.exclude_words = new_list
        self.save()
        return True

    def add_strong_phrase(self, phrase: str) -> bool:
        cleaned = phrase.strip()
        if not cleaned:
            return False
        norm = normalize_text(cleaned)
        if any(normalize_text(existing) == norm for existing in self.strong_phrases):
            return False
        self.strong_phrases.append(cleaned)
        self.save()
        return True

    def remove_strong_phrase(self, phrase: str) -> bool:
        norm = normalize_text(phrase.strip())
        new_list = [w for w in self.strong_phrases if normalize_text(w) != norm]
        if len(new_list) == len(self.strong_phrases):
            return False
        self.strong_phrases = new_list
        self.save()
        return True

    def add_noise_phrase(self, phrase: str) -> bool:
        cleaned = phrase.strip()
        if not cleaned:
            return False
        norm = normalize_text(cleaned)
        if any(normalize_text(existing) == norm for existing in self.noise_phrases):
            return False
        self.noise_phrases.append(cleaned)
        self.save()
        return True

    def remove_noise_phrase(self, phrase: str) -> bool:
        norm = normalize_text(phrase.strip())
        new_list = [w for w in self.noise_phrases if normalize_text(w) != norm]
        if len(new_list) == len(self.noise_phrases):
            return False
        self.noise_phrases = new_list
        self.save()
        return True

    def stats(self) -> dict[str, int]:
        return {
            "categories": len(self.categories),
            "keywords": sum(len(w) for w in self.categories.values()),
            "strong_phrases": len(self.strong_phrases),
            "strong_intent": len(self.strong_intent_words),
            "intent_words": len(self.intent_words),
            "noise_phrases": len(self.noise_phrases),
            "exclude_words": len(self.exclude_words),
            "examples": len(self.examples),
        }
    def add_example(self, example: str) -> bool:
        cleaned = " ".join(example.strip().split())
        if len(core_tokens(cleaned)) < 2:
            return False
        if any(normalize_text(e) == normalize_text(cleaned) for e in self.examples):
            return False
        self.examples.append(cleaned)
        self.save()
        return True

    def remove_example(self, index: int) -> str | None:
        if not 0 <= index < len(self.examples):
            return None
        removed = self.examples.pop(index)
        self.save()
        return removed
