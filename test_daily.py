import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

import daily
import main


@unittest.skipUnless(os.name == "nt", "Windows launcher")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.object(daily, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, GOOGLE_SHEET_URL=""))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_batch_from_another_directory(self):
        project = self.root / "demo project"
        project.mkdir()
        for name in ("run_daily.bat", "main.py", "agency.json", "workflow.py",
                     "daily.py", "google_sheets.py", "ollama_client.py"):
            shutil.copy(main.ROOT / name, project)
        # A local test shim avoids touching any user configuration or network.
        scripts = project / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        shutil.copy(sys.executable, scripts / "python.exe")
        shutil.copy(Path(sys.prefix) / "pyvenv.cfg", project / ".venv")
        result = subprocess.run(["cmd.exe", "/d", "/c", r"demo project\run_daily.bat"],
                                cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 11)
        self.assertEqual(len(list((project / "logs").glob("daily_*.log"))), 1)

    @patch("ollama_client.urllib.request.build_opener")
    def test_preflight(self, build):
        self.assertEqual(daily.preflight(), 11)
        build.assert_not_called()
        url = "https://docs.google.com/spreadsheets/d/fake/edit"
        (self.root / ".env").write_text(f'GOOGLE_SHEET_URL="{url}"\n', encoding="utf-8")
        request = build.return_value.open
        request.side_effect = [TimeoutError(), TimeoutError(), io.BytesIO(b'{"models":[]}'),
                               io.BytesIO(b'{"models":[{"model":"qwen3:8b"}]}')]
        with patch("ollama_client.time.sleep"):
            self.assertEqual(daily.preflight(), 20)
        self.assertEqual(daily.preflight(), 13)
        self.assertEqual(daily.preflight(), 0)
        self.assertEqual(os.environ["GOOGLE_SHEET_URL"], url)
        request.assert_called_with("http://127.0.0.1:11434/api/tags", timeout=10)

    @patch("daily.preflight", return_value=0)
    def test_overlap_and_release(self, check):
        logs = self.root / "logs"
        logs.mkdir()
        workflow = Mock(return_value=16)
        with daily.exclusive(logs):
            self.assertEqual(daily.launch(workflow, True), 14)
            self.assertEqual(daily.launch(workflow, False), 14)
        workflow.assert_not_called()
        self.assertEqual(daily.launch(workflow, True), 16)
        workflow.side_effect = RuntimeError("hidden-secret")
        self.assertEqual(daily.launch(workflow, True), 15)
        for log in logs.glob("*.log"):
            self.assertNotIn("hidden-secret", log.read_text())

    def test_simulation_label(self):
        main.run(self.root, limit=1, scheduled=True)
        for name in ("daily_report.txt", "activity_log.csv", "statistics.json"):
            self.assertIn(daily.LABEL, (self.root / name).read_text(encoding="utf-8"))
