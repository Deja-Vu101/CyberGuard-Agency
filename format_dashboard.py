"""Build the CyberGuard Sheets dashboard. Only --apply contacts Google."""
import argparse
import csv
import json
import sys
from pathlib import Path

from google_sheets import HEADER, LOG, SyncError, open_spreadsheet

ROOT = Path(__file__).parent
NAVY, BLUE, WHITE, GREY = "14213D", "2563EB", "FFFFFF", "F3F4F6"
GREEN, RED, AMBER = "087443", "B42318", "A15C00"
MARK = "CyberGuard.dashboard.v1"


def color(hexcode):
    return {key: int(hexcode[i:i+2], 16) / 255
            for key, i in zip(("red", "green", "blue"), (0, 2, 4))}


def separator(locale):
    # Sheets uses semicolons in decimal-comma locales.
    lang, _, country = locale.replace("-", "_").partition("_")
    if country in {"CH", "LI", "MX", "US", "PE", "PH", "GT", "DO", "PA", "SV", "HN", "NI"}:
        return ","
    if country in {"ZA", "CA"} and lang == "en":
        return ";" if country == "ZA" else ","
    comma = "af az be bg bs ca cs da de el es et eu fi fr gl hr hu hy id is it ka kk lt lv mk mn nb nl nn no pl pt ro ru sk sl sq sr sv tr uk uz vi"
    return ";" if lang in comma.split() else ","


def area(sheet, c, end, row=0, stop=None):
    grid = dict(sheetId=sheet, startColumnIndex=c, endColumnIndex=end, startRowIndex=row)
    if stop is not None:
        grid["endRowIndex"] = stop
    return grid


def style(bg=WHITE, fg=NAVY, size=10, bold=False):
    return dict(backgroundColor=color(bg), verticalAlignment="MIDDLE", wrapStrategy="WRAP",
                textFormat=dict(fontFamily="Arial", fontSize=size, bold=bold,
                                foregroundColor=color(fg)))


def paint(grid, fmt):
    return {"repeatCell": {"range": grid, "cell": {"userEnteredFormat": fmt},
                           "fields": "userEnteredFormat"}}


def dimension(sheet, start, end, pixels, axis="COLUMNS"):
    return {"updateDimensionProperties": {
        "range": dict(sheetId=sheet, dimension=axis, startIndex=start, endIndex=end),
        "properties": {"pixelSize": pixels}, "fields": "pixelSize"}}


def log_requests(log, sep):
    sid = log["properties"]["sheetId"]
    requests = [{"updateSheetProperties": {
        "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1}},
        "fields": "gridProperties.frozenRowCount"}},
        paint(area(sid, 0, 4, 1), style()),
        paint(area(sid, 0, 4, 0, 1), style(NAVY, WHITE, 11, True)),
        dimension(sid, 0, 1, 40, "ROWS")]
    for col, pixels in enumerate([285, 250, 520, 230]):
        requests.append(dimension(sid, col, col+1, pixels))
    current = log.get("basicFilter", {})
    if current.get("range") != area(sid, 0, 4):
        requests.append({"setBasicFilter": {"filter": {**current, "range": area(sid, 0, 4)}}})
    for i, rule in reversed(list(enumerate(log.get("conditionalFormats", [])))):
        if MARK in json.dumps(rule):
            requests.append({"deleteConditionalFormatRule": {"sheetId": sid, "index": i}})
    rules = [
        (3, '$D2="completed"', "DCFCE7", GREEN),
        (3, f'REGEXMATCH(LOWER($D2){sep}"^(failed|error)")', "FEE2E2", RED),
        (3, '$D2<>""', "FEF3C7", AMBER),
        (0, 'ISEVEN(ROW())', GREY, None)]
    for index, (col, test, bg, fg) in enumerate(rules):
        fmt = {"backgroundColor": color(bg)}
        if fg:
            fmt["textFormat"] = {"bold": True, "foregroundColor": color(fg)}
        condition = {"type": "CUSTOM_FORMULA",
                     "values": [{"userEnteredValue": f'=({test})+N("{MARK}")>0'}]}
        rule = {"ranges": [area(sid, col, 4, 1)],
                "booleanRule": {"condition": condition, "format": fmt}}
        requests.append({"addConditionalFormatRule": {"rule": rule, "index": index}})
    return requests


