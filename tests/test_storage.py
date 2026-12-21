import tempfile
import unittest
from pathlib import Path

from app.agents import BUILTIN_AGENTS
from app.storage import Storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "test.sqlite3")
        self.storage = Storage(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seed_agents_is_idempotent(self):
        self.storage.seed_agents(BUILTIN_AGENTS)
        self.storage.seed_agents(BUILTIN_AGENTS)
        ids = {agent["agent_id"] for agent in self.storage.list_agents()}
        self.assertEqual(ids, {"assistant", "support", "content", "moderation", "analytics"})

    def test_pending_agent_requires_explicit_approval(self):
        self.storage.seed_agents(BUILTIN_AGENTS)
        self.storage.save_pending({
            "name": "Помощник доставки",
            "description": "Отвечает на вопросы о доставке.",
            "system_prompt": "Ты консультант по доставке.",
        })
        ids_before = {agent["agent_id"] for agent in self.storage.list_agents()}
        self.assertNotIn("помощник_доставки", ids_before)

        approved = self.storage.approve_latest()
        self.assertIsNotNone(approved)
        self.assertIn("agent_id", approved)
        ids_after = {agent["agent_id"] for agent in self.storage.list_agents()}
        self.assertIn(approved["agent_id"], ids_after)
        self.assertIsNone(self.storage.latest_pending())

    def test_cancel_pending_agent(self):
        self.storage.save_pending({
            "name": "Черновик",
            "description": "Тестовый агент.",
            "system_prompt": "Ты тестовый агент.",
        })
        self.assertTrue(self.storage.cancel_latest())
        self.assertIsNone(self.storage.latest_pending())
        self.assertFalse(self.storage.cancel_latest())

    def test_message_history_is_scoped_to_user(self):
        self.storage.add_message(101, "user", "Привет")
        self.storage.add_message(101, "assistant", "Здравствуйте")
        self.storage.add_message(202, "user", "Другой пользователь")
        history = self.storage.history(101)
        self.assertEqual([item["content"] for item in history], ["Привет", "Здравствуйте"])


if __name__ == "__main__":
    unittest.main()
