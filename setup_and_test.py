from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"


def _read_existing_env() -> dict[str, str]:
    if not ENV_PATH.exists():
        return {}
    return {k: (v or "") for k, v in dotenv_values(ENV_PATH).items()}


def _write_env(values: dict[str, str]) -> None:
    lines = [
        "# تم إنشاؤه تلقائيًا — لا تشارك هذا الملف مع أي شخص",
        f"API_ID={values['API_ID']}",
        f"API_HASH={values['API_HASH']}",
        f"SESSION_NAME={values.get('SESSION_NAME', 'student_monitor')}",
        f"SESSION_STRING={values.get('SESSION_STRING', '')}",
        f"ALERT_TARGET={values.get('ALERT_TARGET', 'me')}",
        f"ALERT_BOT_TOKEN={values.get('ALERT_BOT_TOKEN', '')}",
        f"ALERT_BOT_CHAT_ID={values.get('ALERT_BOT_CHAT_ID', '')}",
        f"MONITOR_MODE={values.get('MONITOR_MODE', 'all')}",
        f"ALLOWED_CHAT_IDS={values.get('ALLOWED_CHAT_IDS', '')}",
        f"EXCLUDED_CHAT_IDS={values.get('EXCLUDED_CHAT_IDS', '')}",
        f"MONITOR_CHANNELS={values.get('MONITOR_CHANNELS', 'false')}",
        f"MIN_MESSAGE_LENGTH={values.get('MIN_MESSAGE_LENGTH', '10')}",
        f"DEDUP_HOURS={values.get('DEDUP_HOURS', '24')}",
        f"IGNORE_BOTS={values.get('IGNORE_BOTS', 'true')}",
        f"IGNORE_SELF={values.get('IGNORE_SELF', 'true')}",
        f"IGNORE_COMPETITOR_ADS={values.get('IGNORE_COMPETITOR_ADS', 'true')}",
        f"FILTER_STRICTNESS={values.get('FILTER_STRICTNESS', 'balanced')}",
        f"KEYWORDS_FILE={values.get('KEYWORDS_FILE', 'keywords.json')}",
        f"DB_PATH={values.get('DB_PATH', 'monitor.db')}",
        f"LOG_LEVEL={values.get('LOG_LEVEL', 'INFO')}",
        "",
    ]
    ENV_PATH.write_text("\n".join(lines), encoding="utf-8")
    os.chmod(ENV_PATH, stat.S_IRUSR | stat.S_IWUSR)


async def verify_and_send_test(bot_token: str, chat_id: str) -> tuple[bool, str, str]:
    bot_token = bot_token.strip().strip('"').strip("'")
    base = f"https://api.telegram.org/bot{bot_token}"
    async with httpx.AsyncClient(timeout=15.0) as client:
        me_resp = await client.get(f"{base}/getMe")
        if me_resp.status_code != 200 or not me_resp.json().get("ok"):
            return False, "", f"فشل التحقق من توكن البوت (HTTP {me_resp.status_code})"
        bot_username = me_resp.json()["result"].get("username", "unknown")

        # Ensure long polling works even if a webhook was previously attached
        await client.post(f"{base}/deleteWebhook", json={"drop_pending_updates": False})

        detected_chat_id = chat_id.strip().strip('"').strip("'")
        if not detected_chat_id:
            upd_resp = await client.get(f"{base}/getUpdates")
            if upd_resp.status_code == 200 and upd_resp.json().get("ok"):
                results = upd_resp.json().get("result", [])
                for item in reversed(results):
                    msg = item.get("message") or item.get("channel_post") or {}
                    chat = msg.get("chat") or {}
                    if chat.get("id") is not None:
                        detected_chat_id = str(chat["id"])
                        break

        if not detected_chat_id:
            return (
                False,
                bot_username,
                f"البوت @{bot_username} صالح! افتحه الآن واضغط Start أو أرسل رسالة واحدة ثم أعد تشغيل السكربت لاكتشاف Chat ID تلقائيًا.",
            )

        test_msg = (
            "✅ <b>تم ربط بوت التنبيهات بنجاح!</b>\n\n"
            "ستصلك هنا تنبيهات عملاء الطلاب (مشاريع، واجبات، بحوث، برمجة، عروض...) "
            "فور تشغيل مراقب الحساب."
        )
        send_resp = await client.post(
            f"{base}/sendMessage",
            json={
                "chat_id": detected_chat_id,
                "text": test_msg,
                "parse_mode": "HTML",
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {"text": "📊 الحالة والنشاط", "callback_data": "status"},
                            {"text": "📈 ملخص اليوم", "callback_data": "summary"},
                        ],
                        [{"text": "🤖 فتح القائمة الرئيسية", "callback_data": "menu"}],
                    ]
                },
            },
        )
        if send_resp.status_code == 200 and send_resp.json().get("ok"):
            return True, bot_username, detected_chat_id
        return False, bot_username, f"تعذر إرسال رسالة الاختبار إلى {detected_chat_id} (تأكد أنك ضغطت Start في البوت)."


async def main() -> None:
    existing = _read_existing_env()
    values = {
        **existing,
        "API_ID": os.getenv("API_ID", "").strip() or existing.get("API_ID", ""),
        "API_HASH": os.getenv("API_HASH", "").strip() or existing.get("API_HASH", ""),
        "ALERT_BOT_TOKEN": (
            os.getenv("ALERT_BOT_TOKEN", "").strip() or existing.get("ALERT_BOT_TOKEN", "")
        ).strip().strip('"').strip("'"),
        "ALERT_BOT_CHAT_ID": (
            os.getenv("ALERT_BOT_CHAT_ID", "").strip() or existing.get("ALERT_BOT_CHAT_ID", "")
        ).strip().strip('"').strip("'"),
    }

    missing = [k for k in ("API_ID", "API_HASH") if not values[k]]
    if missing:
        print(f"MISSING_VARS: {', '.join(missing)}")
        return

    if not values["API_ID"].isdigit():
        print("ERROR: API_ID يجب أن يكون أرقامًا فقط.")
        return

    bot_ok = False
    bot_username = ""
    info_msg = "لم يتم ضبط ALERT_BOT_TOKEN (سيتم استخدام الرسائل المحفوظة me)."

    if values["ALERT_BOT_TOKEN"]:
        bot_ok, bot_username, info_msg = await verify_and_send_test(
            values["ALERT_BOT_TOKEN"], values["ALERT_BOT_CHAT_ID"]
        )
        if bot_ok:
            values["ALERT_BOT_CHAT_ID"] = info_msg
            info_msg = f"تم التحقق من @{bot_username} وإرسال رسالة تجربة حقيقية إلى chat_id={values['ALERT_BOT_CHAT_ID']}"

    _write_env(values)
    print("ENV_SAVED: .env (chmod 600)")
    print(f"BOT_STATUS: {'OK' if bot_ok else 'ACTION_NEEDED'} | {info_msg}")


if __name__ == "__main__":
    asyncio.run(main())
