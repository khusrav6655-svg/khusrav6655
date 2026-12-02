import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os
import re
import unittest

from fake_servers import FakeAnthropic, FakeTelegram
from helpers import cleanup, fresh_env

H = {"X-Requested-With": "fetch"}


class BotBase(unittest.TestCase):
    def setUp(self):
        self.tgs, self.ai = FakeTelegram(), FakeAnthropic()
        self.dir = fresh_env(self.tgs.url)
        os.environ["ANTHROPIC_API_BASE"] = self.ai.url
        os.environ["ANTHROPIC_API_KEY"] = "sk-test"
        import app as appmod, bot, db, manage, ai
        db.init_db(); manage.make_admin("owner", "strongpass1"); manage.seed_demo()
        ai.reset_state()
        self.bot, self.db, self.app = bot, db, appmod.create_app()
        self.c = self.app.test_client()

    def tearDown(self):
        self.tgs.stop(); self.ai.stop(); os.environ.pop("ANTHROPIC_API_KEY", None); cleanup(self.dir)

    def feed(self):
        for u in list(self.tgs.updates):
            self.bot.handle_update(u)
        self.tgs.updates.clear()

    def last(self, chat):
        s = self.tgs.sent(chat)
        return s[-1]["text"] if s else ""


class TestStartAndPairing(BotBase):
    def test_registration_link_points_to_website(self):
        self.tgs.push(555, "/start oldlink"); self.feed()
        self.assertIn("на сайте", self.last(555))
        self.assertIn("почте", self.last(555))
        self.tgs.push(555, contact={"phone_number": "+992926012002", "user_id": 555}); self.feed()  # контакт больше ничего не делает
        self.assertEqual(self.db.connect().execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)

    def test_owner_pairing_is_one_time(self):
        con = self.db.connect(); import services as sv
        t = sv.owner_pair_create(con)
        self.tgs.push(42, "/start owner_" + t); self.feed()
        self.assertIn("Готово", self.last(42))
        self.assertEqual(sv.settings(con)["owner_chat_id"], "42")
        self.tgs.push(43, "/start owner_" + t); self.feed()  # одноразовая
        self.assertIn("устарела", self.last(43))


class TestAssistant(BotBase):
    def test_ai_answers_and_places_order_and_notifies_owner(self):
        import services as sv
        con = self.db.connect(); sv.set_settings(con, {"owner_chat_id": "42"}) if hasattr(sv, "set_settings") else None
        pid = con.execute("SELECT id FROM products WHERE stock>5 LIMIT 1").fetchone()["id"]
        self.ai.script = [
            {"content": [{"type": "tool_use", "id": "t1", "name": "place_order", "input": {"name": "Али", "phone": "+992926012002", "items": [{"product_id": pid, "qty": 2}]}}], "stop_reason": "tool_use"},
            {"content": [{"type": "text", "text": "Заказ оформлен!"}], "stop_reason": "end_turn"}]
        self.tgs.push(555, "Хочу заказать 2 штуки"); self.feed()
        self.assertEqual(self.last(555), "Заказ оформлен!")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM orders WHERE source='telegram'").fetchone()[0], 1)
        self.assertTrue(any("№" in m["text"] or "Заказ" in m["text"] for m in self.tgs.sent(42)))
        body = self.ai.requests[0]["body"]
        self.assertEqual(self.ai.requests[0]["headers"].get("x-api-key"), "sk-test")
        self.assertTrue(body["tools"])

    def test_fallback_without_key_uses_catalog(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self.tgs.push(555, "автомат"); self.feed()
        self.assertIn("Автомат", self.last(555))
        self.assertEqual(len(self.ai.requests), 0)

    def test_ai_outage_falls_back(self):
        os.environ["ANTHROPIC_API_BASE"] = "http://127.0.0.1:1"
        self.tgs.push(555, "кабель"); self.feed()
        self.assertIn("Кабель", self.last(555))

    def test_orders_command_and_group_chat_ignored(self):
        self.tgs.push(555, "/orders"); self.feed()
        self.assertIn("привязали Telegram", self.last(555))
        n = len(self.tgs.sent())
        self.bot.handle_update({"update_id": 1, "message": {"chat": {"id": -5, "type": "group"}, "from": {"id": 1}, "text": "привет"}})
        self.assertEqual(len(self.tgs.sent()), n)


if __name__ == "__main__":
    unittest.main()
