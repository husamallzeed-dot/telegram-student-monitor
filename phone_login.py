from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

import httpx
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)

from config import load_settings

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / ".login_state.json"


async def notify_bot(token: str, chat_id: str, text: str) -> None:
    if not (token and chat_id):
        return
    try:
        async with httpx.AsyncClient(timeout=15.0) as http:
            await http.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            )
    except Exception:
        pass


_PHONE_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_phone(raw: str) -> str:
    cleaned = raw.translate(_PHONE_DIGIT_MAP).strip()
    digits = "".join(ch for ch in cleaned if ch.isdigit() or ch == "+")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif digits and not digits.startswith("+") and len(digits) >= 10:
        digits = "+" + digits
    return digits


async def cmd_request(phone: str) -> None:
    phone = normalize_phone(phone)
    if not phone.startswith("+") or len(phone) < 9:
        print("ERROR_PHONE_INVALID | رقم الهاتف غير صحيح (تأكد من كتابة رمز الدولة مثل +967...).")
        sys.exit(1)
    settings = load_settings()
    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await client.connect()
    try:
        if await client.is_user_authorized():
            me = await client.get_me()
            print(f"ALREADY_AUTHORIZED | name={me.first_name} | id={me.id}")
            return
        sent = await client.send_code_request(phone)
        STATE_FILE.write_text(
            json.dumps({"phone": phone, "phone_code_hash": sent.phone_code_hash}),
            encoding="utf-8",
        )
        os.chmod(STATE_FILE, stat.S_IRUSR | stat.S_IWUSR)
        print("CODE_SENT | تم إرسال كود التحقق إلى تطبيق تليجرام.")
    except PhoneNumberInvalidError:
        print("ERROR_PHONE_INVALID | رقم الهاتف غير صحيح (تأكد من كتابة رمز الدولة مثل +967...).")
        sys.exit(1)
    except FloodWaitError as exc:
        print(f"ERROR_FLOOD | يجب الانتظار {exc.seconds} ثانية قبل إعادة المحاولة.")
        sys.exit(1)
    finally:
        await client.disconnect()


async def cmd_verify(code: str) -> None:
    if not STATE_FILE.exists():
        print("ERROR_NO_STATE | لا يوجد طلب كود نشط. أرسل رقم هاتفك أولًا.")
        sys.exit(1)

    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    phone = state["phone"]
    phone_code_hash = state["phone_code_hash"]
    # Strip spaces/dashes in case the user separated digits
    clean_code = "".join(ch for ch in code if ch.isdigit())

    settings = load_settings()
    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await client.connect()
    try:
        user = await client.sign_in(
            phone=phone,
            code=clean_code,
            phone_code_hash=phone_code_hash,
        )
        STATE_FILE.unlink(missing_ok=True)
        name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
        print(f"LOGIN_SUCCESS | name={name} | username={user.username or '-'} | id={user.id}")
        await notify_bot(
            settings.alert_bot_token,
            settings.alert_bot_chat_id,
            (
                f"✅ <b>تم ربط حسابك ({name}) بنجاح!</b>\n\n"
                "جارٍ تشغيل مراقب المجموعات الآن — ستصلك هنا أي رسالة عميل طالب مطابقة."
            ),
        )
    except SessionPasswordNeededError:
        STATE_FILE.unlink(missing_ok=True)
        print("NEEDS_2FA | الحساب محمي بكلمة مرور التحقق بخطوتين (2FA).")
        sys.exit(2)
    except PhoneCodeInvalidError:
        print("ERROR_CODE_INVALID | كود التحقق غير صحيح. تأكد من الرقم وأعد المحاولة.")
        sys.exit(1)
    except PhoneCodeExpiredError:
        STATE_FILE.unlink(missing_ok=True)
        print("ERROR_CODE_EXPIRED | انتهت صلاحية الكود. أعد طلب كود جديد.")
        sys.exit(1)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python phone_login.py <request|verify> [value]")
        sys.exit(1)
    action = sys.argv[1].lower()
    if action == "request":
        val = (sys.argv[2] if len(sys.argv) > 2 else os.getenv("TELEGRAM_PHONE", "")).strip()
        asyncio.run(cmd_request(val))
    elif action == "verify":
        val = (sys.argv[2] if len(sys.argv) > 2 else os.getenv("TELEGRAM_CODE", "")).strip()
        asyncio.run(cmd_verify(val))
    else:
        print("Unknown action:", action)
        sys.exit(1)
