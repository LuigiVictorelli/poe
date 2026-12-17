import json
import subprocess
import unittest
from unittest.mock import Mock, patch

from tradeoff import explain, request_for


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        profile = {"skill": "private name", "character": {"class": "private class"},
                   "delivery": ["attack"], "damage": ["cold"], "defences": ["es"],
                   "limits": {"elemental": "cap"}, "focus": "damage", "mana": None, "life": None}
        self.verdict = {"id": "c7/r1", "grade": "downgrade", "reason_id": "cold", "stage": "maps",
                        "warnings": ["private warning"], "craft": None, "facts": [
                            {"id": "cold", "unit": "%", "before": 75, "after": -10, "target": 75,
                             "text": "Cold resistance falls."},
                            {"id": "damage", "unit": "DPS", "before": 123, "after": 145,
                             "text": "Damage increases.", "source": "private path"},
                            {"id": "private name", "unit": "private detail", "after": "private", "text": "private"}]}
        self.request = request_for(self.verdict, profile)
        self.reply = {"v": 1, "id": "c7/r1", "secondary": "damage", "action": "check_resists"}

    @patch("tradeoff.ask_codex")
    def test_only_numeric_evidence_and_local_sentences(self, ask):
        self.assertNotIn("private", json.dumps(self.request))
        ask.return_value = json.dumps(self.reply)
        result = explain(self.request, self.verdict, Mock())
        self.assertIn("Damage increases.", result)
        self.assertIn("resist", result)
        self.assertEqual(self.verdict["grade"], "downgrade")

    @patch("tradeoff.ask_codex")
    def test_wrong_slot_duplicates_new_numbers_and_invented_actions_are_ignored(self, ask):
        for invalid in ({"id": "c8/r2"}, {"secondary": "cold"}, {"secondary": "fiction"},
                        {"v": True}, {"number": 2}, {"action": "inspect_craft"}, {"action": []}):
            ask.return_value = json.dumps(self.reply | invalid)
            self.assertIsNone(explain(self.request, self.verdict, Mock()))
        ask.return_value = '{"v":1,' + json.dumps(self.reply)[1:]
        self.assertIsNone(explain(self.request, self.verdict, Mock()))

    def test_offline_without_key_login_or_after_timeout_keeps_local_grade(self):
        before = json.dumps(self.verdict)
        for failure in (FileNotFoundError(), ValueError(), subprocess.TimeoutExpired("codex", 90)):
            with patch("tradeoff.ask_codex", side_effect=failure) as ask:
                self.assertIsNone(explain(self.request, self.verdict, Mock()))
                ask.assert_called_once()
                self.assertEqual(json.dumps(self.verdict), before)
