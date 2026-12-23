import unittest
from unittest.mock import patch

import format_dashboard as dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.log = {"properties": {"title": "Activity Log", "sheetId": 0}}
        self.meta = {"properties": {"locale": "lv_LV"}, "sheets": [self.log]}

    def requests(self):
        return dashboard.plan(self.meta, dashboard.HEADER)["requests"]

    @patch("format_dashboard.open_spreadsheet")
    def test_batch_and_log_preservation(self, connect):
        book = connect.return_value
        book.worksheet.return_value.row_values.return_value = dashboard.HEADER
        book.fetch_sheet_metadata.return_value = self.meta
        dashboard.apply_dashboard()
        book.batch_update.assert_called_once()
        requests = book.batch_update.call_args.args[0]["requests"]
        charts = [r["addChart"]["chart"]["spec"] for r in requests if "addChart" in r]
        self.assertEqual(charts[0]["basicChart"]["chartType"], "BAR")
        self.assertGreater(charts[1]["pieChart"]["pieHole"], 0)
        for request in requests:
            if "repeatCell" in request:
                self.assertEqual(request["repeatCell"]["fields"], "userEnteredFormat")
            if "updateCells" in request:
                self.assertNotEqual(request["updateCells"]["start"]["sheetId"], 0)
            if "addConditionalFormatRule" in request:
                self.assertNotIn("endRowIndex", request["addConditionalFormatRule"]["rule"]["ranges"][0])
        self.assertTrue(any("setBasicFilter" in r for r in requests))

    def test_second_run(self):
        first = self.requests()
        self.log["conditionalFormats"] = [{"unrelated": True}] + [
            r["addConditionalFormatRule"]["rule"] for r in first if "addConditionalFormatRule" in r]
        props = next(r["addSheet"]["properties"] for r in first if "addSheet" in r)
        charts = [r["addChart"]["chart"] for r in first if "addChart" in r]
        self.meta["sheets"].append({
            "properties": props, "developerMetadata": [{"metadataKey": dashboard.MARK}],
            "charts": [dict(chartId=i+10, **chart) for i, chart in enumerate(charts)]})
        again = self.requests()
        self.assertFalse(any(set(r) & {"addSheet", "addChart", "mergeCells"} for r in again))
        self.assertEqual(sum("updateChartSpec" in r for r in again), 2)
        self.assertEqual([r["deleteConditionalFormatRule"]["index"] for r in again
                          if "deleteConditionalFormatRule" in r], [4, 3, 2, 1])
        self.assertEqual(sum("addConditionalFormatRule" in r for r in again), 4)

    def test_formulas(self):
        for locale, sep in [("lv_LV", ";"), ("en_US", ","), ("de_DE", ";")]:
            self.meta["properties"]["locale"] = locale
            rows = next(r["updateCells"]["rows"] for r in self.requests() if "updateCells" in r)
            self.assertEqual(rows[8]["values"][1]["userEnteredValue"]["stringValue"], "Project Manager")
            self.assertEqual(rows[8]["values"][2]["userEnteredValue"]["formulaValue"],
                             f"""=COUNTIF('Activity Log'!B2:B{sep}"chief-of-staff")""")
            self.assertIn("A2:A", rows[4]["values"][1]["userEnteredValue"]["formulaValue"])
            self.assertIn("failed*", rows[9]["values"][8]["userEnteredValue"]["formulaValue"])

    @patch("format_dashboard.open_spreadsheet")
    def test_bad_headers_no_write(self, connect):
        book = connect.return_value
        book.worksheet.return_value.row_values.return_value = ["wrong"]
        with self.assertRaises(dashboard.SyncError):
            dashboard.apply_dashboard()
        book.batch_update.assert_not_called()

    def test_unmanaged_dashboard(self):
        self.meta["sheets"].append({"properties": {"title": "Dashboard", "sheetId": 9}})
        with self.assertRaises(dashboard.SyncError):
            self.requests()
