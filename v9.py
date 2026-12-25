"""النسخة التاسعة: قوة فرصة، ذاكرة مرسل، متابعة ذكية، ضبط ذاتي آمن،
تفاصيل رد جاهزة، ملف مواد المشترك، خريطة ذروة ورؤى. دوال نقية سريعة."""
from __future__ import annotations

import hashlib
import re
import time

# --- تفاصيل الرد الجاهزة من نص الطلب (صيغة normalize) ---
_PAGES_RE = re.compile(r"(\d{1,3})\s*(صفحه|صفحات|سلايد|سلايدات|شريحه|شرائح)")
_WORDS_RE = re.compile(r"(\d{3,6})\s*(كلمه|كلمات)")
_BUDGET_RE = re.compile(r"(?:ميزانيتي|ميزانيه|حدود|بحدود|ادفع|بدفع)\s*(?:في حدود\s*)?(\d{2,5})")
_PRICE_ASK_RE = re.compile(r"(بكم|كم سعره|كم سعرها|كم ياخذ|كم تاخذ|سعره كم|سعرها كم)")
_LEVELS = [("ماجستير", r"ماجستير|رساله ماجستير|مشروع ماجستير"),
           ("دكتوراه", r"دكتوراه|رساله دكتوراه"),
           ("دبلوم", r"دبلوم"),
           ("بكالوريوس", r"بكالوريوس|بحث تخرج|مشروع تخرج")]
_FORMATS = [("Word", r"وورد|word|ملف وورد"), ("PDF", r"بي دي اف|pdf"),
            ("PowerPoint", r"بوربوينت|برزنتيشن|powerpoint"),
            ("Excel", r"اكسل|excel"), ("Canva", r"كانفا|canva")]
_LANG_RE = re.compile(r"بالانجليزي|انجليزي|english|بالعربي")


def extract_details(t: str) -> dict:
    """تفاصيل قابلة للرد فورًا: صفحات/شرائح، ميزانية، سؤال سعر، مستوى، صيغة."""
    t = t or ""
    out: dict = {"price_ask": bool(_PRICE_ASK_RE.search(t)), "chips": []}
    m = _PAGES_RE.search(t)
    if m:
        unit = "شريحة" if m.group(2) in ("سلايد", "سلايدات", "شريحه", "شرائح") else "صفحة"
        out["pages"] = int(m.group(1))
        out["chips"].append(f"{m.group(1)} {unit}")
    m = _WORDS_RE.search(t)
    if m:
        out["chips"].append(f"{m.group(1)} كلمة")
    m = _BUDGET_RE.search(t)
    if m:
        out["budget"] = int(m.group(1))
        out["chips"].append(f"ميزانية ~{m.group(1)} ريال")
    if out["price_ask"]:
        out["chips"].append("يسأل عن السعر")
    for label, pat in _LEVELS:
        if re.search(pat, t):
            out["level"] = label
            out["chips"].append(label)
            break
    for label, pat in _FORMATS:
        if re.search(pat, t):
            out["chips"].append(label)
            break
    if _LANG_RE.search(t):
        out["chips"].append("بالإنجليزي" if re.search(r"انجليزي|english", t) else "بالعربي")
    return out


# --- ذاكرة المرسل: بصمة فقط، بلا اسم/رقم/نص ---
def sender_key(uid: str, sender_id) -> str:
    sid = str(sender_id or "").strip()
    if not sid or sid == "0":
        return ""
    return hashlib.sha1(f"{uid}:{sid}".encode()).hexdigest()[:16]


def sender_record(store: dict, key: str) -> dict:
    return store.get(key) or {"n": 0, "ok": 0, "no": 0, "contacted": 0,
                              "deals": 0, "last": 0, "services": {}}


def sender_touch(store: dict, key: str, service: str = "",
                 now: float | None = None) -> dict:
    """تسجيل ظهور طلب جديد من المرسل؛ تقليم الأقدم فوق 2000."""
    if not key:
        return {}
    rec = sender_record(store, key)
    rec["n"] = int(rec.get("n", 0)) + 1
    rec["last"] = int(now or time.time())
    if service:
        svc = rec.setdefault("services", {})
        svc[service] = int(svc.get(service, 0)) + 1
        rec["services"] = dict(sorted(svc.items(), key=lambda x: -x[1])[:5])
    store[key] = rec
    if len(store) > 2000:
        for old in sorted(store, key=lambda k: store[k].get("last", 0))[:500]:
            store.pop(old, None)
    return rec


def sender_outcome(store: dict, key: str, outcome: str) -> None:
    if not key or outcome not in ("ok", "no", "contacted", "deals"):
        return
    rec = sender_record(store, key)
    rec[outcome] = int(rec.get(outcome, 0)) + 1
    rec["last"] = int(time.time())
    store[key] = rec


