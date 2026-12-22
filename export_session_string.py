from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

from config import load_settings


async def main() -> None:
    settings = load_settings()
    session_file = Path(f"{settings.session_name}.session")
    if not session_file.exists():
        print(f"لم يتم العثور على ملف الجلسة {session_file}. سجّل الدخول أولًا عبر python main.py")
        return

    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            print("ملف الجلسة غير مسجّل الدخول بعد.")
            return
        session_str = StringSession.save(client.session)
        out_path = Path("session_string.txt")
        out_path.write_text(session_str + "\n", encoding="utf-8")
        os.chmod(out_path, stat.S_IRUSR | stat.S_IWUSR)
        print(
            f"✅ تم حفظ SESSION_STRING في {out_path} بصلاحيات محمية (chmod 600).\n"
            "لا تشارك هذا الملف مع أي شخص! انسخ محتواه فقط إلى متغير البيئة SESSION_STRING في Railway/Render ثم احذف الملف."
        )
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
