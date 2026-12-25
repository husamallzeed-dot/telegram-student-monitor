"""النسخة الثامنة: مواعيد، اهتمامات خدمة، ساعات هدوء، مسار فرص، صحة وتدقيق.
دوال نقية سريعة لا تلمس الشبكة ولا تبطئ مسار التنبيه."""
from __future__ import annotations

import re
import time

# --- اهتمامات الخدمة: 8 مجموعات واضحة للمشترك بدل 24 تصنيفًا ---
INTEREST_GROUPS = {
    "عروض وتصميم": ["تصميم عروض تقديمية", "إنفوجرافيك", "هويات وشعارات",
                     "بوسترات أكاديمية", "موشن جرافيك", "مونتاج وفيديو تعليمي",
                     "تصميم عام", "مطبوعات", "مخططات ونماذج"],
    "تنسيق وتدقيق": ["تنسيق Word", "تنسيق أبحاث ورسائل", "تدقيق لغوي",
                      "توثيق ومراجع"],
    "شرح وتلخيص": ["شرح وتعليم"],
    "تحليل وبيانات": ["تحليل بيانات", "استبيانات"],
    "ترجمة": ["ترجمة ومراجعة لغوية"],
    "سيرة وملفات إنجاز": ["سيرة ذاتية", "ملفات إنجاز"],
    "برمجة وواجهات": ["دعم تقني وبرمجي تعليمي", "واجهات تطبيقات ومواقع",
                       "نماذج أولية"],
    "مراجعة واستشارات": ["مراجعة مشاريع", "استشارات أكاديمية مشروعة"],
}
_SERVICE_GROUP = {svc: grp for grp, svcs in INTEREST_GROUPS.items() for svc in svcs}


def interest_group(service: str) -> str:
    return _SERVICE_GROUP.get(str(service or ""), "")


def interests_allow(rec: dict, result: dict, custom: bool = False) -> bool:
    """قائمة فارغة = كل الخدمات. الجملة المخصصة تمر دائمًا."""
    if custom:
        return True
    wanted = [x for x in (rec.get("interests") or []) if x in INTEREST_GROUPS]
    if not wanted:
        return True
    services = result.get("services") or [result.get("service")]
    return any(interest_group(s) in wanted for s in services)


def clean_interests(raw) -> list:
    out = []
    for x in raw or []:
        if x in INTEREST_GROUPS and x not in out:
            out.append(x)
    return out[:len(INTEREST_GROUPS)]


# --- استخراج الموعد النهائي من نص الطلب (صيغة normalize) ---
_DEADLINES = [
    ("اليوم", 12, r"اليوم|الليله|قبل نهايه اليوم|نهايه اليوم|قبل الليل|الحين ضروري"),
    ("غدًا", 7, r"بكره|بكرة|غدا|غدًا|باكر|قبل بكره"),
    ("بعد غد", 4, r"بعد بكره|بعد غد"),
    ("قبل التسليم", 6, r"قبل التسليم|موعد التسليم|اخر موعد|آخر موعد|ديدلاين|deadline"),
    ("نهاية الأسبوع", 3, r"نهايه الاسبوع|نهاية الأسبوع|قبل الويكند|الخميس|الجمعه"),
]
_DEADLINE_RES = [(label, boost, re.compile(pat)) for label, boost, pat in _DEADLINES]
_CLOCK_RE = re.compile(r"الساعه\s*(\d{1,2})")


def extract_deadline(normalized_text: str) -> tuple[str, int]:
    """يرجع (وصف الموعد، دفعة أولوية). فارغ إن لم يُذكر موعد."""
    t = normalized_text or ""
    for label, boost, rx in _DEADLINE_RES:
        if rx.search(t):
            m = _CLOCK_RE.search(t)
            if m and label in ("اليوم", "غدًا"):
                return f"{label} الساعة {m.group(1)}", boost
            return label, boost
    m = _CLOCK_RE.search(t)
    if m:
        return f"الساعة {m.group(1)}", 5
    return "", 0


