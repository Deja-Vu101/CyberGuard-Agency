"""Windows launcher checks configuration before the shared inference probe."""
import errno
from http.client import HTTPException
import os
import re
import sys
import uuid
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from datetime import datetime
from pathlib import Path

from ollama_client import ERRORS, MODEL, request_json, Unavailable

ROOT = Path(__file__).resolve().parent
LABEL = "Scheduled simulation - replay of fictional tickets"
MESSAGES = {
    0: "Workflow and Sheets sync completed.",
    10: "Launcher or log setup failed.",
    11: "Missing or invalid GOOGLE_SHEET_URL. Check environment or .env.",
    12: "Local Ollama did not return a valid model list.",
    **ERRORS,
    14: "Another workflow holds the project lock.",
    15: "Workflow failed. Check local output and dependencies.",
    16: "Sheets sync failed. Check ADC and editor access before retrying sync.",
}


class Busy(Exception):
    pass


@contextmanager
def exclusive(directory):
    import msvcrt
    with (directory / "workflow.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno != errno.EACCES:
                raise
            raise Busy from None
        yield  # Closing the descriptor releases the lock, including on exit.


def configure(path):
    url = os.environ.get("GOOGLE_SHEET_URL", "").strip()
    if not url and path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "GOOGLE_SHEET_URL":
                url = value.strip().strip("\"'")
                break
    if "YOUR_SPREADSHEET_ID" in url or not re.fullmatch(
            r"https://docs\.google\.com/spreadsheets/d/[\w-]+(?:[/?#]\S*)?", url):
        return False
    os.environ["GOOGLE_SHEET_URL"] = url
    return True


def preflight():
    try:
        if not configure(ROOT / ".env"):
            return 11
    except (OSError, UnicodeError):
        return 11
    try:
        models = request_json("http://127.0.0.1:11434/api/tags", timeout=10)["models"]
        if not isinstance(models, list):
            return 12
        return 0 if any(m.get("name") == MODEL or m.get("model") == MODEL for m in models) else 13
    except Unavailable as error:
        return error.code
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return 12


def launch(workflow, scheduled):
    directory = ROOT / "logs"
    try:
        directory.mkdir(exist_ok=True)
        if not scheduled:
            with exclusive(directory):
                return workflow()
        name = datetime.now().strftime("daily_%Y%m%d_%H%M%S") + f"_{uuid.uuid4().hex[:12]}.log"
        with (directory / name).open("x", encoding="utf-8") as log:
            print(datetime.now().isoformat(), LABEL, file=log, flush=True)
            try:
                with exclusive(directory):
                    code = preflight()
                    if not code:
                        print("Configuration and model list checked. Starting inference preflight.",
                              file=log, flush=True)
                        # Record only controlled summaries, never exception or credential text.
                        with redirect_stdout(log), redirect_stderr(log):
                            code = workflow()
            except Busy:
                code = 14
            except Exception as error:
                print("Execution error:", type(error).__name__, file=log)
                code = 15
            print(datetime.now().isoformat(), code, MESSAGES[code], file=log)
        print(name, MESSAGES[code])
        return code
    except Busy:
        print(MESSAGES[14], file=sys.stderr)
        return 14
    except OSError:
        print(MESSAGES[10], file=sys.stderr)
        return 10
