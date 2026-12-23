from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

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
    value = _MULTISPACE_RE.sub(" ", value).strip()
    return value


def _contains_term(normalized_text: str, raw_term: str) -> bool:
    """Check if term exists with sensible Arabic prefix handling and Latin word boundaries."""
    ct = _compile_term(raw_term)
    return ct.matches(normalized_text) if ct is not None else False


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
    ) -> None:
        self.keywords_file = Path(keywords_file)
        self.ignore_competitor_ads = ignore_competitor_ads
        self.require_intent: bool = True
        self.strictness: str = "balanced"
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
        file_strictness = str(data.get("strictness", "balanced")).strip().lower()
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
    ) -> MatchResult:
        mode = strictness if strictness in VALID_STRICTNESS else self.strictness
        if not text or len(text.strip()) < min_length:
            return MatchResult(matched=False, strictness=mode)

        normalized = normalize_text(text)
        digit_norm_text = normalize_digits(text)

        # 1. Exclude competitor ads first
        for ex in self._c_exclude:
            if ex.matches(normalized):
                return MatchResult(
                    matched=False,
                    excluded_reason=f"exclude_word:{ex.raw}",
                    strictness=mode,
                )

        if self.ignore_competitor_ads:
            if _WHATSAPP_RE.search(digit_norm_text):
                return MatchResult(matched=False, excluded_reason="whatsapp_link", strictness=mode)
            if _PROMO_HANDLE_RE.search(normalized):
                return MatchResult(matched=False, excluded_reason="competitor_handle", strictness=mode)
            # Phone number inside an ad-like message (supports Arabic-Indic digits too)
            if _PHONE_RE.search(digit_norm_text) and (
                "للتواصل" in normalized
                or "خاص" in normalized
                or "واتس" in normalized
                or "للطلب" in normalized
                or len(text) > 110
            ):
                return MatchResult(matched=False, excluded_reason="competitor_phone", strictness=mode)
            if _detect_competitor_listing(text, normalized):
                return MatchResult(matched=False, excluded_reason="competitor_listing", strictness=mode)

        # 2. Match strong phrases (highest-confidence student requests)
        matched_strong = [p.raw for p in self._c_strong if p.matches(normalized)]

        # 3. Match strong intent words & general intent words
        matched_strong_intent = [w.raw for w in self._c_strong_intent if w.matches(normalized)]
        matched_intent = [w.raw for w in self._c_intent if w.matches(normalized)]
        has_paid_cue = _PAID_CUE_RE.search(normalized) is not None

        # 4. Reject obvious non-lead student chatter (dates, grades, links, free summaries)
        if not matched_strong and not has_paid_cue:
            for ns in self._c_noise:
                if ns.matches(normalized):
                    return MatchResult(
                        matched=False,
                        excluded_reason=f"non_lead_context:{ns.raw}",
                        strictness=mode,
                    )

        # Fast short-circuit before scanning all categories
        if self.require_intent and not matched_strong and not matched_strong_intent and not matched_intent:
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

        # Decide if this message has enough signal
        if not matched_strong and not matched_keywords:
            return MatchResult(matched=False, strictness=mode)

        # Track whether all matched keywords are ambiguous chatter words (e.g. "اختبار", "تخرج", "موقع")
        only_ambiguous = bool(matched_keyword_norms) and all(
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
        )
        if only_ambiguous and not matched_strong and not matched_strong_intent and not has_paid_cue:
            raw_score = max(1, raw_score - 3)

        # Enforce strictness mode gates to kill false positives
        if mode == "strict":
            if not matched_strong and not matched_strong_intent and not has_paid_cue:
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
            if not matched_strong and not matched_strong_intent and raw_score < 4:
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
        }
