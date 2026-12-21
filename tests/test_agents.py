import unittest

from app.agents import _extract_json_object


class AgentParsingTests(unittest.TestCase):
    def test_plain_json(self):
        value = _extract_json_object('{"name":"Python","description":"Code","system_prompt":"You help."}')
        self.assertEqual(value["name"], "Python")

    def test_markdown_fenced_json(self):
        value = _extract_json_object(' ```json\n{"name":"Python","description":"Code","system_prompt":"You help."}\n``` ')
        self.assertEqual(value["description"], "Code")

    def test_json_after_short_preamble(self):
        value = _extract_json_object('Here is the proposal:\n{"name":"Python","description":"Code","system_prompt":"You help."}')
        self.assertEqual(value["system_prompt"], "You help.")

    def test_missing_json_raises(self):
        with self.assertRaises(ValueError):
            _extract_json_object("No JSON here")


if __name__ == "__main__":
    unittest.main()
