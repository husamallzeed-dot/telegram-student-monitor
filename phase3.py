"""المرحلة الثالثة: طبقة نضج فوق مصنّف المرحلة الثانية (محلية، بلا أسرار).

لا تستبدل البوت الشغال وحدها؛ تُفعَّل عند النشر بموافقة المالك.
كل الدوال نقية/قابلة للاختبار عدا سجل المعالجة وسجل الأخطاء (ملفات محلية).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import Counter, deque
from pathlib import Path

PHASE3_VERSION = "5.0.0"
RULES_VERSION = "rules-2026-12-25-v5"

# --- 14) قواعد مُعرّفة: معرف/وزن/إصدار/حالة/سبب، وكشف تعارض ---
RULES = [
 {"id": "R-BLOCK-01", "kind": "block", "weight": 100, "version": RULES_VERSION, "enabled": True,
  "reason": "غش/انتحال/عذر/حضور نيابة: مراجعة دون تنبيه"},
 {"id": "R-AD-01", "kind": "ad", "weight": 80, "version": RULES_VERSION, "enabled": True,
  "reason": "علامات عرض/تسويق/تواصل أو إعلان متخفٍ"},
 {"id": "R-CTX-01", "kind": "context", "weight": 60, "version": RULES_VERSION, "enabled": True,
  "reason": "رد قصير يرث خدمة الرسالة المرجعية فقط"},
 {"id": "R-NEED-01", "kind": "request", "weight": 50, "version": RULES_VERSION, "enabled": True,
  "reason": "حاجة ضمنية: صعوبة/تراكم/موعد قرب مع خدمة مشروعة"},
 {"id": "R-MIX-01", "kind": "request", "weight": 55, "version": RULES_VERSION, "enabled": True,
  "reason": "طلب حقيقي داخل رسالة مختلطة لا يُلغى برابط/تواصل/سعر"},
 {"id": "R-UNC-01", "kind": "review", "weight": 40, "version": RULES_VERSION, "enabled": True,
  "reason": "منطقة عدم يقين قرب العتبة: مراجعة بدل قرار واثق"},
]

def rule_conflicts(rules=None) -> list[dict]:
    """تعارض = قاعدتان مفعّلتان بنفس المعرف، أو قبول وحظر بنفس الوزن والهدف."""
    rules = RULES if rules is None else rules
    out, seen = [], {}
    for r in rules:
        if not r.get("enabled"):
            continue
        if r["id"] in seen:
            out.append({"type": "duplicate_id", "id": r["id"]})
        seen[r["id"]] = r
    kinds = {r["kind"] for r in rules if r.get("enabled")}
    if "block" in kinds:
        bw = max(r["weight"] for r in rules if r["kind"] == "block" and r.get("enabled"))
        for r in rules:
            if r.get("enabled") and r["kind"] == "request" and r["weight"] >= bw:
                out.append({"type": "request_outweighs_block", "id": r["id"]})
    return out

# --- 4) إعلانات متخفية بصيغة توصية/سؤال ---
_DISGUISED = [
 re.compile(r"(جربت|تعاملت مع).{0,60}(شغله ممتاز|ممتاز|رائع).{0,60}(خاص|رقمه|يتواصل|يكلمني)"),
 re.compile(r"(انصحكم|انصحكن|انصحك) ب.{0,50}(اسعار|سعر|تسليم سريع|خصم|@)"),
 re.compile(r"(مين|من) يبي .{0,40}(اعرف شخص|اعرف احد|عندي شخص|عندي مصمم)"),
 re.compile(r"اللي يحتاج .{0,40}(يتواصل معي|يكلمني|يراسلني)"),
 re.compile(r"(عندي|اعرف) (مصمم|شخص|احد|وحده).{0,60}(خاص|واتساب|للتواصل)"),
 re.compile(r"^(اشتغل|اعمل|اقدم|اسوي|اصمم|انسق|ادقق) .{0,60}(الحجز|للطلب|خاص|واتساب|اسعار)"),
 re.compile(r"(نصمم|نسوي|نجهز) لك .{0,40}(اطلب|خاص|واتساب|باحتراف)"),
 re.compile(r"خدمه .{0,40}(خصم|عرض|للطلب|خاص)"),
]

def disguised_ad(normalized: str) -> str:
    for i, rx in enumerate(_DISGUISED, 1):
        if rx.search(normalized):
            return f"إعلان متخفٍ (نمط {i})"
    return ""

# --- 3) مقاطع رسالة مختلطة ---
_SEG_SPLIT = re.compile(r"[،,.؛;؟?\n]+|\s+(?:و|بس|لكن)\s+")

def segments(normalized: str) -> list[str]:
    return [s.strip() for s in _SEG_SPLIT.split(normalized) if len(s.strip()) >= 3]

# --- 15) تعدد خدمات ---
def multi_services(normalized: str, legit_cats: dict) -> list[str]:
    return [name for name, pat in legit_cats.items() if re.search(pat, normalized)]

# --- 6) معايرة محافظة: لا نسبة مضللة ---
def calibrated_confidence(score: int, ad_probability: int, label: str) -> int:
    """انكماش نحو 50 كلما اقترب القرار من العتبة؛ تُسمى «ثقة غير معايرة ميدانيًا» في التوثيق."""
    raw = 45 + score * 0.55 - ad_probability * 0.25
    if label in ("probable", "weak"):
        raw = 50 + (raw - 50) * 0.5
    return int(max(30, min(95, raw)))

def uncertainty_zone(score: int, threshold: int = 50, width: int = 8) -> bool:
    return abs(score - threshold) <= width

# --- 7) أولوية منفصلة عن احتمال الطلب ---
def priority_score(result: dict, normalized: str) -> tuple[int, list[str]]:
    pts, why = 0, []
    if result.get("label") == "confirmed": pts += 35; why.append("طلب مؤكد")
    elif result.get("label") == "probable": pts += 20; why.append("طلب محتمل")
    if re.search(r"(ضروري|مستعجل|تكفون|فزعتكم|اليوم|بكره|قبل التسليم|قرب|متوهق|مضغوط)", normalized):
        pts += 30; why.append("استعجال مصرح")
    if re.search(r"(تسليم|مناقشه|ماده|مشروعي|بحثي|رسالتي|موضوع|دليل)", normalized):
        pts += 20; why.append("تفاصيل مكتملة")
    pts += min(15, int(result.get("confidence", 0)) // 7)
    return min(100, pts), why

def priority_label(pts: int) -> str:
    return "عالية جدًا" if pts >= 80 else "عالية" if pts >= 60 else "متوسطة" if pts >= 40 else "منخفضة"

# --- 2) سياق ردود: نافذة صغيرة مرتبطة بالرسالة المرجعية فقط ---
_FOLLOWUP = re.compile(r"^(مين يعرف احد|احد يعرف|دلوني عليه|دلوني عليها|ايوه ضروري|اي ضروري|وكم ياخذ|كم ياخذ|وينه|وينها|ابي مثله|نفس الشي|انا بعد|وانا بعد)\b")

def is_followup(normalized: str) -> bool:
    return bool(_FOLLOWUP.search(normalized)) and len(normalized.split()) <= 6

class ContextWindow:
    """آخر رسائل لكل مجموعة (ذاكرة فقط، حد صغير، لا دمج لأشخاص غير مترابطين)."""
    def __init__(self, per_chat: int = 20, ttl_seconds: int = 3600):
        self.per_chat, self.ttl = per_chat, ttl_seconds
        self._by_chat: dict[str, deque] = {}

    def add(self, chat_id, msg_id, text: str, ts: float | None = None) -> None:
        dq = self._by_chat.setdefault(str(chat_id), deque(maxlen=self.per_chat))
        dq.append({"id": msg_id, "text": (text or "")[:300], "ts": ts or time.time()})

    def referenced(self, chat_id, reply_to_id) -> str:
        """نص الرسالة المرجعية فقط؛ غيابه = نقص سياق لا تخمين."""
        if reply_to_id is None:
            return ""
        now = time.time()
        for item in reversed(self._by_chat.get(str(chat_id), ())):
            if item["id"] == reply_to_id and now - item["ts"] <= self.ttl:
                return item["text"]
        return ""

# --- 8) تكرار متقدم: بصمة + حماية طلب جديد مشابه ---
def simhash(normalized: str, bits: int = 64) -> int:
    vec = [0] * bits
    for tok in set(normalized.split()):
        h = int(hashlib.sha1(tok.encode()).hexdigest()[:16], 16)
        for i in range(bits):
            vec[i] += 1 if (h >> i) & 1 else -1
    out = 0
    for i, v in enumerate(vec):
        if v > 0:
            out |= 1 << i
    return out

def dedup_decision(store: list, uid: str, text_norm: str, service: str,
                   hours: int, chat_id=None, msg_id=None, sender=None) -> dict:
    """قرار تكرار مع سبب ومعرف أصلي؛ خدمة مختلفة أو تفصيل جديد مهم = ليس تكرارًا."""
    now, cutoff = time.time(), time.time() - hours * 3600
    toks = {w for w in text_norm.split() if len(w) > 2}
    fp = simhash(text_norm)
    for item in store:
        if item.get("uid") != uid or item.get("ts", 0) < cutoff:
            continue
        if chat_id is not None and item.get("chat_id") == chat_id and item.get("msg_id") == msg_id:
            return {"duplicate": True, "reason": "نفس معرف الرسالة", "original": item.get("msg_id")}
        if item.get("service") and service and item["service"] != service:
            continue  # طلب جديد لخدمة أخرى لا يُحجب بتشابه عام
        other = set(item.get("tokens", []))
        jac = len(toks & other) / max(len(toks | other), 1)
        if item.get("norm") == text_norm:
            return {"duplicate": True, "reason": "تطابق بعد التطبيع", "original": item.get("msg_id")}
        if jac >= 0.88:
            return {"duplicate": True, "reason": f"تشابه عالٍ {jac:.2f}", "original": item.get("msg_id")}
        if item.get("simhash") is not None and bin(fp ^ int(item["simhash"])).count("1") <= 3 and jac >= 0.7:
            return {"duplicate": True, "reason": "بصمة دلالية قريبة", "original": item.get("msg_id")}
    return {"duplicate": False, "reason": "", "original": None}

# --- 16) رسائل معدلة ---
def edited_decision(old_label: str, new_result: dict) -> str:
    """notify فقط عند تحول مهم إلى طلب؛ otherwise record."""
    if new_result.get("label") in ("confirmed", "probable") and old_label not in ("confirmed", "probable"):
        return "notify"
    if new_result.get("label") != old_label:
        return "record_change"
    return "record_same"

# --- 9) سجل معالجة متين + idempotency + dead-letter ---
class ProcessingLedger:
    """سجل معالجة v5: journal append-only + snapshot مضغوط عند الحاجة.

    قبل v5 كانت كل رسالة تعيد كتابة ملف JSON كاملًا (8.5MB و~150ms × 3
    انتقالات) فتحجب حلقة الأحداث وتؤخر التنبيهات. الآن كل انتقال سطر
    صغير يُلحق بالملف، والتحميل يعيد تشغيل الـjournal فوق الـsnapshot.
    الضمان: at-least-once للمعالجة ومنع تنبيه مزدوج بمفتاح idempotency؛
    لا ادعاء exactly-once عبر Telegram. الاحتفاظ: notified 7 أيام،
    classified 48 ساعة (الرسائل الأقدم من ساعة تُتجاهل أصلًا)،
    والفشل/الميت يبقى للمراجعة."""

    STATES = ("received", "processing", "classified", "notified", "failed", "dead")
    COMPACT_LINES = 20000

    def __init__(self, path: Path, max_attempts: int = 3, retention_days: int = 14):
        self.path, self.max_attempts, self.retention_days = Path(path), max_attempts, retention_days
        self.journal = self.path.with_suffix(".jsonl")
        self.items: dict = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.items = data
        except Exception:
            self.items = {}
        lines = 0
        try:
            for line in self.journal.read_text(encoding="utf-8").splitlines():
                lines += 1
                try:
                    rec = json.loads(line)
                    if isinstance(rec, dict) and rec.get("k"):
                        self.items[rec["k"]] = rec.get("v", {})
                except Exception:
                    continue  # سطر أخير ناقص بعد انقطاع لا يكسر التحميل
        except Exception:
            pass
        self._journal_lines = lines
        before = len(self.items)
        self._prune()
        # ترحيل/ضغط: snapshot قديم ضخم أو journal طويل -> snapshot نظيف مرة واحدة
        if len(self.items) != before or lines > self.COMPACT_LINES or before > 5000:
            self.compact()

    @staticmethod
    def key(uid, chat_id, msg_id) -> str:
        return hashlib.sha1(f"{uid}:{chat_id}:{msg_id}".encode()).hexdigest()[:20]

    def _append(self, k: str) -> None:
        try:
            with self.journal.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"k": k, "v": self.items[k]},
                                    ensure_ascii=False) + "\n")
            self._journal_lines += 1
            if self._journal_lines > self.COMPACT_LINES:
                self.compact()
        except Exception:
            pass  # الذاكرة تحمل الحالة؛ فشل قرص عابر لا يوقف المراقبة

    def compact(self) -> None:
        """snapshot ذري بالعناصر الحية فقط ثم تصفير الـjournal."""
        self._prune()
        try:
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            self.journal.write_text("", encoding="utf-8")
            self._journal_lines = 0
        except Exception:
            pass

    def _save(self) -> None:  # توافق خلفي: لم يعد يعيد كتابة الملف كاملًا
        self.compact()

    def begin(self, uid, chat_id, msg_id) -> tuple[str, bool]:
        k = self.key(uid, chat_id, msg_id)
        if k in self.items:
            return k, False
        self.items[k] = {"state": "received", "attempts": 0, "ts": int(time.time()),
                         "chat_id": str(chat_id), "msg_id": msg_id}
        self._append(k)
        return k, True

    def transition(self, k: str, state: str, **extra) -> dict:
        assert state in self.STATES
        item = self.items.setdefault(k, {"attempts": 0, "ts": int(time.time())})
        if state == "failed":
            item["attempts"] = int(item.get("attempts", 0)) + 1
            if item["attempts"] >= self.max_attempts:
                state = "dead"
        item["state"] = state
        item.update({kk: vv for kk, vv in extra.items() if kk in ("label", "service", "score", "error")})
        item["updated"] = int(time.time())
        self._append(k)
        return item

    def already_notified(self, k: str) -> bool:
        return self.items.get(k, {}).get("state") == "notified"

    def pending(self) -> list[dict]:
        return [v for v in self.items.values() if v.get("state") in ("received", "processing", "failed")]

    def dead(self) -> list[dict]:
        return [v for v in self.items.values() if v.get("state") == "dead"]

    def _prune(self) -> None:
        now = time.time()
        keep = {}
        for k, v in self.items.items():
            state, ts = v.get("state"), v.get("ts", 0)
            if state in ("failed", "dead"):
                keep[k] = v
            elif state == "notified" and ts >= now - 7 * 86400:
                keep[k] = v
            elif state == "classified" and ts >= now - 2 * 86400:
                keep[k] = v
            elif ts >= now - 86400:
                keep[k] = v
        self.items = keep

# --- 10) أعطال صامتة ---
class HealthMonitor:
    def __init__(self, stall_seconds: int = 1800, alert_cooldown: int = 3600):
        self.stall, self.cooldown = stall_seconds, alert_cooldown
        self.started = time.time()
        self.last_received = self.last_processed = self.last_alert = 0.0
        self.last_heartbeat = time.time()
        self.failures = self.processed = 0
        self._last_admin_alert = 0.0

    def heartbeat(self): self.last_heartbeat = time.time()
    def received(self): self.last_received = time.time()
    def done(self, alerted=False):
        self.last_processed = time.time(); self.processed += 1
        if alerted: self.last_alert = time.time()
    def failed(self): self.failures += 1

    def check(self, connected: int, queue_depth: int = 0, oldest_age: float = 0,
              now: float | None = None) -> dict:
        now = now or time.time()
        problems = []
        if connected <= 0:
            problems.append("لا حسابات متصلة")
        # هدوء المجموعات ليس عطلًا: العطل = استقبال بلا معالجة، أو نبض متوقف
        if self.last_received and self.last_processed < self.last_received \
                and now - self.last_received > self.stall:
            problems.append("رسائل مستقبلة بلا معالجة")
        if now - self.last_heartbeat > self.stall:
            problems.append("نبض المراقبة متوقف")
        if queue_depth > 500 or oldest_age > 600:
            problems.append("تراكم طابور")
        rate = self.failures / max(self.processed + self.failures, 1)
        if self.processed + self.failures >= 20 and rate > 0.2:
            problems.append("معدل فشل مرتفع")
        alert = bool(problems) and now - self._last_admin_alert >= self.cooldown
        if alert:
            self._last_admin_alert = now
        return {"ok": not problems, "problems": problems, "admin_alert": alert,
                "last_received_age": int(now - self.last_received) if self.last_received else None,
                "last_processed_age": int(now - self.last_processed) if self.last_processed else None,
                "last_alert_age": int(now - self.last_alert) if self.last_alert else None,
                "queue_depth": queue_depth, "failure_rate": round(rate, 3),
                "uptime_s": int(now - self.started)}

# --- 11) طابور محدود مع backpressure صريح ---
class BoundedQueue:
    """لا إسقاط صامت: الامتلاء يرجع False ليُسجل فشلًا/يُعاد، ولا ينمو بلا حد."""
    def __init__(self, maxsize: int = 1000):
        self.maxsize, self._q = maxsize, deque()
    def put(self, item) -> bool:
        if len(self._q) >= self.maxsize:
            return False
        self._q.append((time.time(), item)); return True
    def get(self):
        return self._q.popleft()[1] if self._q else None
    def depth(self) -> int: return len(self._q)
    def oldest_age(self) -> float:
        return time.time() - self._q[0][0] if self._q else 0.0

# --- 5) سجل أخطاء تصنيف منظم ---
ERROR_KINDS = ("ad_passed", "request_missed", "wrong_service", "wrong_duplicate", "missing_context")

def record_error(path: Path, kind: str, text: str, old_label: str, correct_label: str,
                 reason: str = "", anonymize: bool = True) -> dict:
    assert kind in ERROR_KINDS
    entry = {"ts": int(time.time()), "kind": kind, "old": old_label, "correct": correct_label,
             "reason": reason[:200], "rules": RULES_VERSION, "version": PHASE3_VERSION,
             "text_hash": hashlib.sha1(text.encode()).hexdigest()[:12],
             "text": "" if anonymize else text[:300]}
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry

def error_summary(path: Path) -> dict:
    counts = Counter()
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            counts[json.loads(line).get("kind", "?")] += 1
    except Exception:
        pass
    return dict(counts)

# --- 12/23/24) مقاييس وبوابة تراجع ومقارنة ظل ---
def metrics(pairs: list[tuple[str, bool]]) -> dict:
    """pairs: (متوقع alert/noalert, هل نُبّه فعلًا)"""
    tp = sum(1 for e, a in pairs if e == "alert" and a)
    fp = sum(1 for e, a in pairs if e != "alert" and a)
    fn = sum(1 for e, a in pairs if e == "alert" and not a)
    tn = sum(1 for e, a in pairs if e != "alert" and not a)
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return {"n": len(pairs), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(p, 3), "recall": round(r, 3),
            "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0}

def regression_gate(old: dict, new: dict, max_drop: float = 0.02) -> dict:
    """لا اعتماد إذا تراجع مقياس مهم أكثر من الحد، حتى لو تحسن غيره."""
    drops = {k: round(old[k] - new[k], 3) for k in ("precision", "recall", "f1")}
    ok = all(v <= max_drop for v in drops.values()) and new["fp"] <= old["fp"] + 1
    return {"accept": ok, "drops": drops, "max_drop": max_drop,
            "reason": "مقبول" if ok else "تراجع يتجاوز الحد: يبقى الإصدار المستقر"}

def shadow_compare(cases, old_fn, new_fn) -> dict:
    """مقارنة ظل على بيانات اختبار فقط: لا مستمع ثانٍ ولا تنبيهات."""
    old_pairs, new_pairs, disagreements = [], [], []
    for case in cases:
        text, expected = case[0], case[1]
        ctx = case[3] if len(case) > 3 else None
        o = old_fn(text)["label"] in ("confirmed", "probable")
        n = new_fn(text, ctx)["label"] in ("confirmed", "probable")
        old_pairs.append((expected, o)); new_pairs.append((expected, n))
        if o != n:
            disagreements.append({"text": text[:120], "expected": expected,
                                  "old_alert": o, "new_alert": n, "category": case[2]})
    return {"old": metrics(old_pairs), "new": metrics(new_pairs),
            "disagreements": disagreements}

# --- 17) جودة تنبيهات: تجميع متوسط/وضع هادئ ---
def alert_route(result: dict, hour: int, quiet_hours: tuple[int, int] | None = None) -> str:
    """immediate للعالي، digest للمتوسط/المحتمل، quiet_hold في الوضع الهادئ."""
    if quiet_hours:
        start, end = quiet_hours
        in_quiet = start <= hour < end if start < end else (hour >= start or hour < end)
        if in_quiet and result.get("priority") not in ("عالية جدًا",):
            return "quiet_hold"
    if result.get("label") == "probable" or result.get("priority") == "متوسطة":
        return "digest"
    return "immediate"

def digest_text(items: list[dict]) -> str:
    lines = [f"• {i.get('service','طلب')} ({i.get('score',0)}/100) — {str(i.get('text',''))[:80]}"
             for i in items[:20]]
    return "<b>ملخص فرص متوسطة</b>\n" + ("\n".join(lines) or "لا شيء")

# --- 18) مراجعة موسعة قابلة للتراجع ---
REVIEW_VERDICTS = ("ok", "no", "ad", "wrong", "important", "unrelated",
                   "wrong_duplicate", "missed", "later")

def review_entry(uid, verdict: str, item: dict, undo_of: str | None = None) -> dict:
    assert verdict in REVIEW_VERDICTS
    return {"ts": int(time.time()), "uid": str(uid), "verdict": verdict,
            "label": item.get("label"), "service": item.get("service"),
            "text_hash": hashlib.sha1(str(item.get("text", "")).encode()).hexdigest()[:12],
            "rules": RULES_VERSION, "version": PHASE3_VERSION, "undo_of": undo_of}

# --- 20/21) احتفاظ وترحيل آمن ---
def prune_jsonl(path: Path, retention_days: int, anonymize_after_days: int | None = None) -> dict:
    """حذف الأقدم من الاحتفاظ، وإخفاء نص ما تجاوز مدة الإخفاء. يعيد أعدادًا فقط."""
    path = Path(path)
    if not path.exists():
        return {"kept": 0, "dropped": 0, "anonymized": 0}
    now, kept, dropped, anon = time.time(), [], 0, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except Exception:
            dropped += 1; continue
        age_days = (now - d.get("ts", now)) / 86400
        if age_days > retention_days:
            dropped += 1; continue
        if anonymize_after_days and age_days > anonymize_after_days and d.get("text"):
            d["text_hash"] = hashlib.sha1(str(d["text"]).encode()).hexdigest()[:12]
            d["text"] = ""; anon += 1
        kept.append(json.dumps(d, ensure_ascii=False))
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    os.replace(tmp, path)
    return {"kept": len(kept), "dropped": dropped, "anonymized": anon}

def migrate_settings(old: dict) -> dict:
    """ترحيل إعدادات مرحلة2 إلى مرحلة3 دون فقد قيم المالك، مع تحقق حدود."""
    out = {"min_score": 50, "probable_alerts": True, "dedup_hours": 48,
           "daily_report": True, "report_hour": 21,
           "uncertainty_width": 8, "context_ttl_seconds": 3600,
           "queue_max": 1000, "retention_days": 30, "quiet_hours": None,
           "digest_medium": False, "phase3_enabled": False}
    for k in ("min_score", "probable_alerts", "dedup_hours", "daily_report", "report_hour"):
        if k in (old or {}):
            out[k] = old[k]
    out["min_score"] = max(30, min(95, int(out["min_score"])))
    out["dedup_hours"] = max(1, min(168, int(out["dedup_hours"])))
    out["uncertainty_width"] = max(0, min(20, int(out["uncertainty_width"])))
    out["queue_max"] = max(10, min(10000, int(out["queue_max"])))
    return out

# --- 13) اقتراح عبارات للمراجعة فقط ---
def phrase_candidates(texts: list[str], min_count: int = 3) -> list[dict]:
    """عبارات متكررة مقترحة؛ لا تُعتمد تلقائيًا ولا تُقاس قدرتها إلا باختبار."""
    counts = Counter()
    for t in texts:
        words = t.split()
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                counts[" ".join(words[i:i + n])] += 1
    return [{"phrase": p, "count": c, "status": "بانتظار مراجعة"}
            for p, c in counts.most_common(20) if c >= min_count]
