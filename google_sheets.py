"""Optional Activity Log export. Dry runs never initialize Google credentials."""
import argparse
import csv
import hashlib
import json
import os
import sys
from pathlib import Path

LOG = Path(__file__).parent / "output" / "activity_log.csv"
HEADER = ["Timestamp", "Agent Name", "Task Performed", "Output Status"]
SCOPE = "https://www.googleapis.com/auth/spreadsheets"


class SyncError(Exception):
    """Safe to display without revealing request or credential details."""


def read_records(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != HEADER:
            raise SyncError("Unexpected local activity log headers.")
        unique = {}
        for row in reader:
            if len(row) != 4 or not all(cell.strip() for cell in row):
                raise SyncError(f"Invalid activity record at line {reader.line_num}.")
            unique[tuple(row)] = row
    return list(unique.values())


def fingerprint(records):
    return hashlib.sha256(json.dumps(records).encode()).hexdigest()


def validate_batch(path, records):
    if not records or any(row[3] != "completed" for row in records):
        raise SyncError("Sync blocked. Empty or unsuccessful activity batch.")
    try:
        stats = json.loads(path.with_name("statistics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SyncError("Sync blocked. Missing or invalid batch statistics.") from None
    if (not isinstance(stats, dict) or stats.get("all_seven_complete") is not True
            or stats.get("issues") != [] or stats.get("activity_sha256") != fingerprint(records)):
        raise SyncError("Sync blocked. No matching successful batch verification.")


def append_new(worksheet, records):
    values = worksheet.get_all_values(pad_values=False)
    if not values or values[0] != HEADER:
        raise SyncError("Activity Log headers must match the four CSV columns exactly.")
    existing = {tuple(row[:4]) for row in values[1:]}
    pending = [row for row in records if tuple(row) not in existing]
    if pending:
        worksheet.append_rows(pending, value_input_option="RAW",
                              insert_data_option="INSERT_ROWS", table_range="A:D")
    return len(pending)


def open_spreadsheet():
    url = os.environ.get("GOOGLE_SHEET_URL", "").strip()
    if not url.startswith("https://docs.google.com/spreadsheets/d/") or "YOUR_SPREADSHEET_ID" in url:
        raise SyncError("Set GOOGLE_SHEET_URL to the spreadsheet URL.")
    import google.auth
    import gspread
    from google.auth.exceptions import GoogleAuthError
    from requests.exceptions import RequestException

    try:
        credentials, _ = google.auth.default(scopes=[SCOPE])
        client = gspread.authorize(credentials)
        client.set_timeout(30)
        return client.open_by_url(url)
    except (GoogleAuthError, PermissionError):
        raise SyncError("Check ADC impersonation and spreadsheet editor access.") from None
    except RequestException:
        raise SyncError("Connection failed. Check connectivity before retrying sync.") from None
    except gspread.exceptions.GSpreadException:
        raise SyncError("Sheets request failed. Check URL, permissions and Activity Log tab.") from None


def upload(records):
    return append_new(open_spreadsheet().worksheet("Activity Log"), records)


def export_log(path=LOG, *, dry_run=True):
    try:
        records = read_records(path)
        validate_batch(path, records)
        if dry_run:
            print(f"Offline dry run validated {len(records)} unique records. No remote comparison or writes.")
        else:
            added = upload(records)
            print(f"Appended {added} records. Already present: {len(records) - added}.")
        return 0
    except SyncError as error:
        print(error, file=sys.stderr)
    except ImportError:
        print("Activate .venv with google-auth, gspread and requests installed.", file=sys.stderr)
    except (OSError, UnicodeError, csv.Error):
        print("Could not read the activity CSV or local configuration.", file=sys.stderr)
    except Exception:
        # External exceptions can include authorization or request details.
        print("Sync failed. Check Sheets access and retry the standalone sync.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--dry-run", action="store_true")
    actions.add_argument("--sync", action="store_true")
    args = parser.parse_args()
    raise SystemExit(export_log(dry_run=args.dry_run))