def sender_boost(rec: dict) -> int:
    """دفعة/عقوبة محدودة: اتفاق سابق أقوى إشارة، وتقييم سلبي متكرر يُضعف."""
    if not rec or int(rec.get("n", 0)) <= 1:
        return 0
    if int(rec.get("no", 0)) >= 3 and not rec.get("deals"):
        return -12  # تقييم سلبي متكرر يلغي أي دفعة عودة
    boost = 0
    if int(rec.get("deals", 0)) >= 1:
        boost += 10
    elif int(rec.get("contacted", 0)) >= 1:
        boost += 5
    elif int(rec.get("ok", 0)) >= 2:
        boost += 4
    elif int(rec.get("n", 0)) >= 3:
        boost += 2
    if int(rec.get("no", 0)) >= 2 and not rec.get("ok"):
        boost -= 6
    return max(-12, min(12, boost))


def sender_note(rec: dict) -> str:
    if not rec or int(rec.get("n", 0)) <= 1:
        return ""
    n = int(rec["n"])
    if int(rec.get("deals", 0)) >= 1:
        return f"🤝 طالب عائد: اتفقت معه قبل ({n} طلبات)"
    if int(rec.get("no", 0)) >= 3 and not rec.get("deals"):
        return f"⚠️ مرسل متكرر بتقييمات سلبية ({n} طلبات)"
    if int(rec.get("contacted", 0)) >= 1:
        return f"📩 طالب عائد: تواصلت معه قبل ({n} طلبات)"
    return f"🔁 طالب عائد ({n} طلبات سابقة)"


# --- قوة الفرصة: احتمال تحويل مركّب، لا درجة تصنيف فقط ---
def deal_power(result: dict, details: dict, sender_rec: dict | None = None,
               subject_match: bool = False) -> int:
    score = int(result.get("score", 0))
    priority = int(result.get("priority_score", 0))
    power = score * 0.52 + priority * 0.28
    if details.get("price_ask"):
        power += 7  # سؤال السعر إشارة شراء
    if details.get("budget"):
        power += 5
    deadline = str(result.get("deadline", ""))
    if deadline.startswith("اليوم"):
        power += 7
    elif deadline.startswith("غدًا"):
        power += 4
    elif deadline:
        power += 2
    power += min(6, len(details.get("chips") or []) * 2)
    if subject_match:
        power += 6
    power += sender_boost(sender_rec or {})
    power -= int(result.get("ad_probability", 0)) * 0.12
    return max(0, min(100, round(power)))


def power_label(power: int) -> str:
    if power >= 80:
        return "🔥 ساخنة"
    if power >= 65:
        return "⚡ قوية"
    if power >= 50:
        return "✨ جيدة"
    return "عادية"


# --- ضبط ذاتي آمن: حد إرسال لكل خدمة من تقييمات حقيقية، محدود ومشروط بعينة ---
def service_precision_map(feedback_lines: list) -> dict:
    out: dict = {}
    for d in feedback_lines:
        svc = str(d.get("service") or "")
        if not svc:
            continue
        row = out.setdefault(svc, {"ok": 0, "no": 0})
        if d.get("verdict") in ("ok", "important"):
            row["ok"] += 1
        elif d.get("verdict") in ("no", "ad", "wrong", "unrelated"):
            row["no"] += 1
    return out


def threshold_adjustment(ok: int, no: int) -> int:
    """لا تعديل قبل 8 تقييمات؛ التعديل بين -5 و+10 فقط."""
    total = ok + no
    if total < 8:
        return 0
    precision = ok * 100 / total
    if precision >= 85:
        return -5
    if precision >= 70:
        return 0
    if precision >= 50:
        return 5
    return 10


def autotune_rows(precision_map: dict) -> list:
    rows = []
    for svc, row in precision_map.items():
        total = row["ok"] + row["no"]
        if total < 3:
            continue
        rows.append([svc, round(row["ok"] * 100 / total), total,
                     threshold_adjustment(row["ok"], row["no"])])
    return sorted(rows, key=lambda x: (-x[2], x[1]))[:8]


# --- متابعة ذكية: ساخنة بلا تواصل، وتواصل بلا اتفاق ---
HOT_AFTER = 30 * 60
DEAL_AFTER = 6 * 3600
EXPIRE_AFTER = 7 * 86400


