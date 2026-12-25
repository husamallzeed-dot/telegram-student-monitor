import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


class OwnerClaimTests(unittest.TestCase):
    def test_claim_hash_and_roles(self):
        h = main.phone_hash("+966500000000")
        self.assertTrue(main.owner_claim_matches("966500000000", h))
        self.assertFalse(main.owner_claim_matches("+966500000001", h))
        self.assertEqual(main.role_for("1", "1", {"2"}), "owner")
        self.assertEqual(main.role_for("2", "1", {"2"}), "deputy")
        self.assertEqual(main.role_for("3", "1", {"2"}), "client")

    def test_update_env_preserves_other_values(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            p.write_text("SECRET=keep\nALERT_BOT_CHAT_ID=old\n", encoding="utf-8")
            main.update_env_values(p, {"ALERT_BOT_CHAT_ID": "new",
                                       "DEPUTY_BOT_CHAT_IDS": "old"})
            text = p.read_text(encoding="utf-8")
            self.assertIn("SECRET=keep", text)
            self.assertIn("ALERT_BOT_CHAT_ID=new", text)
            self.assertIn("DEPUTY_BOT_CHAT_IDS=old", text)

    def test_finalize_makes_old_owner_deputy(self):
        bot = main.SimpleBot.__new__(main.SimpleBot)
        bot.owner_id = "111"
        bot.deputy_ids = {"111"}
        bot.owner_claim_hash = main.phone_hash("+966500000000")
        bot.owner_session_uid = "111"
        bot.store = {"111": {"phrases": [], "expires": 0},
                     "222": {"phrases": [], "expires": 0}}
        bot.paused = False
        bot.miniapp_url = ""
        bot.connected = 2
        bot.by_user = {"111": {1: object()}}
        bot.stats = {}
        bot.send = AsyncMock(return_value=True)
        bot.attach_client = AsyncMock()
        me = SimpleNamespace(id=222, phone="966500000000",
                             first_name="Owner", last_name="", username="owner")
        with tempfile.TemporaryDirectory() as td, \
             patch.object(main, "ROOT", Path(td)), \
             patch.object(main, "save_clients", lambda data: None):
            ok = asyncio.run(bot.finalize_owner_claim(
                "222", object(), 1, me, "+966500000000"))
            env = (Path(td) / ".env").read_text(encoding="utf-8")
        self.assertTrue(ok)
        self.assertEqual(bot.role("222"), "owner")
        self.assertEqual(bot.role("111"), "deputy")
        self.assertTrue(bot.is_admin("111"))
        self.assertEqual(bot.owner_session_uid, "111")
        self.assertEqual(bot.owner_claim_hash, "")
        self.assertIn("ALERT_BOT_CHAT_ID=222", env)
        self.assertIn("DEPUTY_BOT_CHAT_IDS=111", env)
        self.assertEqual(bot.send.await_count, 2)

    def test_finalize_rejects_wrong_phone_or_chat(self):
        bot = main.SimpleBot.__new__(main.SimpleBot)
        bot.owner_id = "111"
        bot.deputy_ids = {"111"}
        bot.owner_claim_hash = main.phone_hash("+966500000000")
        bot.owner_session_uid = "111"
        bot.store = {}
        me = SimpleNamespace(id=333, phone="966500000000",
                             first_name="", last_name="", username="")
        ok = asyncio.run(bot.finalize_owner_claim(
            "222", object(), 1, me, "+966500000000"))
        self.assertFalse(ok)
        self.assertEqual(bot.owner_id, "111")


if __name__ == "__main__":
    unittest.main()
