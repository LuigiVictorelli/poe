import json
import subprocess
import unittest
from unittest.mock import patch

from chat import ask_codex, compare_item


class ChatTest(unittest.TestCase):
    @patch("subprocess.run")
    def test_non_item_stays_local(self, run):
        with self.assertRaises(ValueError):
            compare_item("build.xml", "private notes")
        run.assert_not_called()

    @patch("shutil.which", return_value="codex.exe")
    @patch("subprocess.run")
    def test_no_api_login_fallback(self, run, which):
        run.return_value = subprocess.CompletedProcess([], 0, b"", b"Logged in using an API key")
        with self.assertRaises(ValueError):
            ask_codex([{"question": "Why?"}])
        run.assert_called_once()

    @patch.dict("os.environ", OPENAI_API_KEY="unused", CODEX_API_KEY="unused", T3_THREAD_ID="unused")
    @patch("shutil.which", return_value="codex.exe")
    @patch("subprocess.run")
    def test_question_uses_only_chatgpt_login_and_recent_context(self, run, which):
        history = [{"comparison": {"item": "Havoc Strap"}}, {"question": "Why?", "answer": "Life."},
                   {"question": "How much?"}]
        event = {"type": "item.completed", "item": {"type": "agent_message", "text": "36 life."}}
        run.side_effect = [
            subprocess.CompletedProcess([], 0, b"", b"Logged in using ChatGPT"),
            subprocess.CompletedProcess([], 0, json.dumps(event).encode(), b""),
        ]
        self.assertEqual(ask_codex(history), "36 life.")
        for call in run.call_args_list:
            self.assertFalse({"OPENAI_API_KEY", "CODEX_API_KEY", "T3_THREAD_ID"} & call.kwargs["env"].keys())
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("-m") + 1], "gpt-6.3-astra")
        self.assertIn("model_reasoning_effort=medium", args)
        self.assertIn("--ephemeral", args)
        self.assertIn("read-only", args)
        self.assertIn(json.dumps(history).encode(), run.call_args.kwargs["input"])