def dashboard_rows(people, sep):
    rows = [{"values": [{} for _ in range(10)]} for _ in range(17)]

    def put(row, col, value, fmt, formula=False):
        key = "formulaValue" if formula else "stringValue"
        rows[row-1]["values"][col-1] = {
            "userEnteredValue": {key: value}, "userEnteredFormat": fmt}

    put(1, 2, "CyberGuard Support Agency", style(NAVY, WHITE, 20, True))
    put(2, 2, "AI Operations Dashboard", style(NAVY, "BFDBFE", 13))
    metrics = [
        ("Activity records", "=COUNTA('Activity Log'!A2:A)", BLUE),
        ("Completed operations", "=I9", GREEN),
        ("Failed operations", "=I10", RED),
        ("Active AI employees", f'=COUNTIF(C9:C16{sep}">0")', BLUE),
        ("Completion rate", "=D5/(B5+(B5=0))", NAVY)]
    for col, (name, formula, fg) in zip(range(2, 11, 2), metrics):
        put(4, col, name, style(GREY, NAVY, 10, True))
        fmt = style(GREY, fg, 21, True)
        if col == 10:
            fmt["numberFormat"] = {"type": "PERCENT", "pattern": "0.0%"}
        put(5, col, formula, {**fmt, "horizontalAlignment": "LEFT"}, True)
    for col, text in [(2, "Employee activity"), (3, "Records"), (8, "Status distribution"), (9, "Records")]:
        put(8, col, text, style(BLUE, WHITE, 10, True))
    for row, person in enumerate(people, 9):
        fmt = style(WHITE if row % 2 else GREY)
        put(row, 2, person["role"], fmt)
        slug = person["id"].replace('"', '""')
        put(row, 3, f'=COUNTIF(\'Activity Log\'!B2:B{sep}"{slug}")', fmt, True)
    def count(pattern):
        return f'COUNTIF(\'Activity Log\'!D2:D{sep}"{pattern}")'
    for row, (label, formula, fg) in enumerate([
            ("Completed", "=" + count("completed"), GREEN),
            ("Failed", "=" + count("failed*") + "+" + count("error*"), RED),
            ("Pending / warning / other", "=B5-I9-I10", AMBER)], 9):
        fmt = style(WHITE if row % 2 else GREY, fg, 10, True)
        put(row, 8, label, fmt)
        put(row, 9, formula, fmt, True)
    return rows


def charts(sid, existing):
    def source(col, start, end):
        return {"sourceRange": {"sources": [area(sid, col, col+1, start, end)]}}

    specs = [
        ("Employee activity", 1, 565, {"basicChart": {
            "chartType": "BAR", "legendPosition": "NO_LEGEND", "headerCount": 1,
            "domains": [{"domain": source(1, 7, 16)}],
            "series": [{"series": source(2, 7, 16), "color": color(BLUE)}]}}),
        ("Status distribution", 6, 490, {"pieChart": {
            "domain": source(7, 8, 11), "series": source(8, 8, 11),
            "pieHole": 0.65, "legendPosition": "RIGHT_LEGEND"}})]
    for title, col, width, chart in specs:
        tag = MARK + " " + title
        spec = dict(title=title, altText=tag, fontName="Arial",
                    backgroundColor=color(WHITE), **chart)
        match = next((c for c in existing if c["spec"].get("altText") == tag), None)
        if match:
            yield {"updateChartSpec": {"chartId": match["chartId"], "spec": spec}}
        else:
            overlay = {"anchorCell": {"sheetId": sid, "rowIndex": 17, "columnIndex": col},
                       "widthPixels": width, "heightPixels": 300}
            yield {"addChart": {"chart": {"spec": spec, "position": {"overlayPosition": overlay}}}}


