from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
import qrcode
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from config import load_settings

ARTIFACT_QR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/72b88cab-4bdb-49a8-960e-b2bf3564ce7d/telegram_qr.png"
)


def save_qr_png(url: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = qrcode.make(url, box_size=10, border=4)
    img.save(path)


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


async def main() -> None:
    settings = load_settings()
    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await client.connect()

    try:
        if await client.is_user_authorized():
            me = await client.get_me()
            print(f"ALREADY_AUTHORIZED | name={me.first_name} | id={me.id}", flush=True)
            return

        qr = await client.qr_login()
        save_qr_png(qr.url, ARTIFACT_QR)
        print(f"QR_READY | path={ARTIFACT_QR} | expires={qr.expires}", flush=True)

        # Keep QR fresh for up to ~3 minutes (6 x 30s)
        for attempt in range(6):
            try:
                user = await qr.wait(timeout=30)
                if user is not None:
                    name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
                    print(f"LOGIN_SUCCESS | name={name} | username={user.username or '-'} | id={user.id}", flush=True)
                    await notify_bot(
                        settings.alert_bot_token,
                        settings.alert_bot_chat_id,
                        (
                            f"✅ <b>تم ربط حسابك ({name}) بنجاح!</b>\n\n"
                            "البوت يعمل الآن ويراقب المجموعات لالتقاط عملاء الطلاب وإرسال التنبيهات إليك هنا."
                        ),
                    )
                    return
            except SessionPasswordNeededError:
                print("NEEDS_2FA | تم تفعيل التحقق بخطوتين (2FA) على حسابك.", flush=True)
                await notify_bot(
                    settings.alert_bot_token,
                    settings.alert_bot_chat_id,
                    "⚠️ تم مسح رمز QR بنجاح، لكن حسابك محمي بكلمة مرور التحقق بخطوتين (2FA). لتأمين حسابك، يُنصح بتشغيل تسجيل الدخول محليًا أو على سيرفرك بالأمر: <code>.venv/bin/python main.py</code>",
                )
                sys.exit(2)
            except asyncio.TimeoutError:
                if attempt < 5:
                    await qr.recreate()
                    save_qr_png(qr.url, ARTIFACT_QR)
                    print(f"QR_REFRESHED | attempt={attempt + 2} | expires={qr.expires}", flush=True)
                else:
                    print("QR_EXPIRED | انتهت مهلة المسح. أعد الطلب لتوليد كود جديد.", flush=True)
                    sys.exit(3)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
