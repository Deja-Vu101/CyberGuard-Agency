import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from google.auth.exceptions import DefaultCredentialsError
from requests.exceptions import ConnectionError

import google_sheets as sheets
import main


class SheetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "activity_log.csv"
        self.rows = [[str(i), "agent", "=formula", "completed"] for i in range(3)]
        with self.path.open("w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerows([sheets.HEADER, *self.rows, self.rows[1]])
        (self.folder / "statistics.json").write_text(json.dumps({
            "all_seven_complete": True, "issues": [], "activity_sha256": sheets.fingerprint(self.rows)}))
        self.enterContext(patch.dict(os.environ, {"GOOGLE_SHEET_URL":
                          "https://docs.google.com/spreadsheets/d/fake/edit"}))
        self.auth = self.enterContext(patch("google.auth.default", return_value=(object(), None)))
        self.client = self.enterContext(patch("gspread.authorize")).return_value
        self.sheet = self.client.open_by_url.return_value.worksheet.return_value
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_batch_and_repeat(self):
        self.sheet.get_all_values.side_effect = [
            [sheets.HEADER, self.rows[0]], [sheets.HEADER, *self.rows]]
        for _ in range(2):
            self.assertEqual(sheets.export_log(self.path, dry_run=False), 0)
        self.auth.assert_called_with(scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.client.open_by_url.return_value.worksheet.assert_called_with("Activity Log")
        self.sheet.append_rows.assert_called_once_with(
            self.rows[1:], value_input_option="RAW", insert_data_option="INSERT_ROWS",
            table_range="A:D")

    def test_offline(self):
        self.assertEqual(sheets.export_log(self.path), 0)
        self.path.write_text("wrong,header\n", encoding="utf-8")
        self.assertEqual(sheets.export_log(self.path, dry_run=False), 1)
        self.auth.assert_not_called()

    def test_wrong_remote_header(self):
        self.sheet.get_all_values.return_value = [sheets.HEADER + ["extra"]]
        self.assertEqual(sheets.export_log(self.path, dry_run=False), 1)
        self.sheet.append_rows.assert_not_called()

    def test_safe_errors(self):
        self.auth.side_effect = DefaultCredentialsError("hidden-value")
        self.assertEqual(sheets.export_log(self.path, dry_run=False), 1)
        self.auth.side_effect = None
        self.client.open_by_url.side_effect = ConnectionError("hidden-value")
        self.assertEqual(sheets.export_log(self.path, dry_run=False), 1)
        self.assertNotIn("hidden-value", self.errors.getvalue())
        self.sheet.append_rows.assert_not_called()

    def test_manager_opt_in(self):
        main.run(self.folder, limit=1)
        self.auth.assert_not_called()
        self.sheet.get_all_values.return_value = [sheets.HEADER]
        result = main.run(self.folder, limit=1, sync_sheets=True)
        self.assertFalse(result["sync_failed"])
        uploaded = self.sheet.append_rows.call_args.args[0]
        self.assertEqual(uploaded, sheets.read_records(self.path))
        self.assertEqual(uploaded[-1][1], "chief-of-staff")