def plan(metadata, headers):
    if headers != HEADER:
        raise SyncError("Unexpected Activity Log headers. No changes made.")
    people = json.loads((ROOT / "agency.json").read_text(encoding="utf-8"))["employees"]
    if len(people) != 8 or len({p["id"] for p in people}) != 8:
        raise SyncError("Expected eight unique employees in agency.json.")
    sheets = {s["properties"]["title"]: s for s in metadata["sheets"]}
    sep = separator(metadata["properties"]["locale"])
    requests = log_requests(sheets["Activity Log"], sep)
    dash = sheets.get("Dashboard")
    if dash is None:
        used = {s["properties"]["sheetId"] for s in sheets.values()}
        sid = next(i for i in range(1, len(used)+2) if i not in used)
        requests.append({"addSheet": {"properties": {
            "sheetId": sid, "title": "Dashboard",
            "gridProperties": {"rowCount": 45, "columnCount": 11, "hideGridlines": True}}}})
        requests.append({"createDeveloperMetadata": {"developerMetadata": {
            "metadataKey": MARK, "metadataValue": "managed", "visibility": "DOCUMENT",
            "location": {"sheetId": sid}}}})
        for row in (0, 1):
            requests.append({"mergeCells": {"range": area(sid, 1, 10, row, row+1),
                                            "mergeType": "MERGE_ALL"}})
        dash = {}
    else:
        sid = dash["properties"]["sheetId"]
        if not any(m["metadataKey"] == MARK for m in dash.get("developerMetadata", [])):
            raise SyncError("An unmanaged Dashboard already exists. Rename it before applying.")
    rows = dashboard_rows(people, sep)
    for row in rows[:2]:
        for cell in row["values"]:
            cell.setdefault("userEnteredFormat", style(NAVY))
    requests.append({"updateCells": {"start": {"sheetId": sid}, "rows": rows,
                                     "fields": "userEnteredValue,userEnteredFormat"}})
    requests.append(paint(area(sid, 10, 11, 0, 2), style(NAVY)))
    for i, width in enumerate([24, 205, 85, 180, 22, 175, 22, 215, 85, 175, 24]):
        requests.append(dimension(sid, i, i+1, width))
    for start, end, height in [(0, 45, 28), (0, 1, 52), (1, 2, 38), (4, 5, 48), (7, 8, 34)]:
        requests.append(dimension(sid, start, end, height, "ROWS"))
    requests.extend(charts(sid, dash.get("charts", [])))
    return {"requests": requests}


def apply_dashboard():
    book = open_spreadsheet()
    headers = book.worksheet("Activity Log").row_values(1)
    metadata = book.fetch_sheet_metadata()
    book.batch_update(plan(metadata, headers))


def dry_run():
    with LOG.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        headers = next(reader, None)
        records = list(reader)
    if any(len(row) != 4 for row in records):
        raise SyncError("Malformed local activity log.")
    for locale in ("en_US", "lv_LV"):
        metadata = {"properties": {"locale": locale},
                    "sheets": [{"properties": {"title": "Activity Log", "sheetId": 0}}]}
        json.dumps(plan(metadata, headers), allow_nan=False)
    print(f"Offline preview: {len(records)} local activity records, 2 charts. "
          "Built comma and semicolon formula plans. No Google connection.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        if args.dry_run:
            dry_run()
        else:
            apply_dashboard()
            print("Dashboard and Activity Log formatting applied.")
    except SyncError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
    except Exception:
        print("Dashboard operation failed. Check local files, ADC, Sheets access and layout.",
              file=sys.stderr)
        raise SystemExit(1)
