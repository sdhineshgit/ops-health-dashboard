import csv
import io
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

HEADER_MAP = {
    "track": "track",
    "check title": "title",
    "title": "title",
    "what good looks like": "guidance",
    "guidance": "guidance",
    "order": "order",
}


def parse_task_file(filename: str, raw: bytes) -> list[dict]:
    name = (filename or "").lower()
    if name.endswith(".csv"):
        return _rows_from_dicts(_csv_dicts(raw))
    if name.endswith(".xlsx"):
        return _rows_from_dicts(_xlsx_dicts(raw))
    raise ValueError("Upload the Excel template (.xlsx) or a .csv file.")


def _csv_dicts(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("The file needs a header row.")
    return list(reader)


def _xlsx_dicts(raw: bytes) -> list[dict]:
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("That Excel file could not be read.") from exc
    sheet = workbook["Task list"] if "Task list" in workbook.sheetnames else workbook.active
    rows = sheet.iter_rows(values_only=True)
    try:
        header = next(rows)
    except StopIteration as exc:
        raise ValueError("The file needs a header row.") from exc
    names = ["" if cell is None else str(cell).strip() for cell in header]
    records = []
    for row in rows:
        records.append({names[index]: row[index] if index < len(row) else None for index in range(len(names))})
    return records


def _rows_from_dicts(records: list[dict]) -> list[dict]:
    parsed = []
    for offset, record in enumerate(records, start=2):
        mapped = {}
        for key, value in record.items():
            field = HEADER_MAP.get(str(key or "").strip().lower())
            if field:
                mapped[field] = "" if value is None else str(value).strip()
        if not mapped.get("track") and not mapped.get("title"):
            continue
        mapped["row"] = offset
        parsed.append(mapped)
    if not parsed:
        raise ValueError("The file has no checks to import.")
    return parsed


def _fill(sheet, headers, rows, fills):
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0F5FDC")
    for row in rows:
        sheet.append(row)
    for column in sheet.columns:
        letter = column[0].column_letter
        sheet.column_dimensions[letter].width = min(42, max(14, max(len(str(cell.value or "")) for cell in column) + 2))
    sheet.auto_filter.ref = sheet.dimensions
    sheet.freeze_panes = "A2"


def day_workbook(board: dict) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Tracks"
    _fill(
        summary,
        ["Date", "Track", "Overall", "Red checks", "Amber checks", "Green checks", "Filed by", "Updated"],
        [
            [
                board["date"],
                track["name"],
                "draft" if track.get("draft") else (track["overall"] or "not filed"),
                track["counts"]["red"],
                track["counts"]["amber"],
                track["counts"]["green"],
                (track["submission"] or {}).get("submitted_by", ""),
                (track["submission"] or {}).get("updated_at", ""),
            ]
            for track in board["tracks"]
        ],
        None,
    )
    checks = workbook.create_sheet("Checks")
    check_rows = []
    for track in board["tracks"]:
        items = (track["submission"] or {}).get("items") or []
        if not items:
            check_rows.append([board["date"], track["name"], "", "not filed", "", ""])
            continue
        for item in items:
            check_rows.append([
                board["date"],
                track["name"],
                item["task_title"],
                item["status"],
                item["comment"],
                item["reference"],
            ])
    _fill(checks, ["Date", "Track", "Check", "Status", "Comment", "Reference"], check_rows, None)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def history_workbook(history: dict) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "History"
    rows = []
    for track in history["tracks"]:
        for day in track["days"]:
            rows.append([track["name"], day["date"], day["overall"] or "not filed"])
    _fill(sheet, ["Track", "Date", "Overall"], rows, None)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def search_workbook(payload: dict) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Search"
    rows = []
    for item in payload["results"]:
        rows.append(
            [
                item["check_date"],
                item["track_name"],
                item["task_title"],
                item["status"],
                item["comment"],
                item["reference"],
                item["submitted_by"],
                "draft" if not item["finalized"] else "submitted",
                item.get("scope_name", ""),
                item.get("country_name", ""),
            ]
        )
    _fill(
        sheet,
        ["Date", "Track", "Check", "Status", "Comment", "Ticket", "Filed by", "State", "Scope", "Country"],
        rows,
        None,
    )
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def unfiled_workbook(board: dict) -> bytes:
    from app.reports import unfiled_rows

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Unfiled"
    _fill(sheet, ["Track", "State", "Filed by"], unfiled_rows(board), None)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def report_filename(kind: str, day: str, extension: str = "xlsx") -> str:
    stamp = datetime.strptime(day, "%Y-%m-%d").strftime("%Y-%m-%d")
    return f"daily-health-{kind}-{stamp}.{extension}"
