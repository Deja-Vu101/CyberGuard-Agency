import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import google_sheets
import main
import ollama_client as ai
from test_ollama import reply


def server_error(body=b"server error"):
    return HTTPError(ai.URL, 500, "Internal error", {}, io.BytesIO(body))


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.request = self.enterContext(patch("ollama_client.urllib.request.build_opener")).return_value.open
        self.sleep = self.enterContext(patch("ollama_client.time.sleep"))
        self.sheet = self.enterContext(patch("google_sheets.open_spreadsheet"))
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_cuda_preflight_preserves_previous_files(self):
        main.run(self.out, limit=1)
        before = {p: p.read_bytes() for p in self.out.iterdir()}
        self.request.side_effect = server_error(b'{"error":"CUDA error: out of memory hidden-data"}')
        with patch("main.export_log") as sync:
            stats = main.run(self.out, mode="ollama", sync_sheets=True)
            sync.assert_not_called()
        self.assertEqual(stats["exit_code"], 17)
        self.assertEqual(stats["total"], 0)
        self.assertEqual(self.request.call_count, 1)
        self.sleep.assert_not_called()
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        report = (self.out / stats["diagnostics"] / "daily_report.txt").read_text()
        self.assertIn("CUDA", report)
        self.assertNotIn("hidden-data", report)

    def test_one_retry_recovers(self):
        self.request.side_effect = [server_error(), reply({"status": "ok"})]
        ai.preflight()
        self.sleep.assert_called_once_with(2)
        self.assertEqual(self.request.call_count, 2)
        self.assertIn(b'"num_predict": 32', self.request.call_args.args[0].data)

    def test_outages_stop_after_two_requests(self):
        for code, error in [(18, server_error), (19, lambda: URLError("refused")), (20, TimeoutError)]:
            with self.subTest(code=code):
                self.request.reset_mock()
                self.request.side_effect = [error(), error()]
                stats = main.run(self.out, mode="ollama", sync_sheets=True)
                self.assertEqual(stats["exit_code"], code)
                self.assertEqual(self.request.call_count, 2)
                self.sheet.assert_not_called()

    def test_mid_batch_abort_no_raw_or_later_sync(self):
        self.request.side_effect = [reply({"status": "ok"}), reply({"id": "CG-000001"}),
                                    server_error(b"CUDA_ERROR_OUT_OF_MEMORY")]
        stats = main.run(self.out, mode="ollama", sync_sheets=True)
        self.assertEqual(self.request.call_count, 3)
        folder = self.out / stats["diagnostics"]
        self.assertNotIn("nova@", (folder / "processed_tickets.json").read_text())
        self.assertFalse((self.out / "activity_log.csv").exists())
        self.assertEqual(google_sheets.export_log(folder / "activity_log.csv", dry_run=False), 1)
        self.sheet.assert_not_called()

    def test_failed_checks_and_changed_csv_block_sync(self):
        with patch("main.analyze", side_effect=ValueError):
            stats = main.run(self.out, limit=1, sync_sheets=True)
        self.assertEqual(stats["exit_code"], 15)
        self.sheet.assert_not_called()
        main.run(self.out, limit=1)
        path = self.out / "activity_log.csv"
        with path.open("a", encoding="utf-8") as file:
            file.write("date,agent,extra,completed\n")
        self.assertEqual(google_sheets.export_log(path, dry_run=False), 1)
        self.sheet.assert_not_called()

    def test_interrupted_publication_restores_old_files(self):
        main.run(self.out, limit=1)
        before = {p: p.read_bytes() for p in self.out.iterdir()}
        replace = Path.replace

        def locked(path, dest):
            if path.name == "statistics.json":
                raise PermissionError
            return replace(path, dest)

        with patch.object(Path, "replace", locked):
            stats = main.run(self.out, limit=2, sync_sheets=True)
        self.assertEqual(stats["exit_code"], 15)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.sheet.assert_not_called()
