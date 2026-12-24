import unittest
from pathlib import Path

from notifier import build_alert_markup

ROOT = Path(__file__).resolve().parents[1]


class SpeedTests(unittest.TestCase):
    def test_contact_button_is_top_priority(self):
        m = build_alert_markup(alert_id=1, chat_id=-1, message_link="https://t.me/g/1",
                               sender_username="salem", sender_id=9)
        texts = [b["text"] for b in m["inline_keyboard"][0]]
        assert texts == ["فتح الرسالة", "مراسلة العميل"]
        assert m["inline_keyboard"][0][1]["url"] == "https://t.me/salem"
        flat = [b["text"] for r in m["inline_keyboard"] for b in r]
        assert "رد جاهز" in flat


    def test_contact_by_id_without_username(self):
        m = build_alert_markup(alert_id=1, chat_id=-1, message_link=None,
                               sender_username=None, sender_id=42)
        assert m["inline_keyboard"][0][0]["url"] == "tg://user?id=42"


    def test_fast_reconnect_and_watchdog(self):
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        assert "retry_delay=1" in main
        assert "asyncio.sleep(3 if any_down else 10)" in main
        assert "delay = min(30, 2 *" in main
        assert "last_alert_latency_ms" in main

if __name__ == "__main__":
    unittest.main()
