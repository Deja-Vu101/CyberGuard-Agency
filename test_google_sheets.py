import google.auth
import gspread


def main():
    print("CyberGuard Agency - Google Sheets Test")

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly"
    ]

    credentials, _ = google.auth.default(scopes=scopes)
    client = gspread.authorize(credentials)

    url = input("Enter Google Sheets URL: ").strip()

    spreadsheet = client.open_by_url(url)
    worksheet = spreadsheet.worksheet("Activity Log")

    headers = worksheet.row_values(1)

    expected_headers = [
        "Timestamp",
        "Agent Name",
        "Task Performed",
        "Output Status"
    ]

    print("Connection successful!")
    print("Spreadsheet:", spreadsheet.title)
    print("Worksheet:", worksheet.title)
    print("Headers:", headers)

    if headers == expected_headers:
        print("SUCCESS: All headers are correct.")
    else:
        print("WARNING: Check the spreadsheet headers.")


if __name__ == "__main__":
    main()