def due_followups(pending: dict, now: float | None = None) -> list:
    """[(kind, hash)] مستحقة الآن؛ التذكير مرة واحدة لكل مرحلة."""
    now = time.time() if now is None else now
    due = []
    for h, item in (pending or {}).items():
        ts = float(item.get("ts", 0) or 0)
        if not ts or now - ts > EXPIRE_AFTER:
            continue
        stage = item.get("stage", "")
        if stage == "deal":
            continue
        if stage == "contact":
            stage_ts = float(item.get("stage_ts", ts) or ts)
            if now - stage_ts >= DEAL_AFTER and not item.get("reminded_deal"):
                due.append(("deal", h))
        elif not stage and not item.get("reminded_hot"):
            hot = int(item.get("power", 0)) >= 75 or int(item.get("score", 0)) >= 90
            if hot and now - ts >= HOT_AFTER:
                due.append(("hot", h))
    return due


def pending_followup_count(pending: dict, uid: str) -> int:
    now = time.time()
    return sum(1 for item in (pending or {}).values()
               if str(item.get("uid", "")) == str(uid)
               and item.get("stage") != "deal"
               and now - float(item.get("ts", 0) or 0) <= EXPIRE_AFTER)


# --- ملف مواد المشترك: مطابقة مادة ترفع القوة وتُعلَّم في البطاقة ---
def clean_subjects(raw) -> list:
    out = []
    for x in raw or []:
        s = str(x).strip()[:40]
        if len(s) >= 3 and s not in out:
            out.append(s)
    return out[:20]


def subject_match(normalized_text: str, subjects: list, normalize_fn) -> str:
    t = normalized_text or ""
    for s in subjects or []:
        ns = normalize_fn(s)
        if ns and ns in t:
            return s
    return ""


# --- خريطة ذروة ورؤى أسبوعية ---
def hour_heatmap(stats: dict, days: int = 7) -> list:
    keys = sorted(stats)[-days:] if stats else []
    hours = [0] * 24
    for k in keys:
        for h, n in (stats.get(k, {}).get("by_hour") or {}).items():
            try:
                hours[int(h) % 24] += int(n)
            except Exception:
                pass
    return hours


def best_window(hours: list) -> str:
    if not hours or not any(hours):
        return ""
    best, best_sum = 0, -1
    for start in range(24):
        total = sum(hours[(start + i) % 24] for i in range(3))
        if total > best_sum:
            best, best_sum = start, total
    return f"{best:02d}:00–{(best + 3) % 24:02d}:00"


def weekly_insight(stats: dict, days: int = 7) -> dict:
    keys = sorted(stats)[-days:] if stats else []
    alerts = sum(int(stats.get(k, {}).get("alerts", 0)) for k in keys)
    contacted = sum(int(stats.get(k, {}).get("contacted", 0)) for k in keys)
    deals = sum(int(stats.get(k, {}).get("deals", 0)) for k in keys)
    services: dict = {}
    svc_deals: dict = {}
    for k in keys:
        for name, n in (stats.get(k, {}).get("by_service") or {}).items():
            services[name] = services.get(name, 0) + int(n)
        for name, n in (stats.get(k, {}).get("by_service_deals") or {}).items():
            svc_deals[name] = svc_deals.get(name, 0) + int(n)
    top = max(services, key=services.get) if services else ""
    best_deal_svc = max(svc_deals, key=svc_deals.get) if svc_deals else ""
    window = best_window(hour_heatmap(stats, days))
    conv = round(deals * 100 / alerts) if alerts else 0
    contact_rate = round(contacted * 100 / alerts) if alerts else 0
    if alerts and contact_rate < 30:
        tip = "تواصلك مع الفرص منخفض: ركّز على الساخنة 🔥 أولًا وفعّل التذكير."
    elif contacted and deals * 100 // max(contacted, 1) < 25:
        tip = "التواصل جيد والاتفاق أقل: تابع المتواصل معهم بعد 6 ساعات."
    elif window:
        tip = f"أفضل وقت حضورك: {window} (ذروة الطلبات)."
    else:
        tip = "اجمع تقييمات أكثر لتظهر رؤى أدق."
    return {"alerts": alerts, "contacted": contacted, "deals": deals,
            "conv": conv, "contact_rate": contact_rate, "top_service": top,
            "best_deal_service": best_deal_svc, "best_window": window,
            "tip": tip}


def client_risks(store: dict, admin_ids: set, now: float | None = None) -> list:
    """عملاء قرب الانتهاء (≤3 أيام) للإدارة: معرّف مقنّع فقط."""
    now = time.time() if now is None else now
    out = []
    for uid, rec in (store or {}).items():
        if uid in admin_ids or not rec.get("expires"):
            continue
        left = float(rec["expires"]) - now
        if 0 < left <= 3 * 86400:
            out.append([f"••{str(uid)[-4:]}", max(0, int(left // 86400)),
                        int(rec.get("deals", 0)), int(rec.get("alerts", 0))])
    return sorted(out, key=lambda x: x[1])[:10]
