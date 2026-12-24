import smtplib
from email.message import EmailMessage


def _pdf_text(value) -> str:
    text = "" if value is None else str(value).replace("\n", " ")
    encoded = text.encode("latin-1", "replace").decode("latin-1")
    return encoded.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _fit(value, width: float, size: float = 8) -> str:
    text = "" if value is None else str(value).replace("\n", " ")
    limit = max(1, int(width / (size * 0.5)))
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return text[: limit - 3] + "..."


def pdf_report(title: str, sections: list[dict]) -> bytes:
    pages: list[list[str]] = []
    ops: list[str] = []
    y = 800.0

    def new_page() -> None:
        nonlocal ops, y
        if ops:
            pages.append(ops)
        ops = []
        y = 800.0

    def text(x: float, baseline: float, value: str, size: float, font: str = "F1") -> None:
        ops.append(f"BT /{font} {size} Tf 1 0 0 1 {x:.1f} {baseline:.1f} Tm ({_pdf_text(value)}) Tj ET")

    def rule(top: float, left: float, width: float) -> None:
        ops.append(f"0.82 0.8 0.74 RG {left:.1f} {top:.1f} m {left + width:.1f} {top:.1f} l S")

    def paint_title(continued: bool) -> None:
        nonlocal y
        label = f"{title} (continued)" if continued else title
        text(40, y, _fit(label, 515, 12), 12, "F2")
        y -= 22

    def paint_header(columns: list[tuple[str, int]], top: float) -> None:
        ops.append(f"0.93 0.91 0.86 rg 40 {top - 12:.1f} 515 16 re f")
        ops.append("0 0 0 rg")
        x = 44
        for label, width in columns:
            text(x, top - 8, _fit(label, width - 8, 8), 8, "F2")
            x += width
        rule(top - 12, 40, 515)

    paint_title(False)
    for section in sections:
        columns = section["columns"]
        if y < 80:
            new_page()
            paint_title(True)
        text(40, y, _fit(section.get("heading", ""), 515, 10), 10, "F2")
        y -= 16
        paint_header(columns, y)
        y -= 18
        rows = section["rows"] or [["None"]]
        for row in rows:
            if y < 48:
                new_page()
                paint_title(True)
                paint_header(columns, y)
                y -= 18
            x = 44.0
            padded = list(row) + [""] * max(0, len(columns) - len(row))
            for index, (_label, width) in enumerate(columns):
                text(x, y, _fit(padded[index], width - 8), 8)
                x += width
            rule(y - 4, 40, 515)
            y -= 16
        y -= 12
    if ops:
        pages.append(ops)
    if not pages:
        pages.append(["BT /F1 12 Tf 40 800 Td (Daily Health) Tj ET"])

    streams = ["\n".join(page).encode("latin-1", "replace") for page in pages]
    page_ids = []
    content_ids = []
    next_id = 5
    for _stream in streams:
        content_ids.append(next_id)
        page_ids.append(next_id + 1)
        next_id += 2

    pieces: list[bytes] = []

    def add(number: int, payload: bytes) -> None:
        pieces.append(f"{number} 0 obj\n".encode("ascii") + payload + b"\nendobj\n")

    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    add(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    add(2, f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii"))
    add(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    add(4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    for index, stream in enumerate(streams):
        add(content_ids[index], f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream")
        add(
            page_ids[index],
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Contents {content_ids[index]} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
            ).encode("ascii"),
        )

    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for piece in pieces:
        offsets.append(len(output))
        output.extend(piece)
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(output)


def _cell(value) -> str:
    return "" if value is None else str(value).replace("\n", " ")


def day_sections(board: dict) -> list[dict]:
    track_rows = []
    check_rows = []
    for track in board["tracks"]:
        submission = track.get("submission") or {}
        overall = "draft" if track.get("draft") else (track.get("overall") or "not filed")
        counts = track["counts"]
        track_rows.append(
            [
                _cell(track["name"]),
                overall,
                _cell(counts["red"]),
                _cell(counts["amber"]),
                _cell(counts["green"]),
                _cell(submission.get("submitted_by", "")),
            ]
        )
        items = submission.get("items") or []
        if not items:
            check_rows.append([_cell(track["name"]), "", "not filed", "", ""])
            continue
        for item in items:
            check_rows.append(
                [
                    _cell(track["name"]),
                    _cell(item["task_title"]),
                    _cell(item["status"]),
                    _cell(item["comment"]),
                    _cell(item["reference"]),
                ]
            )
    return [
        {
            "heading": "Tracks",
            "columns": [("Track", 120), ("Overall", 70), ("Red", 50), ("Amber", 55), ("Green", 55), ("Filed by", 165)],
            "rows": track_rows,
        },
        {
            "heading": "Checks",
            "columns": [("Track", 78), ("Check", 110), ("Status", 52), ("Comment", 171), ("Ticket", 104)],
            "rows": check_rows,
        },
    ]


def history_sections(payload: dict) -> list[dict]:
    rows = []
    for track in payload["tracks"]:
        for day in track["days"]:
            rows.append([_cell(track["name"]), _cell(day["date"]), _cell(day["overall"] or "not filed")])
    return [
        {
            "heading": "Daily colour",
            "columns": [("Track", 220), ("Date", 120), ("Overall", 175)],
            "rows": rows,
        }
    ]


def search_sections(payload: dict) -> list[dict]:
    total = payload.get("total", len(payload["results"]))
    shown = payload.get("shown", len(payload["results"]))
    heading = f"{total} matches for {payload['q']}"
    if shown < total:
        heading = f"First {shown} of {total} matches for {payload['q']}"
    rows = []
    for item in payload["results"]:
        place = item["track_name"]
        if item.get("country_name"):
            place = f"{item['country_name']} · {place}"
        rows.append(
            [
                _cell(item["check_date"]),
                _cell(place),
                _cell(item["task_title"]),
                _cell(item["status"]),
                _cell(item["comment"]),
                _cell(item["reference"]),
            ]
        )
    return [
        {
            "heading": heading,
            "columns": [("Date", 68), ("Track", 78), ("Check", 100), ("Status", 48), ("Comment", 139), ("Ticket", 82)],
            "rows": rows,
        }
    ]


def unfiled_rows(board: dict) -> list[list[str]]:
    rows = []
    for track in board["tracks"]:
        submission = track.get("submission") or {}
        if submission.get("finalized"):
            continue
        state = "draft" if track.get("draft") else "not filed"
        rows.append([_cell(track["name"]), state, _cell(submission.get("submitted_by", ""))])
    return rows


def unfiled_sections(board: dict) -> list[dict]:
    return [
        {
            "heading": "Still open",
            "columns": [("Track", 220), ("State", 120), ("Filed by", 175)],
            "rows": unfiled_rows(board),
        }
    ]


def unfiled_message(board: dict) -> str:
    lines = [f"Tracks still open for {board['date']}:", ""]
    for name, state, person in unfiled_rows(board):
        who = f" ({person})" if person else ""
        lines.append(f"- {name}: {state}{who}")
    lines.extend(["", "The Excel and PDF files list the same tracks."])
    return "\n".join(lines)


def deliver(
    settings: dict,
    recipient: str,
    subject: str,
    attachments: list[tuple[str, bytes, str]],
    body: str | None = None,
) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings["from_address"]
    message["To"] = recipient
    message.set_content(body or "The Daily Health report is attached as Excel and PDF.")
    for filename, content, media_type in attachments:
        maintype, subtype = media_type.split("/", 1)
        message.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)
    with smtplib.SMTP(settings["host"], int(settings["port"]), timeout=20) as smtp:
        if settings["use_tls"]:
            smtp.starttls()
        if settings["username"]:
            smtp.login(settings["username"], settings["password"])
        smtp.send_message(message)
