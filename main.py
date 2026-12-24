"""بوت مراقبة المجموعات: مالك + عملاء باشتراك يدوي، جمل مخصصة، تنبيه فوري."""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "simple_state.json"
CLIENTS_FILE = ROOT / "clients.json"
STATUS_FILE = ROOT / "logs" / "status.json"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("simple-bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

# تصنيف الخدمات بصيغة normalize(): ى→ي، ة→ه، إ/أ/آ→ا
_SERVICE_CATS = {
 "واجبات": r"واجب|واجبات|هومورك|اسايمنت|اساينمنت|حل اسئله|اسئله الماده|حل التمارين",
 "مشاريع": r"مشروع|مشاريع|بروجكت|مشروع تخرج|مشروع ماده|مشروع جماعي|مشروع فردي",
 "تكاليف": r"تكليف|تكاليف|نشاط|انشطه|مهمه|مهام الماده|اساينمنت",
 "أبحاث وتقارير": r"بحث|ابحاث|تقرير|تقارير|ورقه بحثيه|دراسه حاله|مقال|خطه بحث|مشروع بحثي",
 "برزنتيشن": r"برزنتيشن|برزنتشن|عرض تقديمي|عروض تقديمي|سلايدات|بوربوينت|عرض الماده",
 "أعذار طبية": r"عذر طبي|سكاليف|عذر صحتي|صحتي|باركود|مرافق مريض|عذر مرافق|اجازه مرضيه|عذر ورقي|عذر غياب",
 "بلاك بورد": r"بلاك بورد|بلاكبورد|منصه الجامعه|واجب المنصه|مناقشات المنصه|اعمال المنصه|مهام المنصه|يرفع علي المنصه|ترفع علي المنصه|رفع علي المنصه|المنصه التعليميه|منصه الجامعه",
 "منتديات ومناقشات": r"منتديات|المنتديات|منتدي|المنتدي|مناقشات|المناقشات|مشاركات المنصه|يشارك بالمنتدي|تشارك بالمنتدي|يرد علي المناقشات|ترد علي المناقشات|نشاط المنتدي|حل المنتديات|يحل منتديات|تحل منتديات|منتديات الماده|منتديات المواد",
 "شرح وتلخيص": r"شرح|يشرح|تشرح|تلخيص|يلخص|تلخص|ملخص|ملخصات|تبسيط|مراجعه الماده|مذاكره|دروس الماده",
 "ماجستير ودراسات عليا": r"رساله ماجستير|الرساله|رسالتي|ماجستير|دكتوراه|دراسات عليا|خطه بحث|اطروحه|تحليل احصائي|spss|مناقشه رساله|بحث ماجستير|اسئله المناقشه|عرض المناقشه|تدقيق لغوي|تنسيق الرساله|دراسات اجنبيه|الدراسات الاجنبيه|ترجمه الدراسات|يترجم الدراسات|تترجم الدراسات",
 "اختبارات وكويزات": r"كويز|كويزات|اختبار قصير|اختبارات|فاينل|ميد|ميدتيرم|يختبر عني|يدخل الاختبار|حل اختبار",
 "حضور محاضرات": r"حضور محاضره|حضور محاضرات|يحضر عني|تحضر عني|غياب محاضره|يثبت حضوري|تحضير محاضره|يحضر بدالي",
 "مسك ترم ودبلوم": r"يمسك الترم|تمسك الترم|مسك الترم|يمسك لي الترم|تمسك لي الترم|ترم كامل|فصل كامل|مواد الترم|يمسك المواد|تمسك المواد|يمسك لي المواد|تمسك لي المواد|يمسك الماده|يدخل عني المنصه|تدخل عني المنصه|يدخل المنصه عني|يتابع المنصه|تتابع المنصه|منصه التدريب|محاضرات مسجله|يسجل حضوري|يثبت حضوري|تثبت حضوري|يخلص مواد الترم|متابعه الحضور|يدخل عني الاختبار الالكتروني|اختبار الكتروني|كلاس|كلاسات|محاضره مباشره|واجبات اسبوعيه|انشطه اسبوعيه|مهام اسبوعيه|يتابع لي المواد|تتابع لي المواد|يخلص لي المواد|تخلص لي المواد",
 "بحث تخرج وتدريب": r"بحث تخرج|مشروع تخرج|تقرير ميداني|تدريب ميداني|تقرير تدريب|ملف انجاز|ملف الانجاز|خطه بحث تخرج|مناقشه مشروع|عرض مشروع التخرج",
 "رسالة ودراسات عليا متقدمة": r"اطار نظري|الاطار النظري|دراسات سابقه|الدراسات السابقه|منهجيه|ادوات الدراسه|استبانه|الاستبانه|تحكيم|تحليل النتائج|فصل النتائج|مناقشه النتائج|نشر بحث|مجله علميه|ملخص رساله|ترجمه دراسات|فصول الرساله|كتابه الفصل|تعديلات المشرف|ملاحظات المشرف",
 "خدمات جامعية": r"سيره ذاتيه|cv|ترجمه|بوستر|تصميم|برمجه|تنسيق|تدقيق|اعاده صياغه|نسبه اقتباس|تيرنتين|كشف اقتباس|رفع واجب|تسليم واجب|يرفع التكليف|يسلم التكليف|حل مسائل|اسئله مراجعه|بنك اسئله|مناقشات بلاك بورد|يدخل عني|تدخل عني|يخلص لي|تخلص لي|يتابع لي|تحليل بيانات|تفريغ مقابلات",
}
_SERVICES = "|".join(_SERVICE_CATS.values())

# بنك جمل طلب مباشرة متداولة، مكتوبة كما يقولها الطلاب والطالبات (صيغة normalize)
_STAGE_PHRASES = [
 # دبلوم: واجبات، منتديات، حضور، منصة، مسك ترم
 "ابي احد يحل واجبات", "ابي احد يحل منتديات", "ابي احد يحل المنتديات",
 "ابي احد يحضر عني", "ابي احد يمسك الترم", "ابي احد يمسك لي الترم",
 "ابي احد يتابع المنصه", "ابي احد يدخل عني المنصه", "ابي احد يثبت حضوري",
 "ابي احد يخلص الكويزات", "ابي احد يحل الكويزات", "ابي احد يسوي الانشطه",
 "ابي احد يرفع الواجب", "ابي احد يرفع الانشطه", "ابي احد يشارك بالمنتدى",
 "ابي احد يرد على المناقشات", "بنات مين تحل منتديات", "بنات مين تحل الواجبات",
 "بنات مين تحضر عني", "بنات مين تمسك لي الترم", "شباب مين يحل الواجبات",
 "شباب مين يحضر عني", "تكفون ابي احد يحل واجباتي", "ابي وحده تحل منتدياتي",
 "ابي وحده تمسك لي المواد", "ابي احد يخلص لي المواد", "ابي احد يتابع لي المواد",
 "ابي احد يدخل عني الكلاس", "ابي احد يحضر المحاضرات عني", "ابي احد يسجل حضوري",
 "محتاجه احد يحل منتديات", "محتاج احد يمسك المواد", "ابي احد يخلص مهام المنصه",
 # بكالوريوس: مشاريع، تكاليف، بحث تخرج، تدريب، برزنتيشن، سكاليف
 "ابي احد يسوي مشاريع", "ابي احد يسوي مشروع", "ابي احد يسوي تكاليف",
 "ابي احد يسوي سكاليف", "ابي احد يطلع سكاليف", "ابي احد يسوي بحث تخرج",
 "ابي احد يكتب تقرير التدريب", "ابي احد يسوي ملف الانجاز", "ابي احد يسوي برزنتيشن",
 "ابي احد يرفع التكليف", "ابي احد يشرح الماده", "ابي احد يلخص المحاضرات",
 "ابي احد يحل مسائل", "ابي احد يبرمج مشروع", "ابي احد يصمم بوستر",
 "ابي احد يسوي سيره ذاتيه", "ابي احد يترجم بحث", "ابي احد ينسق البحث",
 "بنات مين تسوي مشروع", "بنات مين تكتب بحث", "شباب مين يسوي مشروع تخرج",
 "تكفون ابي احد يسوي لي مشروع", "محتاجه احد يكتب تقرير ميداني",
 "ابي احد يجهز عرض المشروع", "ابي احد يحضر عني محاضره", "ابي احد يختبر عني",
 "ابي احد يحل اختبار", "ابي احد يجهز اسئله مراجعه", "ابي احد يسوي دراسه حاله",
 # ماجستير: رسالة، خطة، إطار نظري، استبانة، تحليل، تدقيق، مناقشة
 "ابي احد يكتب رساله ماجستير", "ابي احد يسوي خطه بحث", "ابي احد يكتب الاطار النظري",
 "ابي احد يجمع الدراسات السابقه", "ابي احد يحلل الاستبانه", "ابي احد يحلل البيانات",
 "ابي احد يسوي تحليل احصائي", "ابي احد يترجم الدراسات", "ابي احد يدقق الرساله",
 "ابي احد ينسق الرساله", "ابي احد يقلل نسبه الاقتباس", "ابي احد يعيد صياغه البحث",
 "ابي احد يعدل فصول الرساله", "ابي احد يجهز اسئله المناقشه", "ابي احد يسوي عرض المناقشه",
 "ابي احد يكتب منهجيه البحث", "ابي احد يحكم ادوات الدراسه", "ابي احد يفسر النتائج",
 "بنات مين تكتب رساله", "شباب مين يحلل استبانه", "دلوني على احد يكتب رساله",
 "محتاجه احد يراجع الرساله", "محتاج احد ينشر بحث", "ابي احد يكتب ملخص الرساله",
 "تكفون ابي احد يعدل على ملاحظات المشرف", "ابي احد يفرغ المقابلات",
]
_PHRASE_RE = re.compile("|".join(re.escape(p.replace("ى", "ي").replace("ة", "ه")) for p in _STAGE_PHRASES))
# نية الطلب باللهجة السعودية، طلابًا وطالبات، مباشرة وغير مباشرة
_REQUEST = (
 r"ابي|ابغي|ابغا|ابغى|ابغاه|ابغاها|احتاج|محتاج|محتاجه|يلزمني|ودي|ابي احد|ابغى احد|ابي حد|"
 r"مين|من يعرف|احد يعرف|حد يعرف|تعرفون|تعرفوا|تعرفين|بنات احد|شباب احد|بنات مين|شباب مين|"
 r"وين القي|وين القى|دلوني|دليني|علموني|تكفون|تكفين|فزعتكم|فزعتك|ضروري|مستعجل|مستعجله|"
 r"يسوي|يسوون|تسوي|يحل|يحلون|تحل|يكتب|تكتب|يشرح|تشرح|يلخص|تلخص|ينجز|تنجز|يجهز|تجهز|"
 r"يخلص|تخلص|يمسك|تمسك|يدخل|تدخل|يختبر|يرفع|يسلم|يعدل|يراجع|يدقق|ينسق|يترجم|يصمم|يبرمج|"
 r"يطلع|تطلع|يحضر|تحضر|يساعدني|تساعدني|ساعدوني|انقذوني|مساعده|جاهز|كم سعره|بكم|"
 r"احد يقدر|حد يقدر|يقدر احد|فيه احد|في احد|عندكم احد|تعرفون احد|تعرفوا احد|ممكن احد|"
 r"يا شباب|يا بنات|لو سمحتوا|متوهقه|متوهق|مضغوطه|مضغوط|ورطانه|ورطان|اليوم ضروري|بكره التسليم|"
 r"يخلص لي|تخلص لي|يتابع لي|تتابع لي|يدخل عني|تدخل عني|يسجل لي|يثبت لي|يحلل|تحلل|يصيغ|تصيغ|"
 r"يكمل لي|تكمل لي|يعدل لي|تعدل لي|يراجع لي|تراجع لي|من يسوي|من تحل|من يحل|مين يسوي|مين تحل|مين يحل|"
 r"اللي تعرف|اللي يعرف|احد جرب|بنات اللي|شباب اللي|عندي تسليم|تسليمي بكره|تسليمي اليوم|ما لحقت|ما قدرت اخلص|"
 r"يشارك|تشارك|يرد على|ترد على|وحده|شخص يسوي|شخص يحل|شخص يكتب|احد يخلص|احد يتابع|احد يمسك"
)
_SERVICE_RE = re.compile(_SERVICES)
_REQUEST_RE = re.compile(_REQUEST)
_AD_RE = re.compile(
 r"(خصم|عرض خاص|عروض|ارخص الاسعار|اسعار منافسه|باسعار|للتواصل|تواصل واتساب|تواصلوا|واتساب|wa\.me|"
 r"chat\.whatsapp|خدماتنا|نقدم لكم|نوفر|نقدم|نسوي لكم|نحل لكم|نكتب لكم|نجهز لكم|لطلب الخدمه|"
 r"متوفر|متاح|يوجد لدينا|اعرف احد|اعرف شخص|اعرف وحده|عندي احد|عندي رقم|عندي شخص|"
 r"جوده عاليه|تسليم سريع|ضمان|خبره|فريق|مكتب|مركز|مؤسسه|احترافي|للطلب|راسلني|كلمني خاص|"
 r"تواصل خاص|على الخاص)")
_AD_ACTIONS = re.compile(r"يحل|يسوي|يكتب|يجهز|ينجز|يشرح|يلخص|يحضر|يطلع|ينسق|يترجم|يصمم|يمسك|تحل|تسوي|تكتب")
_REJECT_RE = re.compile(
 r"(قناه|قناة|تنصحوني|تنصحون|انصحوني|رايكم|انزل ماده|انزل مواد|كيف اسجل|طريقه التسجيل|"
 r"كانو طالبين|اول موضوع|قصتي|انا اسوي|نسوي لكم|نحل لكم|متاح حل|اقدم خدمه|انا اقدم|"
 r"مواعيد|جدول المحاضرات|متى الاختبار|وين القاعه|رابط القروب|قروب الماده)")
_LINK_ONLY_RE = re.compile(r"^\s*(https?://|t\.me/|@)\S+\s*$")
_OFFER_RE = re.compile(r"^(انا|احنا|نحن) (اسوي|نحل|نكتب|نقدم|نساعد)")

def normalize(text: str) -> str:
    text = re.sub(r"[\u064b-\u0652\u0640]", "", text or "")
    return (text.replace("إ", "ا").replace("أ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي").lower())

def classify(text: str) -> str:
    t = normalize(text)
    for name, pat in _SERVICE_CATS.items():
        if re.search(pat, t):
            return name
    return "طلب جامعي"

def is_advertisement(t: str) -> bool:
    """إعلان منافس: خدمات متعددة بصيغة عرض، أو علامات تواصل/تسويق."""
    cats = sum(1 for pat in _SERVICE_CATS.values() if re.search(pat, t))
    actions = len(_AD_ACTIONS.findall(t))
    if _AD_RE.search(t):
        return True
    need = bool(re.search(r"ابي|ابغى|ابغا|احتاج|محتاج|محتاجه", t))
    if cats >= 3 and not need:  # سرد ثلاث خدمات فأكثر = إعلان، لا طلب طالب
        return True
    if cats >= 2 and actions >= 3 and not need:
        return True
    if "@" in t and cats >= 2:
        return True
    return False

def is_request(text: str) -> bool:
    t = normalize(text).strip()
    if len(t.split()) < 3 or _LINK_ONLY_RE.match(t) or is_advertisement(t) or _REJECT_RE.search(t) or _OFFER_RE.search(t):
        return False
    return bool(_PHRASE_RE.search(t) or (_SERVICE_RE.search(t) and _REQUEST_RE.search(t)))

def load_clients() -> dict:
    try: return json.loads(CLIENTS_FILE.read_text(encoding="utf-8"))
    except Exception: return {}

def save_clients(data: dict) -> None:
    CLIENTS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

def phrase_match(text: str, phrases: list) -> bool:
    t = normalize(text); tt = set(t.split())
    if len(tt) < 3: return False
    for ph in phrases or []:
        n = normalize(ph); pt = set(n.split())
        if len(pt) >= 3 and (n in t or len(tt & pt) / max(len(pt),1) >= 0.6):
            return True
    return False

def is_active(rec: dict) -> bool:
    return bool(rec and rec.get("expires",0) > time.time())

def load_paused() -> bool:
    try:
        return bool(json.loads(STATE_FILE.read_text(encoding="utf-8")).get("paused"))
    except Exception:
        return False


def save_paused(paused: bool) -> None:
    STATE_FILE.write_text(json.dumps({"paused": paused}), encoding="utf-8")


def write_status(connected: int, total: int, paused: bool) -> None:
    try:
        STATUS_FILE.parent.mkdir(exist_ok=True)
        STATUS_FILE.write_text(json.dumps({
            "time": int(time.time()), "connected": connected,
            "total": total, "paused": paused}), encoding="utf-8")
    except Exception:
        pass


def menu_markup(paused: bool) -> dict:
    toggle = "تشغيل المراقبة" if paused else "إيقاف المراقبة"
    return {"inline_keyboard": [
        [{"text": "الحالة", "callback_data": "status"},
         {"text": toggle, "callback_data": "toggle"}],
        [{"text": "إضافة جملة", "callback_data": "addphrase"},
         {"text": "جملي", "callback_data": "myphrases"}],
        [{"text": "العملاء", "callback_data": "clients"},
         {"text": "ربط حسابي", "callback_data": "link"}],
        [{"text": "تجربة تنبيه", "callback_data": "test"}]]}

def client_menu(rec: dict) -> dict:
    if not is_active(rec):
        return {"inline_keyboard": [[{"text": "طلب تفعيل الاشتراك", "callback_data": "reqact"}]]}
    mute = "إلغاء الكتم" if rec.get("muted_until",0) > time.time() else "كتم ساعة"
    return {"inline_keyboard": [
        [{"text": "الحالة", "callback_data": "status"},
         {"text": "ربط حسابي", "callback_data": "link"}],
        [{"text": "إضافة جملة", "callback_data": "addphrase"},
         {"text": "جملي", "callback_data": "myphrases"}],
        [{"text": mute, "callback_data": "mute"},
         {"text": "تجربة تنبيه", "callback_data": "test"}]]}


def status_text(connected: int, total: int, paused: bool) -> str:
    state = "متوقفة" if paused else "تعمل"
    return (f"<b>📡 مراقبة المجموعات</b>\n"
            f"الحالة: {state}\n"
            f"الحسابات المتصلة: {connected} من {total}\n"
            f"التنبيه: عند وصول طلب كامل فقط")


class SimpleBot:
    def __init__(self) -> None:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        self.api_id = int(os.getenv("API_ID", "0") or 0)
        self.api_hash = os.getenv("API_HASH", "").strip()
        self.bot_token = os.getenv("ALERT_BOT_TOKEN", "").strip()
        self.owner_id = os.getenv("ALERT_BOT_CHAT_ID", "").strip() or None
        self.paused = load_paused()
        self.clients: list = []
        self.by_user: dict[str, object] = {}
        self.store: dict = load_clients()
        self.flow: dict[str, dict] = {}
        self.connected = 0
        self._seen: set[tuple[int, int]] = set()
        self._http = None

    async def send(self, text: str, markup: dict | None = None, chat_id=None) -> bool:
        target = chat_id or self.owner_id
        if not self.bot_token or not target:
            log.warning("لا يوجد بوت تنبيهات/مالك بعد")
            return False
        payload = {"chat_id": target, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if markup:
            payload["reply_markup"] = markup
        for attempt in range(3):
            try:
                r = await self._http.post(
                    f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                    json=payload, timeout=20)
                if r.status_code == 200:
                    return True
            except Exception as exc:
                log.warning("فشل إرسال (محاولة %s): %s", attempt + 1, type(exc).__name__)
            await asyncio.sleep(2 * (attempt + 1))
        return False

    async def answer_callback(self, callback_id: str) -> None:
        try:
            await self._http.post(
                f"https://api.telegram.org/bot{self.bot_token}/answerCallbackQuery",
                json={"callback_query_id": callback_id}, timeout=15)
        except Exception:
            pass

    async def poll_bot(self) -> None:
        offset, delay = 0, 2
        while True:
            try:
                r = await self._http.get(
                    f"https://api.telegram.org/bot{self.bot_token}/getUpdates",
                    params={"offset": offset, "timeout": 25}, timeout=35)
                if r.status_code != 200:
                    log.warning("getUpdates HTTP %s", r.status_code)
                    await asyncio.sleep(delay); delay=min(delay*2,30); continue
                delay = 2
                for upd in r.json().get("result", []):
                    offset = upd["update_id"] + 1
                    await self.handle_update(upd)
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    def rec(self, uid: str) -> dict:
        return self.store.setdefault(uid, {"phrases": [], "expires": 0})

    def phrases_for(self, uid: str) -> list:
        return self.rec(uid).get("phrases", [])

    async def handle_update(self, upd: dict) -> None:
        msg = upd.get("message") or {}
        cb = upd.get("callback_query") or {}
        frm = msg.get("from") or cb.get("from") or {}
        uid = str(frm.get("id", ""))
        chat_id = str((msg.get("chat") or (cb.get("message") or {}).get("chat") or {}).get("id", ""))
        if not uid or chat_id != uid:
            return
        is_owner = self.owner_id and uid == str(self.owner_id)
        rec = self.rec(uid)
        if frm.get("first_name"):
            rec["name"] = frm["first_name"]
        text = (msg.get("text") or "").strip()
        # خطوات إدخال: جملة / هاتف / رمز / كلمة تحقق
        if text and uid in self.flow:
            await self.handle_flow(uid, text, msg, is_owner)
            return
        if cb:
            await self.answer_callback(cb.get("id", ""))
            data = cb.get("data", "")
            if is_owner and data.startswith(("act:", "rej:")):
                cid = data.split(":", 1)[1]
                if data.startswith("act:"):
                    r = self.rec(cid)
                    r["expires"] = int(time.time()) + 30 * 86400
                    r["reminded"] = []
                    save_clients(self.store)
                    await self.send("<b>تم تفعيل اشتراكك 30 يومًا</b>\nاضغط «ربط حسابي» لبدء المراقبة.",
                                    client_menu(r), chat_id=cid)
                    await self.send(f"تم تفعيل العميل {cid} لمدة 30 يومًا.", menu_markup(self.paused))
                else:
                    await self.send("تم رفض طلب التفعيل.", client_menu(self.rec(cid)), chat_id=cid)
                return
            if data == "reqact" and not is_owner:
                name = html.escape(rec.get("name", "عميل"))
                await self.send("وصل طلبك، بانتظار تفعيل المالك.", client_menu(rec), chat_id=uid)
                await self.send(f"<b>طلب تفعيل جديد</b>\n{name} ({uid})",
                                {"inline_keyboard": [[
                                    {"text": "تفعيل 30 يوم", "callback_data": f"act:{uid}"},
                                    {"text": "رفض", "callback_data": f"rej:{uid}"}]]})
                return
            if data == "clients" and is_owner:
                lines = []
                for cid, r in self.store.items():
                    if cid == str(self.owner_id):
                        continue
                    left = max(0, int((r.get("expires", 0) - time.time()) // 86400))
                    lines.append(f"{html.escape(r.get('name','عميل'))} ({cid}): {'مفعّل، باقي '+str(left)+' يوم' if is_active(r) else 'غير مفعّل'}")
                await self.send("<b>العملاء</b>\n" + ("\n".join(lines) or "لا عملاء بعد."),
                                menu_markup(self.paused))
                return
            if data == "addphrase" and (is_owner or is_active(rec)):
                self.flow[uid] = {"step": "phrase"}
                await self.send("اكتب جملة طلب كاملة، مثال: ابغى أحد يسوي لي بحث تخرج",
                                chat_id=uid)
                return
            if data == "myphrases":
                ph = self.phrases_for(uid)
                await self.send("<b>جملي</b>\n" + ("\n".join("• " + html.escape(x) for x in ph) or "لا جمل بعد."),
                                menu_markup(self.paused) if is_owner else client_menu(rec), chat_id=uid)
                return
            if data == "link" and (is_owner or is_active(rec)):
                self.flow[uid] = {"step": "phone"}
                await self.send("اكتب رقم هاتف حسابك بصيغة دولية، مثال: +9665xxxxxxxx", chat_id=uid)
                return
            if data == "mute" and is_active(rec):
                rec["muted_until"] = 0 if rec.get("muted_until", 0) > time.time() else int(time.time()) + 3600
                save_clients(self.store)
                await self.send("تم الكتم ساعة." if rec["muted_until"] else "تم إلغاء الكتم.",
                                client_menu(rec), chat_id=uid)
                return
            if data == "toggle" and is_owner:
                self.paused = not self.paused
                save_paused(self.paused)
                write_status(self.connected, len(self.clients), self.paused)
            if data == "test" and (is_owner or is_active(rec)):
                await self.send("<b>تنبيه تجريبي</b>\nالبوت يرسل التنبيهات بشكل صحيح.",
                                menu_markup(self.paused) if is_owner else client_menu(rec), chat_id=uid)
                return
            # الحالة
            if is_owner:
                await self.send(status_text(self.connected, len(self.clients), self.paused),
                                menu_markup(self.paused))
            else:
                await self.send(self.client_status(uid), client_menu(rec), chat_id=uid)
        elif text in ("/start", "/menu", "القائمة"):
            if is_owner:
                await self.send(status_text(self.connected, len(self.clients), self.paused),
                                menu_markup(self.paused))
            else:
                await self.send(self.client_status(uid), client_menu(rec), chat_id=uid)

    def client_status(self, uid: str) -> str:
        rec = self.rec(uid)
        if not is_active(rec):
            return "<b>مراقبة المجموعات</b>\nاشتراكك غير مفعّل بعد. اضغط «طلب تفعيل الاشتراك»."
        left = max(0, int((rec["expires"] - time.time()) // 86400))
        linked = "مربوط" if uid in self.by_user else "غير مربوط"
        today = rec.get("alerts", 0) if rec.get("day") == time.strftime("%F") else 0
        return (f"<b>مراقبة المجموعات</b>\nالاشتراك: مفعّل، باقي {left} يوم\n"
                f"حسابك: {linked}\nتنبيهات اليوم: {today}")

    async def handle_flow(self, uid: str, text: str, msg: dict, is_owner: bool) -> None:
        flow = self.flow[uid]
        rec = self.rec(uid)
        menu = menu_markup(self.paused) if is_owner else client_menu(rec)
        if flow["step"] == "phrase":
            if len(text.split()) < 3:
                await self.send("اكتب جملة كاملة من 3 كلمات على الأقل.", chat_id=uid); return
            rec.setdefault("phrases", []).append(text[:200])
            save_clients(self.store); self.flow.pop(uid, None)
            await self.send("تمت إضافة الجملة ✅", menu, chat_id=uid); return
        if flow["step"] == "phone":
            phone = re.sub(r"[^+0-9]", "", text)
            if len(phone) < 9:
                await self.send("الرقم غير صحيح، اكتبه بصيغة دولية.", chat_id=uid); return
            try:
                client = self.make_client((ROOT / f"{os.getenv('SESSION_NAME','student_monitor')}.session") if is_owner else (ROOT / "accounts" / f"client_{uid}.session"))
                await asyncio.wait_for(client.connect(), timeout=45)
                sent = await client.send_code_request(phone)
                flow.update(step="code", phone=phone, hash=sent.phone_code_hash, client=client)
                await self.send("وصلك رمز في Telegram، اكتبه هنا.", chat_id=uid)
            except Exception as exc:
                self.flow.pop(uid, None)
                await self.send(f"تعذّر إرسال الرمز ({type(exc).__name__}). جرّب «ربط حسابي» من جديد.",
                                client_menu(rec), chat_id=uid)
            return
        if flow["step"] in ("code", "password"):
            client = flow["client"]
            try:
                if flow["step"] == "code":
                    await client.sign_in(flow["phone"], text.replace(" ", ""),
                                         phone_code_hash=flow["hash"])
                else:
                    await self.delete_msg(uid, msg.get("message_id"))
                    await client.sign_in(password=text)
            except Exception as exc:
                if type(exc).__name__ == "SessionPasswordNeededError":
                    flow["step"] = "password"
                    await self.send("حسابك فيه تحقق بخطوتين. اكتب كلمة المرور هنا وستُحذف رسالتك فورًا.",
                                    chat_id=uid); return
                self.flow.pop(uid, None)
                await self.send(f"لم يكتمل الربط ({type(exc).__name__}). جرّب من جديد.",
                                client_menu(rec), chat_id=uid); return
            self.flow.pop(uid, None)
            await self.attach_client(uid, client)
            await self.send("<b>تم ربط حسابك ✅</b>\nالمراقبة تعمل الآن على مجموعاتك.",
                            client_menu(rec), chat_id=uid)

    async def delete_msg(self, chat_id: str, message_id) -> None:
        try:
            await self._http.post(f"https://api.telegram.org/bot{self.bot_token}/deleteMessage",
                                  json={"chat_id": chat_id, "message_id": message_id}, timeout=15)
        except Exception:
            pass

    def session_paths(self) -> list[Path]:
        paths: list[Path] = []
        primary = ROOT / f"{os.getenv('SESSION_NAME', 'student_monitor')}.session"
        if primary.exists():
            paths.append(primary)
        accounts = ROOT / "accounts"
        if accounts.is_dir():
            paths += [x for x in sorted(accounts.glob("*.session"))
                      if not x.name.startswith("client_")]
        seen, out = set(), []
        for p in paths:
            if p.resolve() not in seen:
                seen.add(p.resolve())
                out.append(p)
        return out

    def make_client(self, path: Path):
        from telethon import TelegramClient
        path.parent.mkdir(exist_ok=True)
        proxy = None
        proxy_url = os.getenv("https_proxy") or os.getenv("HTTPS_PROXY")
        if proxy_url:
            from urllib.parse import unquote, urlparse
            u = urlparse(proxy_url)
            if u.hostname and u.port:
                proxy = ("http", u.hostname, u.port, True,
                         unquote(u.username or ""), unquote(u.password or ""))
        return TelegramClient(str(path.with_suffix("")), self.api_id, self.api_hash,
                              auto_reconnect=True, connection_retries=5,
                              retry_delay=3, timeout=20, proxy=proxy)

    async def attach_client(self, uid: str, client) -> None:
        from telethon import events
        old = self.by_user.get(uid)
        if old is not None and old is not client:
            try: await old.disconnect()
            except Exception: pass
        self.by_user[uid] = client
        if client not in self.clients:
            self.clients.append(client)
        client.add_event_handler(
            lambda e, u=uid: self.on_message(e, u), events.NewMessage(incoming=True))
        asyncio.create_task(client.run_until_disconnected())
        self.connected = len(self.by_user)
        write_status(self.connected, max(len(self.by_user),1), self.paused)

    async def _connect_one(self, path: Path, uid: str | None = None):
        client = self.make_client(path)
        try:
            await asyncio.wait_for(client.connect(), timeout=45)
            if not await client.is_user_authorized():
                log.warning("جلسة غير مفعّلة، تخطيتها: %s", path.name)
                await client.disconnect()
                return None
            me = await client.get_me()
            if not self.owner_id:
                self.owner_id = str(me.id)
            log.info("حساب متصل: %s", path.name)
            return client
        except Exception as exc:
            log.warning("تعذّر اتصال %s: %s", path.name, type(exc).__name__)
            try:
                await client.disconnect()
            except Exception:
                pass
            return None

    async def connect_accounts(self) -> None:
        owner_paths = self.session_paths()
        jobs = [(str(self.owner_id or "owner"), owner_paths[0])] if owner_paths else []
        for uid, rec in self.store.items():
            if uid != str(self.owner_id) and is_active(rec):
                path = ROOT / "accounts" / f"client_{uid}.session"
                if path.exists():
                    jobs.append((uid, path))
        async def one(uid, path):
            client = await self._connect_one(path, uid)
            if client is not None:
                real_uid = str(self.owner_id) if uid == "owner" else uid
                await self.attach_client(real_uid, client)
            return client
        await asyncio.gather(*(one(u, p) for u, p in jobs))
        self.connected = len(self.by_user)
        write_status(self.connected, max(len(jobs), 1), self.paused)

    async def on_message(self, event, uid: str | None = None) -> None:
        uid = uid or str(self.owner_id)
        rec = self.rec(uid)
        if uid != str(self.owner_id) and (not is_active(rec) or rec.get('muted_until',0) > time.time()):
            return
        if (uid == str(self.owner_id) and self.paused) or not (event.is_group or event.is_channel):
            return
        text = event.raw_text or ""
        if not (is_request(text) or phrase_match(text, self.phrases_for(uid))):
            return
        key = (uid, event.chat_id, event.id)
        if key in self._seen:
            return
        self._seen.add(key)
        if len(self._seen) > 5000:
            self._seen.clear()
        # من الذاكرة المؤقتة فقط: لا ننتظر الشبكة قبل التنبيه
        chat = getattr(event, "chat", None)
        sender = getattr(event, "sender", None)
        group = html.escape(getattr(chat, "title", "") or "مجموعة")
        name = html.escape(" ".join(filter(None, [
            getattr(sender, "first_name", ""), getattr(sender, "last_name", "")])) or "طالب")
        username = getattr(sender, "username", None)
        who = f"{name} (@{username})" if username else name
        link = ""
        cid = str(event.chat_id)
        if cid.startswith("-100"):
            link = f'\n\n<a href="https://t.me/c/{cid[4:]}/{event.id}">فتح الرسالة</a>'
        alert = (f"<b>🔔 طلب جديد — {classify(text)}</b>\n"
                 f"👥 المجموعة: {group}\n"
                 f"👤 المرسل: {who}\n\n"
                 f"{html.escape(text[:800])}{link}")
        day = time.strftime("%F")
        if rec.get("day") != day:
            rec["day"], rec["alerts"] = day, 0
        rec["alerts"] = rec.get("alerts", 0) + 1
        save_clients(self.store)
        markup = {"inline_keyboard": [[
            {"text": "نسخ الطلب", "copy_text": {"text": text[:256]}}]]}
        # لا نعطّل استقبال الرسائل التالية بانتظار الإرسال
        asyncio.create_task(self.send(alert, markup, chat_id=uid))

    async def retry_accounts(self) -> None:
        while True:
            await asyncio.sleep(60)
            if str(self.owner_id) not in self.by_user:
                await self.connect_accounts()

    async def watchdog(self) -> None:
        while True:
            await asyncio.sleep(15)  # heartbeat متكرر
            async def revive(client) -> int:
                try:
                    if not client.is_connected():
                        await asyncio.wait_for(client.connect(), timeout=30)
                    return 1 if client.is_connected() else 0
                except Exception:
                    return 0
            alive = sum(await asyncio.gather(*(revive(c) for c in self.clients)))
            self.connected = alive
            write_status(alive, max(len(self.by_user),1), self.paused)
            await self.check_subscriptions()

    async def check_subscriptions(self) -> None:
        changed = False
        for uid, rec in list(self.store.items()):
            if uid == str(self.owner_id) or not rec.get("expires"):
                continue
            left = rec["expires"] - time.time()
            reminded = rec.setdefault("reminded", [])
            for days in (3, 1):
                if 0 < left <= days * 86400 and days not in reminded:
                    reminded.append(days); changed = True
                    await self.send(f"تنبيه: اشتراكك ينتهي بعد {days} يوم تقريبًا.",
                                    client_menu(rec), chat_id=uid)
            if left <= 0 and uid in self.by_user:
                client = self.by_user.pop(uid)
                if client in self.clients:
                    self.clients.remove(client)
                try: await client.disconnect()
                except Exception: pass
                await self.send("انتهى اشتراكك وتوقفت المراقبة. جدّد من المالك للمتابعة.",
                                client_menu(rec), chat_id=uid)
        if changed:
            save_clients(self.store)

    async def run(self) -> None:
        import httpx
        if not self.api_id or not self.api_hash or not self.bot_token:
            raise SystemExit("ناقص API_ID أو API_HASH أو ALERT_BOT_TOKEN في .env")
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
        self._http = httpx.AsyncClient(trust_env=True)
        try:
            await self._http.post(
                f"https://api.telegram.org/bot{self.bot_token}/setMyCommands",
                json={"commands": [{"command": "start", "description": "القائمة الرئيسية"}]},
                timeout=15)
        except Exception:
            pass
        await self.connect_accounts()
        log.info("البوت يعمل: %s حساب", self.connected)
        await asyncio.gather(self.poll_bot(), self.watchdog(), self.retry_accounts())


def selftest() -> int:
    assert is_request("احد يسوي مشاريع")
    assert is_request("بنات أحد تعرف أحد يحل واجب محاسبة؟")
    assert is_request("وين ألقى سكاليف باركود؟")
    assert is_request("ابغى مشروع جاهز")
    assert is_request("ابغى عذر طبي صحتي كم سعره")
    assert is_request("تكفون مين يحل واجبات؟")
    assert not is_request("ابغى قناة ملخصات قون")
    assert not is_request("تنصحوني انزل المواد ولا لا مين يكتب اسئلة الفاينل")
    for ok in ["بنات تكفون مين تحل لي واجب الاحصاء ضروري","شباب احد يعرف شخص يسوي تكاليف بلاك بورد؟",
               "ابغا احد يشرح لي الماده ويلخصها قبل الفاينل","محتاجه عذر طبي بباركود من صحتي",
               "فيه احد يكتب رساله ماجستير؟","دلوني على احد يسوي برزنتيشن جاهز",
               "ودي احد يحضر عني محاضره بكره","تعرفون احد ينجز بحث تخرج مستعجل"]:
        assert is_request(ok), ok
    for no in ["سلام عليكم كيف الحال","وين قاعه محاضره بكره يا شباب","متى الاختبار النهائي للماده؟",
               "انا اسوي مشاريع للطلاب باسعار حلوه","رايكم انزل ماده الذكاء الاصطناعي ولا لا",
               "مشروع","ابغى قناه ملخصات الماده"]:
        assert not is_request(no), no
    assert classify("ابغى عذر طبي صحتي") == "أعذار طبية"
    assert not is_request("خصم كبير على حل الواجبات تواصل واتساب")
    assert not is_request("https://t.me/example")
    assert "الحالة" in status_text(2, 2, False)
    assert menu_markup(False)["inline_keyboard"][0][1]["text"] == "إيقاف المراقبة"
    assert menu_markup(True)["inline_keyboard"][3][0]["callback_data"] == "test"
    assert phrase_match("ابغى أحد يسوي لي بحث تخرج ضروري", ["ابغى أحد يسوي لي بحث تخرج"])
    assert not phrase_match("سلام عليكم كيف الحال اليوم", ["ابغى أحد يسوي لي بحث تخرج"])
    assert is_active({"expires": time.time() + 100})
    assert not is_active({"expires": time.time() - 100})
    assert client_menu({"expires": 0})["inline_keyboard"][0][0]["callback_data"] == "reqact"
    assert client_menu({"expires": time.time()+9999})["inline_keyboard"][0][1]["callback_data"] == "link"
    print("selftest ok")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    asyncio.run(SimpleBot().run())
