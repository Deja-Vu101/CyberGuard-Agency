import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
import ollama_client as ai


def reply(data):
    return io.BytesIO(json.dumps({"done": True, "model": ai.MODEL,
                                  "response": json.dumps(data)}).encode())


@patch("ollama_client.urllib.request.build_opener")
class OllamaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name)

    def test_handoffs(self, opener):
        request = opener.return_value.open
        request.side_effect = [reply(x) for x in [
            {"status": "ok"},
            {"id": "CG-000001"}, {"text": "Bank email [EMAIL]"},
            {"topic": "bank", "category": "security", "urgency": "high", "reason": "Link"},
            {"article": "bank", "relevance": "Bank link"},
            {"draft": "Check the bank app."}, {"status": "draft approved", "review": "Matches"},
            {"interpretation": "One open ticket"}, {"brief": "Review the open ticket"}]]
        stats = main.run(self.output, mode="ollama", limit=1)
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["brief"], "Review the open ticket")
        self.assertEqual(request.call_count, 9)
        prompts = []
        for call in request.call_args_list:
            req = call.args[0]
            self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/generate")
            self.assertEqual(call.kwargs["timeout"], 180)
            body = json.loads(req.data)
            self.assertEqual(body["model"], "qwen3:8b")
            self.assertFalse(body["think"] or body["stream"])
            self.assertEqual(body["options"]["temperature"], 0.1)
            prompts.append(body["prompt"])
        self.assertEqual(prompts.pop(0), "{}")
        self.assertNotIn("nova@", "".join(prompts[2:]))
        self.assertIn("Check the bank app.", prompts[5])
        self.assertIn("One open ticket", prompts[7])
        self.assertIn("Matches", prompts[7])

    def test_failure_no_fallback(self, opener):
        opener.return_value.open.side_effect = [reply({"status": "ok"}), reply({"id": "wrong"}), TimeoutError(), TimeoutError()]
        with patch("ollama_client.time.sleep"):
            stats = main.run(self.output, mode="ollama", limit=1)
        self.output /= stats["diagnostics"]
        self.assertFalse(stats["all_seven_complete"])
        self.assertNotIn("brief", stats)
        ticket = main.read(self.output / "processed_tickets.json")["tickets"][0]
        self.assertNotIn("draft", ticket)
        self.assertEqual(ticket["status"], "blocked")
        self.assertIn("TimeoutError", (self.output / "activity_log.csv").read_text())

    def test_privacy_and_structure(self, opener):
        for bad in [{"text": "user@example.invalid"}, {"text": ""}, {"unexpected": True}]:
            opener.return_value.open.return_value = reply(bad)
            with self.assertRaises(ai.InvalidResponse):
                ai.generate("role", "task", {}, {"text": None})
