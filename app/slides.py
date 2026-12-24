import io
import zipfile
from xml.sax.saxutils import escape

from app.db import branding_summary, get_conn, list_countries, now_iso, timezone_name

SLIDE_CX = 12192000
SLIDE_CY = 6858000
RAG = {
    "red": "A3262C",
    "amber": "8A5A00",
    "green": "1D6B45",
    "draft": "5E584E",
    "missing": "8A8175",
    "not filed": "8A8175",
}
INK = "1C1915"
MUTED = "5E584E"
PAPER = "FBF8F2"
LINE = "E3D9CB"
WHITE = "FFFFFF"


def _xml(value) -> str:
    text = "" if value is None else str(value)
    cleaned = "".join(ch if ch >= " " or ch in "\t\n" else " " for ch in text)
    return escape(cleaned)


def _hex(color: str, fallback: str = "0F5FDC") -> str:
    raw = (color or "").strip().lstrip("#")
    if len(raw) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in raw):
        return raw.upper()
    return fallback


def _wrap(text: str, width: int) -> list[str]:
    words = (text or "").replace("\n", " ").split()
    if not words:
        return [""]
    lines = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if len(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _place(track: dict) -> str:
    country = track.get("country_name") or ""
    name = track.get("name") or ""
    return f"{country} · {name}" if country else name


def _overall(track: dict) -> str:
    if track.get("draft"):
        return "draft"
    return track.get("overall") or "not filed"


def _when(value: str) -> str:
    return (value or "").replace("T", " ")


class Slide:
    def __init__(self) -> None:
        self.shapes: list[str] = []
        self.next_id = 2

    def rect(self, x: int, y: int, cx: int, cy: int, fill: str, line: str | None = None) -> None:
        shape_id = self.next_id
        self.next_id += 1
        stroke = (
            f'<a:ln w="6350"><a:solidFill><a:srgbClr val="{line}"/></a:solidFill></a:ln>'
            if line
            else "<a:ln><a:noFill/></a:ln>"
        )
        self.shapes.append(
            f"""
<p:sp>
  <p:nvSpPr><p:cNvPr id="{shape_id}" name="Shape {shape_id}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
  <p:spPr>
    <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
    <a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>
    {stroke}
  </p:spPr>
  <p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>
</p:sp>"""
        )

    def text(
        self,
        x: int,
        y: int,
        cx: int,
        cy: int,
        lines: list[str] | str,
        size: int = 16,
        bold: bool = False,
        color: str = INK,
        fill: str | None = None,
        align: str = "l",
    ) -> None:
        shape_id = self.next_id
        self.next_id += 1
        if isinstance(lines, str):
            lines = [lines]
        paragraphs = []
        for line in lines or [""]:
            paragraphs.append(
                f"""
      <a:p>
        <a:pPr algn="{align}"/>
        <a:r>
          <a:rPr lang="en-US" sz="{size * 100}" b="{"1" if bold else "0"}" dirty="0">
            <a:solidFill><a:srgbClr val="{color}"/></a:solidFill>
            <a:latin typeface="Calibri"/>
          </a:rPr>
          <a:t>{_xml(line)}</a:t>
        </a:r>
      </a:p>"""
            )
        fill_xml = f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else "<a:noFill/>"
        self.shapes.append(
            f"""
<p:sp>
  <p:nvSpPr><p:cNvPr id="{shape_id}" name="Text {shape_id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
  <p:spPr>
    <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
    {fill_xml}
  </p:spPr>
  <p:txBody>
    <a:bodyPr wrap="square" lIns="68580" tIns="36576" rIns="68580" bIns="36576"/>
    <a:lstStyle/>
    {''.join(paragraphs)}
  </p:txBody>
</p:sp>"""
        )

    def xml(self) -> str:
        return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="F3EFE6"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{SLIDE_CX}" cy="{SLIDE_CY}"/><a:chOff x="0" y="0"/><a:chExt cx="{SLIDE_CX}" cy="{SLIDE_CY}"/></a:xfrm></p:grpSpPr>
      {''.join(self.shapes)}
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>
"""


def _header(slide: Slide, title: str, subtitle: str, banner: str) -> None:
    slide.rect(0, 0, SLIDE_CX, 780000, banner)
    slide.text(280000, 80000, 11600000, 360000, title, size=22, bold=True, color=WHITE)
    slide.text(280000, 420000, 11600000, 280000, subtitle, size=13, color=WHITE)


def _footer(slide: Slide, page: int, total: int, stamp: str) -> None:
    slide.text(280000, 6480000, 8000000, 280000, stamp, size=11, color=MUTED)
    slide.text(9000000, 6480000, 2800000, 280000, f"{page} / {total}", size=11, color=MUTED, align="r")


def _enrich(board: dict) -> dict:
    tracks = []
    with get_conn() as conn:
        branding = branding_summary(conn)
        countries = {}
        scope = board.get("scope") or {}
        if scope.get("id"):
            countries = {row["id"]: row["name"] for row in list_countries(conn, scope["id"])}
        guidance = {}
        for track in board["tracks"]:
            rows = conn.execute(
                "SELECT id, guidance FROM tasks WHERE track_id = ?",
                (track["id"],),
            ).fetchall()
            for row in rows:
                guidance[row["id"]] = row["guidance"] or ""
            items = []
            submission = track.get("submission") or {}
            for item in submission.get("items") or []:
                items.append({**item, "guidance": guidance.get(item.get("task_id"), "")})
            if not items:
                for task in conn.execute(
                    "SELECT id, title, guidance FROM tasks WHERE track_id = ? AND active = 1 ORDER BY sort_order, id",
                    (track["id"],),
                ).fetchall():
                    items.append(
                        {
                            "task_id": task["id"],
                            "task_title": task["title"],
                            "guidance": task["guidance"] or "",
                            "status": "not filed",
                            "comment": "",
                            "reference": "",
                        }
                    )
            tracks.append(
                {
                    **track,
                    "country_name": countries.get(track.get("country_id"), ""),
                    "items": items,
                }
            )
        selected = []
        if board.get("country"):
            selected = [board["country"]["name"]]
        elif countries:
            used = []
            for track in tracks:
                name = track.get("country_name")
                if name and name not in used:
                    used.append(name)
            selected = used
    return {
        "board": board,
        "tracks": tracks,
        "banner": _hex(branding.get("banner_color")),
        "timezone": timezone_name(),
        "generated_at": now_iso(),
        "scope_name": (board.get("scope") or {}).get("name") or "SRP1",
        "countries": selected,
        "date": board["date"],
    }


def _subtitle(context: dict) -> str:
    parts = [context["scope_name"], context["date"], context["timezone"]]
    if context["countries"]:
        parts.insert(1, ", ".join(context["countries"]))
    return " · ".join(parts)


def _title_slide(context: dict) -> Slide:
    slide = Slide()
    board = context["board"]
    slide.rect(0, 0, SLIDE_CX, SLIDE_CY, context["banner"])
    slide.text(500000, 1600000, 11000000, 500000, "Daily Health", size=20, color=WHITE)
    slide.text(500000, 2100000, 11000000, 800000, "Management summary", size=40, bold=True, color=WHITE)
    slide.text(500000, 3100000, 11000000, 400000, _subtitle(context), size=18, color=WHITE)
    summary = board["summary"]
    slide.text(
        500000,
        3800000,
        11000000,
        900000,
        [
            f"{summary['red']} red tracks, {summary['amber']} amber, {summary['green']} green, {summary['missing']} not filed",
            f"Checks: {board['check_counts']['red']} red, {board['check_counts']['amber']} amber, {board['check_counts']['green']} green",
            f"Generated {context['generated_at'].replace('T', ' ')}",
        ],
        size=16,
        color=WHITE,
    )
    return slide


def _summary_slide(context: dict) -> Slide:
    slide = Slide()
    board = context["board"]
    _header(slide, "Day rollup", _subtitle(context), context["banner"])
    cards = [
        ("Red tracks", board["summary"]["red"], RAG["red"]),
        ("Amber tracks", board["summary"]["amber"], RAG["amber"]),
        ("Green tracks", board["summary"]["green"], RAG["green"]),
        ("Not filed", board["summary"]["missing"], RAG["missing"]),
    ]
    for index, (label, value, color) in enumerate(cards):
        x = 280000 + index * 2950000
        slide.rect(x, 1000000, 2800000, 1400000, PAPER, LINE)
        slide.rect(x, 1000000, 120000, 1400000, color)
        slide.text(x + 180000, 1100000, 2500000, 500000, str(value), size=32, bold=True, color=color)
        slide.text(x + 180000, 1650000, 2500000, 500000, label, size=14, color=MUTED)
    checks = [
        ("Red checks", board["check_counts"]["red"], RAG["red"]),
        ("Amber checks", board["check_counts"]["amber"], RAG["amber"]),
        ("Green checks", board["check_counts"]["green"], RAG["green"]),
        ("Tracks in view", len(context["tracks"]), context["banner"]),
    ]
    for index, (label, value, color) in enumerate(checks):
        x = 280000 + index * 2950000
        slide.rect(x, 2600000, 2800000, 1200000, PAPER, LINE)
        slide.text(x + 120000, 2700000, 2500000, 450000, str(value), size=28, bold=True, color=color)
        slide.text(x + 120000, 3200000, 2500000, 400000, label, size=14, color=MUTED)
    submitted = sum(1 for track in context["tracks"] if track.get("submission") and track["submission"].get("finalized"))
    drafts = sum(1 for track in context["tracks"] if track.get("draft"))
    slide.text(
        280000,
        4100000,
        11600000,
        2000000,
        [
            f"Submitted tracks: {submitted} of {len(context['tracks'])}. Drafts still open: {drafts}.",
            "A track is red when any check is red, amber when any remaining check is amber, otherwise green.",
            "Drafts and tracks that have not been submitted stay in Not filed until Submit.",
            "Each following slide lists the issues, the track rollup, open tracks, and every check.",
        ],
        size=15,
        color=INK,
    )
    return slide


def _issue_rows(context: dict) -> list[list[str]]:
    rows = []
    rank = {"red": 0, "amber": 1}
    for track in context["tracks"]:
        submission = track.get("submission") or {}
        if not submission:
            continue
        for item in track["items"]:
            if item["status"] not in rank:
                continue
            rows.append(
                [
                    _place(track),
                    item["task_title"],
                    item["status"] + (" · draft" if track.get("draft") else ""),
                    item.get("comment") or "",
                    item.get("reference") or "",
                    submission.get("submitted_by") or "",
                ]
            )
    rows.sort(key=lambda row: (0 if row[2].startswith("red") else 1, row[0], row[1]))
    return rows


def _table_slides(context: dict, title: str, headers: list[str], rows: list[list[str]], widths: list[int], empty: str) -> list[Slide]:
    slides = []
    usable = rows or [[empty] + [""] * (len(headers) - 1)]
    page_rows: list[list[str]] = []
    wrapped_pages: list[list[list[str]]] = []

    def flush() -> None:
        if page_rows:
            wrapped_pages.append(page_rows.copy())
            page_rows.clear()

    for row in usable:
        lines_needed = 1
        wrapped = []
        for index, cell in enumerate(row):
            lines = _wrap(cell, max(8, widths[index] // 90000))
            wrapped.append(lines)
            lines_needed = max(lines_needed, len(lines))
        if page_rows and len(page_rows) + lines_needed > 12:
            flush()
        page_rows.append(["\n".join(lines) for lines in wrapped])
        # store visual height via newline count later
        page_rows[-1].append(str(lines_needed))
    flush()

    for page in wrapped_pages:
        slide = Slide()
        _header(slide, title, _subtitle(context), context["banner"])
        y = 980000
        x0 = 280000
        slide.rect(x0, y, sum(widths), 380000, context["banner"])
        x = x0
        for header, width in zip(headers, widths):
            slide.text(x, y, width, 380000, header, size=12, bold=True, color=WHITE)
            x += width
        y += 380000
        for row in page:
            height = 280000 + (int(row[-1]) - 1) * 180000
            slide.rect(x0, y, sum(widths), height, PAPER, LINE)
            x = x0
            for index, width in enumerate(widths):
                color = RAG.get(row[index].split(" · ")[0], INK) if headers[index] in {"Status", "Overall"} else INK
                slide.text(x, y, width, height, row[index].split("\n"), size=11, color=color, bold=headers[index] in {"Status", "Overall"})
                x += width
            y += height
        slides.append(slide)
    return slides


def _track_slides(context: dict, track: dict) -> list[Slide]:
    slides: list[Slide] = []
    items = track["items"] or []
    submission = track.get("submission") or {}
    overall = _overall(track)
    who = submission.get("submitted_by") or "No name filed"
    updated = _when(submission.get("updated_at") or "")
    created = _when(submission.get("created_at") or "")

    def start_slide() -> tuple[Slide, int]:
        slide = Slide()
        heading = _place(track)
        if slides:
            heading = f"{heading} (continued)"
        _header(slide, heading, _subtitle(context), context["banner"])
        slide.rect(280000, 960000, 11600000, 720000, PAPER, LINE)
        slide.rect(280000, 960000, 140000, 720000, RAG.get(overall, RAG["missing"]))
        slide.text(
            500000,
            1000000,
            11200000,
            640000,
            [
                f"Overall: {overall}    Red {track['counts']['red']}    Amber {track['counts']['amber']}    Green {track['counts']['green']}",
                f"Filed by: {who}    Created: {created or '—'}    Updated: {updated or '—'}",
            ],
            size=14,
        )
        return slide, 1800000

    slide, y = start_slide()
    if not items:
        slide.text(280000, y, 11600000, 400000, "This track has no checks.", size=16, color=MUTED)
        slides.append(slide)
        return slides
    for item in items:
        status = item["status"]
        comment_lines = _wrap(item.get("comment") or "No comment", 110)
        guidance_lines = _wrap(item.get("guidance") or "No guidance saved", 110)
        block = 820000 + (len(comment_lines) + len(guidance_lines) - 2) * 160000
        if y + block > 6300000:
            slides.append(slide)
            slide, y = start_slide()
        slide.rect(280000, y, 11600000, block, PAPER, LINE)
        slide.rect(280000, y, 140000, block, RAG.get(status, RAG["missing"]))
        body = [
            f"{item['task_title']}  ·  {status}",
            f"What good looks like: {' '.join(guidance_lines)}",
            f"Comment: {' '.join(comment_lines)}",
            f"Ticket: {item.get('reference') or '—'}",
        ]
        slide.text(500000, y + 40000, 11200000, block - 60000, body, size=13, color=INK)
        y += block + 80000
    slides.append(slide)
    return slides


def _build_slides(context: dict) -> list[Slide]:
    slides = [_title_slide(context), _summary_slide(context)]
    slides.extend(
        _table_slides(
            context,
            "Red and amber issues",
            ["Track", "Check", "Status", "Comment", "Ticket", "Filed by"],
            _issue_rows(context),
            [2000000, 2000000, 1400000, 3400000, 1600000, 1400000],
            "No red or amber checks",
        )
    )
    rollup = []
    for track in context["tracks"]:
        submission = track.get("submission") or {}
        rollup.append(
            [
                track.get("country_name") or "—",
                track["name"],
                _overall(track),
                str(track["counts"]["red"]),
                str(track["counts"]["amber"]),
                str(track["counts"]["green"]),
                submission.get("submitted_by") or "",
                _when(submission.get("updated_at") or ""),
            ]
        )
    slides.extend(
        _table_slides(
            context,
            "Track rollup",
            ["Country", "Track", "Overall", "Red", "Amber", "Green", "Filed by", "Updated"],
            rollup,
            [1500000, 1800000, 1300000, 800000, 900000, 900000, 1800000, 2600000],
            "No tracks",
        )
    )
    open_rows = []
    for track in context["tracks"]:
        submission = track.get("submission") or {}
        if submission.get("finalized"):
            continue
        open_rows.append(
            [
                _place(track),
                "draft" if track.get("draft") else "not filed",
                submission.get("submitted_by") or "",
                _when(submission.get("updated_at") or ""),
                str(len(track["items"])),
            ]
        )
    slides.extend(
        _table_slides(
            context,
            "Still open",
            ["Track", "State", "Name", "Updated", "Checks"],
            open_rows,
            [3200000, 1800000, 2400000, 2800000, 1400000],
            "Every track is submitted",
        )
    )
    for track in context["tracks"]:
        slides.extend(_track_slides(context, track))
    total = len(slides)
    stamp = f"Daily Health · {context['date']} · {context['timezone']}"
    for index, slide in enumerate(slides, start=1):
        if index == 1:
            continue
        _footer(slide, index, total, stamp)
    return slides


def _content_types(count: int) -> str:
    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
        '<Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/>',
        '<Override PartName="/ppt/viewProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"/>',
        '<Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/>',
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>',
    ]
    for index in range(1, count + 1):
        overrides.append(
            f'<Override PartName="/ppt/slides/slide{index}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(overrides)
        + "</Types>"
    )


def _presentation(count: int) -> str:
    slds = "".join(f'<p:sldId id="{255 + index}" r:id="rId{index + 1}"/>' for index in range(1, count + 1))
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst>{slds}</p:sldIdLst>
  <p:sldSz cx="{SLIDE_CX}" cy="{SLIDE_CY}"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>
"""


def _presentation_rels(count: int) -> str:
    rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    for index in range(1, count + 1):
        rels.append(
            f'<Relationship Id="rId{index + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{index}.xml"/>'
        )
    rels.append(
        f'<Relationship Id="rId{count + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps" Target="presProps.xml"/>'
    )
    rels.append(
        f'<Relationship Id="rId{count + 3}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps" Target="viewProps.xml"/>'
    )
    rels.append(
        f'<Relationship Id="rId{count + 4}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles" Target="tableStyles.xml"/>'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    )


THEME = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Daily Health">
  <a:themeElements>
    <a:clrScheme name="Daily Health">
      <a:dk1><a:srgbClr val="1C1915"/></a:dk1>
      <a:lt1><a:srgbClr val="FBF8F2"/></a:lt1>
      <a:dk2><a:srgbClr val="0F5FDC"/></a:dk2>
      <a:lt2><a:srgbClr val="E7EEFE"/></a:lt2>
      <a:accent1><a:srgbClr val="0F5FDC"/></a:accent1>
      <a:accent2><a:srgbClr val="A3262C"/></a:accent2>
      <a:accent3><a:srgbClr val="8A5A00"/></a:accent3>
      <a:accent4><a:srgbClr val="1D6B45"/></a:accent4>
      <a:accent5><a:srgbClr val="5E584E"/></a:accent5>
      <a:accent6><a:srgbClr val="8A8175"/></a:accent6>
      <a:hlink><a:srgbClr val="0F5FDC"/></a:hlink>
      <a:folHlink><a:srgbClr val="5E584E"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="Daily Health">
      <a:majorFont><a:latin typeface="Calibri"/><a:ea typeface="Calibri"/><a:cs typeface="Calibri"/></a:majorFont>
      <a:minorFont><a:latin typeface="Calibri"/><a:ea typeface="Calibri"/><a:cs typeface="Calibri"/></a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="Daily Health">
      <a:fillStyleLst>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
      </a:fillStyleLst>
      <a:lnStyleLst>
        <a:ln w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>
        <a:ln w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>
        <a:ln w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>
      </a:lnStyleLst>
      <a:effectStyleLst>
        <a:effectStyle><a:effectLst/></a:effectStyle>
        <a:effectStyle><a:effectLst/></a:effectStyle>
        <a:effectStyle><a:effectLst/></a:effectStyle>
      </a:effectStyleLst>
      <a:bgFillStyleLst>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
      </a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>
"""

MASTER = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="F3EFE6"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{SLIDE_CX}" cy="{SLIDE_CY}"/><a:chOff x="0" y="0"/><a:chExt cx="{SLIDE_CX}" cy="{SLIDE_CY}"/></a:xfrm></p:grpSpPr>
    </p:spTree>
  </p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>
"""

LAYOUT = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">
  <p:cSld name="Blank">
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{SLIDE_CX}" cy="{SLIDE_CY}"/><a:chOff x="0" y="0"/><a:chExt cx="{SLIDE_CX}" cy="{SLIDE_CY}"/></a:xfrm></p:grpSpPr>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sldLayout>
"""


def management_slides(board: dict) -> bytes:
    context = _enrich(board)
    slides = _build_slides(context)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _content_types(len(slides)))
        archive.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
""",
        )
        archive.writestr("ppt/presentation.xml", _presentation(len(slides)))
        archive.writestr("ppt/_rels/presentation.xml.rels", _presentation_rels(len(slides)))
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        archive.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>
</Relationships>
""",
        )
        archive.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        archive.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>
""",
        )
        archive.writestr("ppt/theme/theme1.xml", THEME)
        archive.writestr(
            "ppt/presProps.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentationPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>
""",
        )
        archive.writestr(
            "ppt/viewProps.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:viewPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>
""",
        )
        archive.writestr(
            "ppt/tableStyles.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>
""",
        )
        archive.writestr(
            "docProps/core.xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>Daily Health management summary { _xml(context['date']) }</dc:title>
  <dc:creator>Daily Health</dc:creator>
</cp:coreProperties>
""",
        )
        archive.writestr(
            "docProps/app.xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Daily Health</Application>
  <Slides>{len(slides)}</Slides>
</Properties>
""",
        )
        for index, slide in enumerate(slides, start=1):
            archive.writestr(f"ppt/slides/slide{index}.xml", slide.xml())
            archive.writestr(
                f"ppt/slides/_rels/slide{index}.xml.rels",
                """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>
""",
            )
    return buffer.getvalue()
