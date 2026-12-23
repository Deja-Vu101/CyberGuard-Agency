import csv
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import main
import workflow


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def tickets(self):
        return main.read(self.out / "processed_tickets.json")["tickets"]

    def test_batch(self):
        stats = main.run(self.out)
        self.assertEqual(stats, main.read(self.out / "statistics.json"))
        self.assertTrue(stats["all_seven_complete"])
        self.assertEqual(stats["total"], 10)
        self.assertEqual(stats["status"], {"draft approved": 9, "needs clarification": 1})
        self.assertEqual(stats["urgency"], {"high": 3, "medium": 3, "low": 4})
        self.assertEqual(len(stats["unresolved"]), 10)
        tickets = self.tickets()
        self.assertEqual([t["topic"] for t in tickets],
                         "bank access attachment shopping reset notice unknown bank attachment notice".split())
        self.assertEqual(len({t["id"] for t in tickets}), 10)
        with (self.out / "activity_log.csv").open(newline="", encoding="utf-8") as f:
            header, *rows = csv.reader(f)
        self.assertEqual(header, ["Timestamp", "Agent Name", "Task Performed", "Output Status"])
        self.assertEqual(len(rows), 62)
        self.assertEqual({row[1] for row in rows}, set(main.configuration()[1]))
        for timestamp, agent, task, status in rows:
            self.assertIsNotNone(datetime.fromisoformat(timestamp).tzinfo)
            self.assertEqual(status, "completed")
        self.assertIn(main.MODE, (self.out / "daily_report.txt").read_text(encoding="utf-8"))
        for path in self.out.iterdir():
            for value in ("nova@", "555-0143", "CGF12345", '"raw":'):
                self.assertNotIn(value, path.read_text(encoding="utf-8"))

    def test_missing_article(self):
        kb = main.read("knowledge-base/approved/guidance.json")
        del kb["bank"]
        stats = main.run(self.out, kb=kb)
        self.assertFalse(stats["all_seven_complete"])
        self.assertEqual(stats["status"]["blocked"], 2)
        self.out /= stats["diagnostics"]
        self.assertEqual(self.tickets()[0]["tasks"]["social-media-employee"], "skipped")

    def test_reject_unmarked_input(self):
        stats = main.run(self.out, [{"subject": "private", "body": "private"}])
        self.out /= stats["diagnostics"]
        self.assertFalse(stats["all_seven_complete"])
        self.assertNotIn("private", json.dumps(self.tickets()))

    def test_manager_detects_missing_draft(self):
        main.run(self.out)
        tickets = self.tickets()
        del tickets[0]["draft"]
        result = workflow.manage(tickets, workflow.analyze(tickets))
        self.assertIn("CG-000001 social-media-employee missing output", result["issues"])

    def test_analyst_failure(self):
        with patch("main.analyze", side_effect=ValueError):
            stats = main.run(self.out)
        self.assertFalse(stats["all_seven_complete"])
        self.assertEqual(stats["total"], 10)

    def test_inconsistent_draft(self):
        with self.assertRaises(ValueError):
            workflow.review(dict(article="bank", topic="bank", draft="Unsupported"), 1,
                            {"bank": "Check independently."})