# --- ساعات الهدوء لكل مشترك (افتراضيًا مغلقة؛ العاجل يمر دائمًا) ---
def clean_quiet(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    def _h(v, d):
        try:
            return max(0, min(23, int(v)))
        except Exception:
            return d
    return {"on": bool(raw.get("on")), "start": _h(raw.get("start"), 1),
            "end": _h(raw.get("end"), 7)}


def in_quiet_hours(rec: dict, hour: int | None = None) -> bool:
    q = clean_quiet(rec.get("quiet"))
    if not q["on"] or q["start"] == q["end"]:
        return False
    h = time.localtime().tm_hour if hour is None else hour
    if q["start"] < q["end"]:
        return q["start"] <= h < q["end"]
    return h >= q["start"] or h < q["end"]  # نافذة تعبر منتصف الليل


def quiet_release_ts(rec: dict, now: float | None = None) -> float:
    """وقت انتهاء نافذة الهدوء الحالية لإرسال التنبيهات المحفوظة."""
    q = clean_quiet(rec.get("quiet"))
    now = time.time() if now is None else now
    lt = time.localtime(now)
    end = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, q["end"], 0, 0,
                       0, 0, -1))
    if end <= now:
        end += 86400
    return end


def quiet_allows(rec: dict, result: dict, custom: bool = False,
                 hour: int | None = None) -> bool:
    """True = أرسل الآن. العاجل جدًا والجملة المخصصة لا يُحفظان."""
    if custom or not in_quiet_hours(rec, hour):
        return True
    urgent = (int(result.get("priority_score", 0)) >= 80
              or int(result.get("score", 0)) >= 90
              or result.get("deadline") == "اليوم")
    return urgent


# --- مسار الفرصة: تنبيه ← تواصل ← اتفاق ---
PIPELINE_STAGES = {"contact": "📩 تم التواصل", "deal": "🤝 تم الاتفاق"}


def funnel(stats: dict, days: int = 7) -> dict:
    keys = sorted(stats)[-days:] if stats else []
    alerts = sum(int(stats.get(k, {}).get("alerts", 0)) for k in keys)
    contacted = sum(int(stats.get(k, {}).get("contacted", 0)) for k in keys)
    deals = sum(int(stats.get(k, {}).get("deals", 0)) for k in keys)
    return {"alerts": alerts, "contacted": contacted, "deals": deals,
            "conv": round(deals * 100 / alerts) if alerts else 0}


def trend(stats: dict, days: int = 7) -> list:
    keys = sorted(stats)[-days:] if stats else []
    return [[k[5:], int(stats.get(k, {}).get("alerts", 0))] for k in keys]


def peak_hour(stats: dict, days: int = 7) -> str:
    keys = sorted(stats)[-days:] if stats else []
    hours: dict = {}
    for k in keys:
        for h, n in (stats.get(k, {}).get("by_hour") or {}).items():
            hours[h] = hours.get(h, 0) + int(n)
    if not hours:
        return ""
    best = max(hours, key=lambda h: hours[h])
    return f"{best}:00"


def top_services(stats: dict, days: int = 7, limit: int = 4) -> list:
    keys = sorted(stats)[-days:] if stats else []
    svc: dict = {}
    for k in keys:
        for name, n in (stats.get(k, {}).get("by_service") or {}).items():
            svc[name] = svc.get(name, 0) + int(n)
    return [[name, n] for name, n in
            sorted(svc.items(), key=lambda x: -x[1])[:limit]]


def precision(ok: int, no: int) -> int:
    total = ok + no
    return round(ok * 100 / total) if total else 0


def health_score(connected: int, total: int, outbox: int, dead: int,
                 paused: bool) -> int:
    """درجة صحة تشغيلية 0-100 للإدارة: اتصال وصادر وتوقف."""
    score = 100
    if total:
        score -= round((1 - connected / total) * 50)
    score -= min(25, outbox * 2)
    score -= min(25, dead * 10)
    if paused:
        score -= 20
    return max(0, min(100, score))
