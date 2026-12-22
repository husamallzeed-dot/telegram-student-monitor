from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# Unicode ranges for Arabic diacritics (tashkeel) and tatweel
_ARABIC_DIACRITICS_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670]")
_TATWEEL_RE = re.compile(r"\u0640+")
_MULTISPACE_RE = re.compile(r"\s+")
# Collapse 3+ repeated characters (e.g., "مشرووووع" -> "مشروع", "احتاااااج" -> "احتاج")
_ELONGATED_CHAR_RE = re.compile(r"(.)\1{2,}")
# Competitor ad indicators (WhatsApp links / marketing phone numbers)
_WHATSAPP_RE = re.compile(r"(?:wa\.me/|api\.whatsapp\.com|whatsapp\.com/send|واتس(?:اب)?\s*[:：]?\s*\+?\d{7,})", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?:\+|00)?(?:966|967|971|965|974|973|968|20|962)\s*[\d\s\-]{7,12}|\b05\d{8}\b|\b7[01378]\d{7}\b")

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
    }
)

_IS_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def normalize_text(text: str) -> str:
    """Normalize Arabic and Latin text for resilient keyword matching."""
    if not text:
        return ""
    value = text.lower()
    value = _ARABIC_DIACRITICS_RE.sub("", value)
    value = _TATWEEL_RE.sub("", value)
    value = value.translate(_ARABIC_CHAR_MAP)
    value = _ELONGATED_CHAR_RE.sub(r"\1", value)
    value = _MULTISPACE_RE.sub(" ", value).strip()
    return value


def _contains_term(normalized_text: str, raw_term: str) -> bool:
    """Check if term exists with sensible Arabic prefix handling and Latin word boundaries."""
    term = normalize_text(raw_term)
    if not term:
        return False

    # Phrases with spaces or URLs/symbols: substring match is appropriate
    if " " in term or "/" in term or "+" in term or "#" in term:
        return term in normalized_text

    # Single Latin/ASCII word: enforce word boundaries so "hw" doesn't match "show"
    if not _IS_ARABIC_RE.search(term):
        pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
        return re.search(pattern, normalized_text) is not None

    # Single Arabic word: allow common clitic prefixes (و، ف، ب، ل، ال، وال، بال، لل، فال)
    prefix = r"(?:وال|بال|فال|كال|لل|ال|و|ف|ب|ل|ك)?"
    pattern = rf"(?<![\u0600-\u06FF0-9]){prefix}{re.escape(term)}(?![\u0600-\u06FF0-9])"
    return re.search(pattern, normalized_text) is not None


@dataclass
class MatchResult:
    matched: bool
    score: int = 0
    confidence: str = ""
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    intent_words: list[str] = field(default_factory=list)
    strong_phrases: list[str] = field(default_factory=list)
    excluded_reason: str = ""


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
    if " " in term or "/" in term or "+" in term or "#" in term:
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


class StudentLeadMatcher:
    def __init__(self, keywords_file: Path, ignore_competitor_ads: bool = True) -> None:
        self.keywords_file = Path(keywords_file)
        self.ignore_competitor_ads = ignore_competitor_ads
        self.require_intent: bool = True
        self.intent_words: list[str] = []
        self.categories: dict[str, list[str]] = {}
        self.strong_phrases: list[str] = []
        self.exclude_words: list[str] = []
        self._c_intent: list[_CompiledTerm] = []
        self._c_categories: list[tuple[str, list[_CompiledTerm]]] = []
        self._c_strong: list[_CompiledTerm] = []
        self._c_exclude: list[_CompiledTerm] = []
        self.load()

    def _compile(self) -> None:
        self._c_exclude = _compile_list(self.exclude_words)
        self._c_strong = _compile_list(self.strong_phrases)
        self._c_intent = _compile_list(self.intent_words)
        self._c_categories = [
            (cat, _compile_list(words)) for cat, words in self.categories.items()
        ]

    def load(self) -> None:
        data = json.loads(self.keywords_file.read_text(encoding="utf-8"))
        self.require_intent = bool(data.get("require_intent", True))
        self.intent_words = list(data.get("intent_words", []))
        self.categories = {
            str(cat): list(words) for cat, words in data.get("categories", {}).items()
        }
        self.strong_phrases = list(data.get("strong_phrases", []))
        self.exclude_words = list(data.get("exclude_words", []))
        self._compile()

    def save(self) -> None:
        data = {
            "require_intent": self.require_intent,
            "intent_words": self.intent_words,
            "categories": self.categories,
            "strong_phrases": self.strong_phrases,
            "exclude_words": self.exclude_words,
        }
        self.keywords_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._compile()

    def match(self, text: str, min_length: int = 10) -> MatchResult:
        if not text or len(text.strip()) < min_length:
            return MatchResult(matched=False)

        normalized = normalize_text(text)

        # 1. Exclude competitor ads first
        for ex in self._c_exclude:
            if ex.matches(normalized):
                return MatchResult(matched=False, excluded_reason=f"exclude_word:{ex.raw}")

        if self.ignore_competitor_ads:
            if _WHATSAPP_RE.search(text):
                return MatchResult(matched=False, excluded_reason="whatsapp_link")
            # A phone number alone inside a long ad-like text with bullets/emojis is almost always a service provider
            if _PHONE_RE.search(text) and ("للتواصل" in normalized or "خاص" in normalized or len(text) > 120):
                return MatchResult(matched=False, excluded_reason="competitor_phone")

        # 2. Match strong phrases (high-confidence student requests)
        matched_strong = [p.raw for p in self._c_strong if p.matches(normalized)]

        # 3. Match intent words
        matched_intent = [w.raw for w in self._c_intent if w.matches(normalized)]

        # Fast short-circuit before scanning all categories
        if self.require_intent and not matched_strong and not matched_intent:
            return MatchResult(matched=False)

        # 4. Match categories & service keywords
        matched_categories: list[str] = []
        matched_keywords: list[str] = []
        for category, compiled_words in self._c_categories:
            hits = [w.raw for w in compiled_words if w.matches(normalized)]
            if hits:
                matched_categories.append(category)
                for h in hits:
                    if h not in matched_keywords:
                        matched_keywords.append(h)

        # Decide if this message qualifies as a student lead
        if not matched_strong and not matched_keywords:
            return MatchResult(matched=False)

        # 5. Compute confidence score
        score = (
            len(matched_strong) * 4
            + len(set(matched_categories)) * 2
            + len(matched_keywords)
            + len(matched_intent)
        )
        if matched_strong or score >= 6:
            confidence = "عالية 🔥"
        elif score >= 4:
            confidence = "متوسطة ✅"
        else:
            confidence = "محتملة 🔎"

        return MatchResult(
            matched=True,
            score=score,
            confidence=confidence,
            categories=matched_categories or ["طلب مباشر"],
            keywords=matched_keywords[:8],
            intent_words=matched_intent[:5],
            strong_phrases=matched_strong[:3],
        )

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
