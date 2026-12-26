"""التقاط الفائت بعد أي توقف: نقاط تفتيش دائمة لكل حساب/مجموعة.

عند عودة الاتصال يُمسح كل ما بعد آخر رسالة عولجت في كل مجموعة مؤهلة،
دون حد زمني، ويُرتَّب زمنيًا ويُمنع تكراره، ثم يُرسل دفعة متتابعة.
غياب هذه الوحدة لا يكسر البوت (يرجع لالتقاط تيليجرام المدمج).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

OUTBOX_CAP = 5000          # صندوق صادر دائم: لا حذف بعد أيام، سقف أمان كبير فقط
BATCH_PACE_SECONDS = 0.34  # إيقاع آمن داخل حدود تيليجرام (~3/ثانية لنفس المحادثة)


class Checkpoints:
    """آخر معرّف رسالة عولجت لكل (حساب، مجموعة)، محفوظ على القرص."""

    def __init__(self, path):
        self.path = Path(path)
        self.data: dict[str, dict[str, int]] = {}
        self._dirty = 0
        self._last_save = 0.0
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for acc, chats in raw.items():
                    if isinstance(chats, dict):
                        self.data[str(acc)] = {
                            str(c): int(m) for c, m in chats.items()
                            if str(m).lstrip("-").isdigit()}
        except Exception:
            self.data = {}

    def get(self, account, chat_id):
        return self.data.get(str(account), {}).get(str(chat_id))

    def advance(self, account, chat_id, msg_id) -> bool:
        """تقديم النقطة للأمام فقط؛ True إن تغيّرت."""
        try:
            msg_id = int(msg_id)
        except Exception:
            return False
        chats = self.data.setdefault(str(account), {})
        if msg_id <= int(chats.get(str(chat_id), 0)):
            return False
        chats[str(chat_id)] = msg_id
        self._dirty += 1
        return True

    def save(self, force: bool = False) -> None:
        """حفظ ذري مُخفَّف: كل 10 ثوانٍ أو 50 تغييرًا، وإجباريًا عند الطلب.

        فقدان آخر ثوانٍ عند انهيار لا يُفقد رسائل: إعادة المسح تلتقطها
        وسجل المعالجة/منع التكرار يمنع إعادة التنبيه."""
        if not self._dirty:
            return
        now = time.time()
        if not force and self._dirty < 50 and now - self._last_save < 10:
            return
        try:
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.path)
            self._dirty = 0
            self._last_save = now
        except Exception:
            pass


def scan_plan(dialogs, checkpoints: Checkpoints, account):
    """خطة مسح الفائت من قائمة الحوارات.

    dialogs: عناصر فيها chat_id/top_id/unread/eligible.
    يرجع (to_fetch, baseline): ما يُجلب فعلًا، ونقاط بداية للمجموعات
    الجديدة بلا غير مقروء (لا نغرق بتنبيهات من تاريخ قديم قبل التثبيت).
    مجموعة جديدة فيها غير مقروء: تُجلب رسائلها غير المقروءة كلها.
    """
    to_fetch, baseline = [], {}
    # حساب جديد تمامًا: خط أساس لكل المجموعات حتى لا نغرق بتنبيهات
    # غير مقروء قديم من قبل التثبيت؛ الفائت القريب يلتقطه catch_up
    account_known = bool(checkpoints.data.get(str(account)))
    for d in dialogs or []:
        if not d.get("eligible"):
            continue
        chat_id, top_id = d.get("chat_id"), int(d.get("top_id") or 0)
        if chat_id is None or top_id <= 0:
            continue
        cp = checkpoints.get(account, chat_id)
        if cp is None:
            unread = int(d.get("unread") or 0)
            if unread > 0 and account_known:
                to_fetch.append({"chat_id": chat_id, "min_id": 0,
                                 "limit": unread, "top_id": top_id})
            else:
                baseline[chat_id] = top_id
        elif cp < top_id:
            to_fetch.append({"chat_id": chat_id, "min_id": cp,
                             "limit": None, "top_id": top_id})
    return to_fetch, baseline


def order_candidates(items):
    """ترتيب زمني + منع تكرار (مجموعة، رسالة) عبر الحسابين.

    items: عناصر فيها chat_id/msg_id/ts؛ يُحتفظ بأول ظهور."""
    seen, out = set(), []
    for it in items or []:
        key = (str(it.get("chat_id")), int(it.get("msg_id") or 0))
        if key in seen or key[1] <= 0:
            continue
        seen.add(key)
        out.append(it)
    out.sort(key=lambda x: (float(x.get("ts") or 0),
                            str(x.get("chat_id")), int(x.get("msg_id") or 0)))
    return out


def retry_after_seconds(status, payload, default: float = 0.0) -> float:
    """مدة FloodWait/429 من رد Bot API؛ 0 إن لم تكن حدًّا."""
    if int(status or 0) != 429:
        return default
    try:
        wait = float(((payload or {}).get("parameters") or {})
                     .get("retry_after") or 0)
    except Exception:
        wait = 0.0
    return max(1.0, min(wait or 5.0, 300.0))


def missed_banner(ts, rich: bool = False) -> str:
    """علامة «فائتة» بوقتها الأصلي الكامل."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts or time.time())))
    if rich:
        return f"<p>📥 <b>فائتة أثناء التوقف</b> · وقتها الأصلي {when}</p>"
    return f"📥 <b>فائتة أثناء التوقف</b> · وقتها الأصلي {when}\n"


def outbox_trim(items, cap: int = OUTBOX_CAP):
    """لا انتهاء زمني لصندوق الصادر؛ يُقصّ الأقدم فقط فوق سقف أمان كبير."""
    items = list(items or [])
    return items[-cap:] if len(items) > cap else items
