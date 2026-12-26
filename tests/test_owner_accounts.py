"""المالك الرسمي يضيف حسابات حتى 5 كغيره (إصلاح استثناء official)."""
import asyncio, copy, os, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main

OWNER, DEPUTY = "111000111", "222000222"

class FakeClient:
    async def connect(self): pass
    async def is_user_authorized(self): return False
    async def send_code_request(self, phone):
        class S: phone_code_hash = "fake"
        return S()
    async def disconnect(self): pass

def make_bot():
    bot = object.__new__(main.SimpleBot)
    bot.owner_id = OWNER; bot.deputy_ids = {DEPUTY}; bot.owner_claim_hash = ""
    bot.owner_session_uid = DEPUTY; bot.flow = {}; bot.by_user = {}; bot.clients = []
    bot.paused = False; bot.connected = 2
    far = int(time.time()) + 3650 * 86400
    bot.store = {OWNER: {"phrases": ["جملة"], "expires": far, "accounts": [
                    {"slot": 1, "label": "owner", "phone_masked": "+966•••0000",
                     "phone_hash": main.phone_hash("+966500000002"), "tg_id": OWNER}]},
                 DEPUTY: {"phrases": ["جملة"], "expires": far}}
    bot.sent = []
    async def send(text, markup=None, chat_id=None): bot.sent.append((text, markup))
    async def answer(cid, text=""): pass
    bot.send = send; bot.answer_callback = answer
    bot.make_client = lambda path: FakeClient()
    return bot

def cb(data, uid=OWNER):
    return {"callback_query": {"id": "1", "data": data,
            "from": {"id": int(uid), "first_name": "x"},
            "message": {"message_id": 1, "chat": {"id": int(uid)}}}}

class OwnerAccounts(unittest.TestCase):
    def test_owner_can_add_second_account(self):
        bot = make_bot()
        async def run():
            await bot.handle_update(cb("account"))
            self.assertIn("1 من 5", bot.sent[-1][0])
            await bot.handle_update(cb("link"))
            self.assertEqual(bot.flow[OWNER]["slot"], 2)
            await bot.handle_update({"message": {"text": "+966500000001",
                "from": {"id": int(OWNER)}, "chat": {"id": int(OWNER)}, "message_id": 2}})
            self.assertEqual(bot.flow[OWNER]["step"], "code")
        asyncio.run(run())

    def test_duplicate_and_limit(self):
        bot = make_bot()
        async def run():
            await bot.handle_update(cb("link"))
            await bot.handle_update({"message": {"text": "+966500000002",
                "from": {"id": int(OWNER)}, "chat": {"id": int(OWNER)}, "message_id": 2}})
            self.assertIn("مربوط عندك من قبل", bot.sent[-1][0])
            rec = bot.rec(OWNER)
            for slot in range(2, 6):
                main.add_account_record(rec, slot, f"+96650000000{slot}", f"900{slot}")
            await bot.handle_update(cb("link"))
            self.assertIn("للحد الأقصى", bot.sent[-1][0])
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
