import base64
import binascii
import hashlib
import re
import smtplib
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.ad_auth import bind_name, directory_bind
from app.auth import clear_admin_cookie, current_user, is_admin, require_admin, require_user, set_session_cookie
from app.tls_store import clear_tls, save_tls, tls_status
from app.users import ROLES, admin_count, find_user, hash_password, user_out, verify_password
from app.excel_io import (
    day_workbook,
    history_workbook,
    parse_task_file,
    report_filename,
    search_workbook,
    unfiled_workbook,
)
from app.reports import (
    day_sections,
    deliver,
    history_sections,
    pdf_report,
    search_sections,
    unfiled_message,
    unfiled_rows,
    unfiled_sections,
)
from app.slides import management_slides
from app.itsm import ItsmError, clean_base_url, dashboard as itsm_dashboard
from app.log_store import read_logs, setup_logging
from app.database_config import check_postgres_fields, public_config, write_config
from app.db import (
    branding_summary,
    connect_postgres,
    copy_sqlite_into,
    country_out,
    counts_for,
    delete_setting,
    find_submission,
    get_conn,
    get_setting,
    get_track,
    init_db,
    list_countries,
    list_scopes,
    list_tasks,
    list_tracks,
    migrate_scopes,
    notice_summary,
    now_iso,
    overall_for,
    PG_SCHEMA,
    PlaceError,
    resolve_place,
    scope_filter,
    scope_out,
    selected_country,
    set_setting,
    slugify,
    submission_payload,
    task_out,
    timezone_name,
    today_iso,
    track_out,
    unique_slug,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATUS_RANK = {"green": 1, "amber": 2, "red": 3}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_logging()
    init_db()
    yield


app = FastAPI(title="Daily Health", lifespan=lifespan)


class ItemIn(BaseModel):
    task_id: int
    status: str
    comment: str = ""
    reference: str = ""


class SubmissionIn(BaseModel):
    track_id: int
    check_date: str
    submitted_by: str = ""
    items: list[ItemIn] = []
    finalize: bool = True


class TrackIn(BaseModel):
    name: str
    scope_id: int | None = None
    country_id: int | None = None


class TrackPatch(BaseModel):
    name: str | None = None
    active: bool | None = None


class CountryIn(BaseModel):
    scope_id: int
    name: str


class LoginIn(BaseModel):
    username: str
    password: str


class BrandingIn(BaseModel):
    banner_color: str | None = None
    logo_data_url: str | None = None
    remove_logo: bool = False


class NoticeIn(BaseModel):
    enabled: bool = False
    kind: str = "news"
    text: str = ""


class TaskIn(BaseModel):
    track_id: int
    title: str
    guidance: str = ""


class TaskPatch(BaseModel):
    title: str | None = None
    guidance: str | None = None
    active: bool | None = None
    move: str | None = None


def parse_date(value: str, allow_future: bool = False) -> str:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Use a date in YYYY-MM-DD format.") from exc
    if not allow_future and parsed.isoformat() > today_iso():
        raise HTTPException(status_code=400, detail="A future day cannot be recorded.")
    return parsed.isoformat()


def comment_is_meaningful(text: str) -> bool:
    stripped = text.strip()
    alnum = re.sub(r"[^A-Za-z0-9]", "", stripped)
    return len(stripped) >= 3 and len(alnum) >= 3


def reference_error(text: str) -> str | None:
    stripped = text.strip()
    if len(stripped) > 40:
        return "Service request or incident number must be 40 characters or fewer."
    if len(stripped) < 3 or not re.search(r"[A-Za-z0-9]", stripped):
        return "Amber and red need a service request or incident number."
    return None


def clean_country(value: str) -> str:
    name = " ".join(value.split())
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Country name must be at least 2 characters.")
    if len(name) > 80:
        raise HTTPException(status_code=422, detail="Country name must be 80 characters or fewer.")
    return name


def _place_http(conn, scope_id: int | None, country_id: int | None):
    try:
        scope = scope_filter(conn, scope_id)
        country = selected_country(conn, scope, country_id)
    except PlaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return scope, country


def _parse_country_ids(raw: str | None) -> list[int] | None:
    if raw is None:
        return None
    ids = []
    for part in raw.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            ids.append(int(text))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Choose countries from the list.") from exc
    return ids


def _view_countries(conn, scope, country_id: int | None, country_ids: str | None) -> list[int] | None:
    if not scope["uses_countries"]:
        return None
    parsed = _parse_country_ids(country_ids)
    try:
        if parsed is not None:
            chosen = []
            for item in parsed:
                country = selected_country(conn, scope, item)
                if country is not None:
                    chosen.append(country["id"])
            return chosen
        if country_id is not None:
            country = selected_country(conn, scope, country_id)
            return [] if country is None else [country["id"]]
    except PlaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return []


def _place_for_write(conn, scope_id: int | None, country_id: int | None):
    try:
        return resolve_place(conn, scope_id, country_id)
    except PlaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def _unit(scope) -> str:
    return "tech" if scope["uses_countries"] else "track"


def _name_taken(conn, name: str, scope_id: int, country_id: int | None, ignore_id: int | None = None):
    sql = """
        SELECT id FROM tracks
        WHERE scope_id = ? AND COALESCE(country_id, 0) = ? AND lower(name) = lower(?)
    """
    params: list = [scope_id, country_id or 0, name]
    if ignore_id is not None:
        sql += " AND id != ?"
        params.append(ignore_id)
    return conn.execute(sql, params).fetchone()


def clean_title(value: str, label: str) -> str:
    title = " ".join(value.split())
    if len(title) < 3:
        raise HTTPException(status_code=422, detail=f"{label} must be at least 3 characters.")
    if len(title) > 120:
        raise HTTPException(status_code=422, detail=f"{label} must be 120 characters or fewer.")
    return title


def clean_guidance(value: str) -> str:
    guidance = value.strip()
    if len(guidance) > 400:
        raise HTTPException(status_code=422, detail="Guidance must be 400 characters or fewer.")
    return guidance


def require_track(conn, track_id: int):
    track = get_track(conn, track_id)
    if track is None:
        raise HTTPException(status_code=404, detail="That track does not exist.")
    return track


@app.middleware("http")
async def disable_cache(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def meta():
    return {"today": today_iso(), "timezone": timezone_name()}


COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
MAX_LOGO_BYTES = 512_000


def sniff_image(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.get("/api/branding")
def branding():
    with get_conn() as conn:
        return branding_summary(conn)


@app.get("/api/branding/logo")
def branding_logo():
    with get_conn() as conn:
        encoded = get_setting(conn, "logo_data")
        media_type = get_setting(conn, "logo_type")
    if not encoded or not media_type:
        raise HTTPException(status_code=404, detail="No logo has been added.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        raise HTTPException(status_code=404, detail="The saved logo could not be read.") from exc
    return Response(content=raw, media_type=media_type)


@app.put("/api/branding")
def update_branding(body: BrandingIn, request: Request):
    require_admin(request)
    if body.banner_color is None and body.logo_data_url is None and not body.remove_logo:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    color = None
    if body.banner_color is not None:
        color = body.banner_color.strip()
        if not COLOR_RE.fullmatch(color):
            raise HTTPException(status_code=422, detail="Choose a banner colour as a 6-digit hex value.")
    logo = None
    if body.logo_data_url is not None:
        match = DATA_URL_RE.fullmatch(body.logo_data_url.strip())
        if not match:
            raise HTTPException(status_code=422, detail="Logo must be a PNG, JPEG, WEBP, or GIF image.")
        try:
            raw = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        except binascii.Error as exc:
            raise HTTPException(status_code=422, detail="That logo file could not be read.") from exc
        if not raw or len(raw) > MAX_LOGO_BYTES:
            raise HTTPException(status_code=422, detail="Logo must be 512 KB or smaller.")
        media_type = sniff_image(raw)
        if media_type is None:
            raise HTTPException(status_code=422, detail="Logo must be a PNG, JPEG, WEBP, or GIF image.")
        logo = (base64.b64encode(raw).decode(), media_type)
    with get_conn() as conn:
        if color is not None:
            set_setting(conn, "banner_color", color.lower())
        if body.remove_logo:
            delete_setting(conn, "logo_data")
            delete_setting(conn, "logo_type")
        elif logo is not None:
            set_setting(conn, "logo_data", logo[0])
            set_setting(conn, "logo_type", logo[1])
        return branding_summary(conn)


def _ad_settings(conn) -> dict:
    return {
        "enabled": get_setting(conn, "ad_enabled") == "1",
        "host": get_setting(conn, "ad_host") or "",
        "port": int(get_setting(conn, "ad_port") or 636),
        "domain": get_setting(conn, "ad_domain") or "",
        "use_tls": get_setting(conn, "ad_use_tls") != "0",
        "verify": get_setting(conn, "ad_verify") == "1",
    }


def _public_ad(settings: dict) -> dict:
    return {
        "enabled": settings["enabled"],
        "host": settings["host"],
        "port": settings["port"],
        "domain": settings["domain"],
        "use_tls": settings["use_tls"],
        "verify": settings["verify"],
    }


def _display_name(username: str) -> str:
    with get_conn() as conn:
        row = find_user(conn, username)
    if row is None:
        return username
    return row["display_name"] or row["username"]


def _session_payload(request: Request) -> dict:
    user = current_user(request)
    if not user:
        return {"admin": False, "signed_in": False, "username": "", "display_name": "", "role": ""}
    return {
        "admin": user["role"] == "admin",
        "signed_in": True,
        "username": user["username"],
        "display_name": _display_name(user["username"]),
        "role": user["role"],
    }


@app.get("/api/session")
def session(request: Request):
    return _session_payload(request)


@app.post("/api/login")
def login(body: LoginIn, response: Response):
    username = body.username.strip()
    password = body.password
    if not username or not password:
        raise HTTPException(status_code=401, detail="Those sign-in details were not recognised.")
    with get_conn() as conn:
        row = find_user(conn, username)
        if row is not None and row["source"] == "local":
            if not row["active"] or not verify_password(password, row["password_hash"]):
                raise HTTPException(status_code=401, detail="Those sign-in details were not recognised.")
            set_session_cookie(response, row["username"], row["role"])
            return {
                "admin": row["role"] == "admin",
                "role": row["role"],
                "username": row["username"],
                "display_name": row["display_name"] or row["username"],
            }
        if row is not None and not row["active"]:
            raise HTTPException(status_code=401, detail="Those sign-in details were not recognised.")
        settings = _ad_settings(conn)
        if not settings["enabled"] or not settings["host"]:
            raise HTTPException(status_code=401, detail="Those sign-in details were not recognised.")
        account = bind_name(username, settings["domain"])
        if not directory_bind(
            settings["host"],
            settings["port"],
            settings["use_tls"],
            settings["verify"],
            account,
            password,
        ):
            raise HTTPException(status_code=401, detail="Those sign-in details were not recognised.")
        if row is None:
            conn.execute(
                """
                INSERT INTO users (username, display_name, role, source, password_hash, active)
                VALUES (?, ?, 'user', 'ad', '', 1)
                """,
                (username, username),
            )
            row = find_user(conn, username)
        set_session_cookie(response, row["username"], row["role"])
        return {
            "admin": row["role"] == "admin",
            "role": row["role"],
            "username": row["username"],
            "display_name": row["display_name"] or row["username"],
        }


@app.post("/api/logout")
def logout(response: Response):
    clear_admin_cookie(response)
    return {"admin": False, "signed_in": False}


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "user"
    display_name: str = ""


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = None
    display_name: str | None = None


class AdIn(BaseModel):
    enabled: bool = False
    host: str = ""
    port: int = 636
    domain: str = ""
    use_tls: bool = True
    verify: bool = False


@app.get("/api/users")
def users(request: Request):
    require_admin(request)
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY username").fetchall()
        return [user_out(row) for row in rows]


@app.post("/api/users", status_code=201)
def create_user(body: UserIn, request: Request):
    require_admin(request)
    username = body.username.strip()
    if len(username) < 2 or len(username) > 80:
        raise HTTPException(status_code=422, detail="Username must be 2 to 80 characters.")
    if body.role not in ROLES:
        raise HTTPException(status_code=422, detail="Role must be admin or user.")
    if len(body.password) < 8:
        raise HTTPException(status_code=422, detail="Password must be at least 8 characters.")
    with get_conn() as conn:
        if find_user(conn, username):
            raise HTTPException(status_code=409, detail="That username already exists.")
        cursor = conn.execute(
            """
            INSERT INTO users (username, display_name, role, source, password_hash, active)
            VALUES (?, ?, ?, 'local', ?, 1)
            """,
            (username, body.display_name.strip() or username, body.role, hash_password(body.password)),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return user_out(row)


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserPatch, request: Request):
    require_admin(request)
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="That user does not exist.")
        role = row["role"] if body.role is None else body.role
        if role not in ROLES:
            raise HTTPException(status_code=422, detail="Role must be admin or user.")
        active = row["active"] if body.active is None else int(body.active)
        if row["role"] == "admin" and (role != "admin" or not active) and admin_count(conn) <= 1:
            raise HTTPException(status_code=422, detail="Keep at least one active admin.")
        display = row["display_name"] if body.display_name is None else (body.display_name.strip() or row["username"])
        password_hash = row["password_hash"]
        if body.password:
            if row["source"] != "local":
                raise HTTPException(status_code=422, detail="An Active Directory user signs in with the directory password.")
            if len(body.password) < 8:
                raise HTTPException(status_code=422, detail="Password must be at least 8 characters.")
            password_hash = hash_password(body.password)
        conn.execute(
            "UPDATE users SET role = ?, active = ?, display_name = ?, password_hash = ? WHERE id = ?",
            (role, active, display, password_hash, user_id),
        )
        saved = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return user_out(saved)


@app.get("/api/ad")
def ad_settings(request: Request):
    require_admin(request)
    with get_conn() as conn:
        return _public_ad(_ad_settings(conn))


@app.put("/api/ad")
def save_ad(body: AdIn, request: Request):
    require_admin(request)
    host = body.host.strip()
    if body.enabled and not host:
        raise HTTPException(status_code=422, detail="Enter the Active Directory server.")
    if body.port < 1 or body.port > 65535:
        raise HTTPException(status_code=422, detail="Enter a directory port from 1 to 65535.")
    with get_conn() as conn:
        set_setting(conn, "ad_enabled", "1" if body.enabled else "0")
        set_setting(conn, "ad_host", host)
        set_setting(conn, "ad_port", str(body.port))
        set_setting(conn, "ad_domain", body.domain.strip())
        set_setting(conn, "ad_use_tls", "1" if body.use_tls else "0")
        set_setting(conn, "ad_verify", "1" if body.verify else "0")
        return _public_ad(_ad_settings(conn))


@app.get("/api/notice")
def notice():
    with get_conn() as conn:
        return notice_summary(conn)


@app.put("/api/notice")
def save_notice(body: NoticeIn, request: Request):
    require_admin(request)
    kind = body.kind.strip().lower()
    if kind not in {"news", "maintenance"}:
        raise HTTPException(status_code=422, detail="Choose news or maintenance.")
    text = " ".join(body.text.split())
    if len(text) > 400:
        raise HTTPException(status_code=422, detail="The notice must be 400 characters or fewer.")
    if body.enabled and not text:
        raise HTTPException(status_code=422, detail="Enter the maintenance note or news to display.")
    with get_conn() as conn:
        set_setting(conn, "notice_enabled", "1" if body.enabled else "0")
        set_setting(conn, "notice_kind", kind)
        set_setting(conn, "notice_text", text)
        return notice_summary(conn)


@app.get("/api/tls")
def tls_settings(request: Request):
    require_admin(request)
    return tls_status()


@app.post("/api/tls")
async def save_tls_files(request: Request, certificate: UploadFile = File(...), private_key: UploadFile = File(...)):
    require_admin(request)
    cert = await certificate.read()
    key = await private_key.read()
    if len(cert) > 200_000 or len(key) > 200_000:
        raise HTTPException(status_code=422, detail="The certificate and key must each be 200 KB or smaller.")
    try:
        save_tls(cert, key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return tls_status()


@app.delete("/api/tls")
def remove_tls(request: Request):
    require_admin(request)
    clear_tls()
    return tls_status()


@app.get("/api/logs")
def logs(request: Request, source: str = "app", lines: int = Query(default=200, ge=1, le=2000)):
    require_admin(request)
    if source not in {"app", "container"}:
        raise HTTPException(status_code=422, detail="Choose app or container logs.")
    return read_logs(source, lines)


@app.get("/api/logs/download")
def download_logs(request: Request, source: str = "app"):
    require_admin(request)
    if source not in {"app", "container"}:
        raise HTTPException(status_code=422, detail="Choose app or container logs.")
    payload = read_logs(source, 2000)
    body = ("\n".join(payload["lines"]) + ("\n" if payload["lines"] else "")).encode()
    return Response(
        content=body,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{source}-logs.txt"'},
    )


@app.get("/api/scopes")
def scopes():
    with get_conn() as conn:
        return list_scopes(conn)


@app.get("/api/countries")
def countries(scope_id: int):
    with get_conn() as conn:
        scope, _country = _place_http(conn, scope_id, None)
        if not scope["uses_countries"]:
            return []
        return list_countries(conn, scope["id"])


@app.post("/api/countries", status_code=201)
def create_country(body: CountryIn, request: Request):
    require_admin(request)
    name = clean_country(body.name)
    with get_conn() as conn:
        scope, _country = _place_http(conn, body.scope_id, None)
        if not scope["uses_countries"]:
            raise HTTPException(status_code=422, detail="This scope does not use countries.")
        taken = conn.execute(
            "SELECT id FROM countries WHERE scope_id = ? AND lower(name) = lower(?)",
            (scope["id"], name),
        ).fetchone()
        if taken:
            raise HTTPException(status_code=409, detail="A country with that name already exists.")
        sort_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM countries WHERE scope_id = ?",
            (scope["id"],),
        ).fetchone()["n"]
        cursor = conn.execute(
            "INSERT INTO countries (scope_id, name, sort_order, active) VALUES (?, ?, ?, 1)",
            (scope["id"], name, sort_order),
        )
        row = conn.execute("SELECT * FROM countries WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return country_out(row)


@app.delete("/api/countries/{country_id}")
def delete_country(country_id: int, request: Request):
    require_admin(request)
    with get_conn() as conn:
        country = conn.execute("SELECT * FROM countries WHERE id = ?", (country_id,)).fetchone()
        if country is None:
            raise HTTPException(status_code=404, detail="That country does not exist.")
        filed = conn.execute("SELECT 1 FROM tracks WHERE country_id = ?", (country_id,)).fetchone()
        if filed:
            raise HTTPException(
                status_code=422,
                detail="Remove this country's techs before removing the country.",
            )
        conn.execute("DELETE FROM countries WHERE id = ?", (country_id,))
        return {"removed": True}


@app.get("/api/tracks")
def tracks(
    request: Request,
    include_inactive: bool = False,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    if include_inactive:
        require_admin(request)
    with get_conn() as conn:
        scope, _country = _place_http(conn, scope_id, None)
        chosen = _view_countries(conn, scope, country_id, country_ids)
        return list_tracks(
            conn,
            include_inactive=include_inactive,
            scope_id=scope["id"],
            country_id=None,
            country_ids=chosen,
        )


@app.post("/api/tracks", status_code=201)
def create_track(body: TrackIn, request: Request):
    require_admin(request)
    with get_conn() as conn:
        scope, country_id = _place_for_write(conn, body.scope_id, body.country_id)
        name = clean_title(body.name, f"{_unit(scope).title()} name")
        if _name_taken(conn, name, scope["id"], country_id):
            raise HTTPException(
                status_code=409,
                detail=f"A {_unit(scope)} with that name already exists.",
            )
        sort_order = conn.execute(
            """
            SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM tracks
            WHERE scope_id = ? AND COALESCE(country_id, 0) = ?
            """,
            (scope["id"], country_id or 0),
        ).fetchone()["n"]
        cursor = conn.execute(
            """
            INSERT INTO tracks (scope_id, country_id, slug, name, sort_order, active)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (scope["id"], country_id, unique_slug(conn, slugify(name), scope["id"], country_id), name, sort_order),
        )
        row = get_track(conn, cursor.lastrowid)
        return track_out(row)


@app.patch("/api/tracks/{track_id}")
def update_track(track_id: int, body: TrackPatch, request: Request):
    require_admin(request)
    if body.name is None and body.active is None:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    with get_conn() as conn:
        current = require_track(conn, track_id)
        if body.name is not None:
            scope = scope_filter(conn, current["scope_id"])
            name = clean_title(body.name, f"{_unit(scope).title()} name")
            if _name_taken(conn, name, current["scope_id"], current["country_id"], track_id):
                raise HTTPException(
                    status_code=409,
                    detail=f"A {_unit(scope)} with that name already exists.",
                )
            conn.execute("UPDATE tracks SET name = ? WHERE id = ?", (name, track_id))
        if body.active is not None:
            conn.execute("UPDATE tracks SET active = ? WHERE id = ?", (int(body.active), track_id))
        return track_out(get_track(conn, track_id))


@app.delete("/api/tracks/{track_id}")
def delete_track(track_id: int, request: Request):
    require_admin(request)
    with get_conn() as conn:
        require_track(conn, track_id)
        filed = conn.execute(
            "SELECT 1 FROM submissions WHERE track_id = ?",
            (track_id,),
        ).fetchone()
        if filed:
            conn.execute("UPDATE tracks SET active = 0 WHERE id = ?", (track_id,))
            return {"removed": True, "kept_history": True}
        conn.execute("DELETE FROM tasks WHERE track_id = ?", (track_id,))
        conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
        return {"removed": True, "kept_history": False}


@app.get("/api/tasks")
def tasks(track_id: int, request: Request, include_inactive: bool = False):
    if include_inactive:
        require_admin(request)
    with get_conn() as conn:
        require_track(conn, track_id)
        return list_tasks(conn, track_id, include_inactive)


@app.post("/api/tasks", status_code=201)
def create_task(body: TaskIn, request: Request):
    require_admin(request)
    title = clean_title(body.title, "Check title")
    guidance = clean_guidance(body.guidance)
    with get_conn() as conn:
        require_track(conn, body.track_id)
        sort_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 10 AS n FROM tasks WHERE track_id = ?",
            (body.track_id,),
        ).fetchone()["n"]
        cursor = conn.execute(
            """
            INSERT INTO tasks (track_id, title, guidance, sort_order, active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (body.track_id, title, guidance, sort_order),
        )
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return task_out(row)


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, body: TaskPatch, request: Request):
    require_admin(request)
    if body.move is not None and body.move not in {"up", "down"}:
        raise HTTPException(status_code=422, detail="Move must be up or down.")
    with get_conn() as conn:
        task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="That check does not exist.")
        title = task["title"] if body.title is None else clean_title(body.title, "Check title")
        guidance = task["guidance"] if body.guidance is None else clean_guidance(body.guidance)
        active = task["active"] if body.active is None else int(body.active)
        conn.execute(
            "UPDATE tasks SET title = ?, guidance = ?, active = ? WHERE id = ?",
            (title, guidance, active, task_id),
        )
        if body.move:
            move_task(conn, task_id, body.move)
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return task_out(row)


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, request: Request):
    require_admin(request)
    with get_conn() as conn:
        task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="That check does not exist.")
        used = conn.execute(
            "SELECT 1 FROM submission_items WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if used:
            conn.execute("UPDATE tasks SET active = 0 WHERE id = ?", (task_id,))
            return {"removed": True, "kept_history": True}
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return {"removed": True, "kept_history": False}


def move_task(conn, task_id: int, direction: str) -> None:
    task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if direction == "up":
        neighbor = conn.execute(
            """
            SELECT * FROM tasks
            WHERE track_id = ? AND sort_order < ?
            ORDER BY sort_order DESC LIMIT 1
            """,
            (task["track_id"], task["sort_order"]),
        ).fetchone()
    else:
        neighbor = conn.execute(
            """
            SELECT * FROM tasks
            WHERE track_id = ? AND sort_order > ?
            ORDER BY sort_order ASC LIMIT 1
            """,
            (task["track_id"], task["sort_order"]),
        ).fetchone()
    if neighbor is None:
        return
    conn.execute("UPDATE tasks SET sort_order = ? WHERE id = ?", (neighbor["sort_order"], task["id"]))
    conn.execute("UPDATE tasks SET sort_order = ? WHERE id = ?", (task["sort_order"], neighbor["id"]))


@app.get("/api/entry")
def entry(track_id: int, request: Request, date: str | None = None):
    check_date = parse_date(date or today_iso(), allow_future=True)
    if check_date > today_iso():
        raise HTTPException(status_code=400, detail="A future day cannot be opened.")
    with get_conn() as conn:
        track = require_track(conn, track_id)
        if not track["active"]:
            raise HTTPException(status_code=404, detail="That track has been removed.")
        day_open = check_date == today_iso()
        return {
            "date": check_date,
            "editable": day_open,
            "can_edit": day_open and current_user(request) is not None,
            "track": track_out(track),
            "tasks": list_tasks(conn, track_id, include_inactive=False),
            "submission": find_submission(conn, track_id, check_date),
        }


@app.post("/api/submissions")
def save_submission(body: SubmissionIn, request: Request):
    require_user(request)
    check_date = parse_date(body.check_date)
    if check_date < today_iso():
        raise HTTPException(status_code=400, detail="A past day cannot be changed.")
    submitted_by = " ".join(body.submitted_by.split())
    errors = []
    if len(submitted_by) > 80:
        errors.append({"field": "submitted_by", "message": "Name must be 80 characters or fewer."})
    elif body.finalize and len(submitted_by) < 2:
        errors.append({"field": "submitted_by", "message": "Enter your name."})

    seen = set()
    kept = []
    for item in body.items:
        if item.task_id in seen:
            raise HTTPException(
                status_code=422,
                detail={"message": "Each check can only be answered once.", "fields": []},
            )
        if not body.finalize and item.status not in STATUS_RANK:
            continue
        seen.add(item.task_id)
        kept.append(item)
        if item.status not in STATUS_RANK:
            errors.append(
                {
                    "task_id": item.task_id,
                    "field": "status",
                    "message": "Choose green, amber, or red.",
                }
            )
        elif len(item.comment.strip()) > 1000:
            errors.append(
                {
                    "task_id": item.task_id,
                    "field": "comment",
                    "message": "Comment must be 1000 characters or fewer.",
                }
            )
        elif body.finalize and item.status in {"red", "amber"} and not comment_is_meaningful(item.comment):
            errors.append(
                {
                    "task_id": item.task_id,
                    "field": "comment",
                    "message": "Amber and red need a comment that describes the issue.",
                }
            )
        elif body.finalize and item.status in {"red", "amber"} and (message := reference_error(item.reference)):
            errors.append(
                {
                    "task_id": item.task_id,
                    "field": "reference",
                    "message": message,
                }
            )
        elif not body.finalize and len(item.reference.strip()) > 40:
            errors.append(
                {
                    "task_id": item.task_id,
                    "field": "reference",
                    "message": "Service request or incident number must be 40 characters or fewer.",
                }
            )

    if errors:
        raise HTTPException(
            status_code=422,
            detail={"message": "Some checks still need attention.", "fields": errors},
        )

    with get_conn() as conn:
        track = require_track(conn, body.track_id)
        if not track["active"]:
            raise HTTPException(status_code=404, detail="That track has been removed.")
        active = conn.execute(
            "SELECT * FROM tasks WHERE track_id = ? AND active = 1 ORDER BY sort_order, id",
            (body.track_id,),
        ).fetchall()
        if not active:
            raise HTTPException(status_code=422, detail="This track has no checks to fill in yet.")
        active_ids = {row["id"] for row in active}
        if body.finalize and seen != active_ids:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "The checklist changed. Reload this page and fill every current check.",
                    "fields": [],
                },
            )
        tasks_by_id = {row["id"]: row for row in active}
        timestamp = now_iso()
        finalized = 1 if body.finalize else 0
        existing = conn.execute(
            "SELECT * FROM submissions WHERE track_id = ? AND check_date = ?",
            (body.track_id, check_date),
        ).fetchone()
        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO submissions (track_id, check_date, submitted_by, finalized, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (body.track_id, check_date, submitted_by, finalized, timestamp, timestamp),
            )
            submission_id = cursor.lastrowid
        else:
            submission_id = existing["id"]
            conn.execute(
                "UPDATE submissions SET submitted_by = ?, finalized = ?, updated_at = ? WHERE id = ?",
                (submitted_by, finalized, timestamp, submission_id),
            )
            conn.execute("DELETE FROM submission_items WHERE submission_id = ?", (submission_id,))

        for item in kept:
            task = tasks_by_id.get(item.task_id)
            if task is None:
                continue
            conn.execute(
                """
                INSERT INTO submission_items
                    (submission_id, task_id, task_title, status, comment, reference)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    submission_id,
                    task["id"],
                    task["title"],
                    item.status,
                    item.comment.strip(),
                    "" if item.status == "green" else item.reference.strip(),
                ),
            )
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        return submission_payload(conn, row)


@app.get("/api/board")
def board(
    date: str | None = None,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    check_date = parse_date(date or today_iso(), allow_future=True)
    if check_date > today_iso():
        raise HTTPException(status_code=400, detail="A future day cannot be opened.")
    with get_conn() as conn:
        scope, country = _place_http(conn, scope_id, country_id if country_ids is None else None)
        chosen = _view_countries(conn, scope, country_id, country_ids)
        tracks = list_tracks(
            conn,
            on_date=check_date,
            scope_id=scope["id"],
            country_id=None,
            country_ids=chosen,
        )
        cards = []
        summary = {"red": 0, "amber": 0, "green": 0, "missing": 0}
        check_counts = {"red": 0, "amber": 0, "green": 0}
        for track in tracks:
            submission = find_submission(conn, track["id"], check_date)
            is_final = bool(submission and submission["finalized"])
            overall = submission["overall"] if is_final else None
            if is_final:
                summary[overall] += 1
                counts = submission["counts"]
                for status in ("red", "amber", "green"):
                    check_counts[status] += counts[status]
            else:
                summary["missing"] += 1
                counts = submission["counts"] if submission else counts_for([])
            cards.append(
                {
                    **track,
                    "overall": overall,
                    "draft": bool(submission and not submission["finalized"]),
                    "counts": counts,
                    "submission": submission,
                }
            )
        return {
            "date": check_date,
            "scope": scope_out(scope),
            "country": None if country is None else country_out(country),
            "summary": summary,
            "check_counts": check_counts,
            "tracks": cards,
        }


def _like_term(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


SEARCH_MATCH = """
    FROM submission_items i
    JOIN submissions s ON s.id = i.submission_id
    JOIN tracks t ON t.id = s.track_id
    LEFT JOIN scopes sc ON sc.id = t.scope_id
    LEFT JOIN countries c ON c.id = t.country_id
    WHERE (
        lower(i.reference) LIKE ? ESCAPE '\\'
        OR lower(i.comment) LIKE ? ESCAPE '\\'
        OR lower(i.task_title) LIKE ? ESCAPE '\\'
        OR lower(s.submitted_by) LIKE ? ESCAPE '\\'
        OR lower(t.name) LIKE ? ESCAPE '\\'
        OR lower(COALESCE(c.name, '')) LIKE ? ESCAPE '\\'
    )
"""
EXPORT_LIMIT = 10000


def _search_place(scope, country, country_ids: list[int] | None = None) -> tuple[str, list]:
    extra = " AND t.scope_id = ?"
    params = [scope["id"]]
    if country_ids is not None:
        if not country_ids:
            extra += " AND 1 = 0"
        else:
            marks = ", ".join("?" for _ in country_ids)
            extra += f" AND t.country_id IN ({marks})"
            params.extend(country_ids)
    elif country is not None:
        extra += " AND t.country_id = ?"
        params.append(country["id"])
    elif not scope["uses_countries"]:
        extra += " AND t.country_id IS NULL"
    return extra, params


def _search_matches(
    q: str,
    limit: int,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
) -> dict:
    term = " ".join(q.split())
    if len(term) < 2:
        raise HTTPException(status_code=400, detail="Enter at least 2 characters.")
    bounded = max(1, min(int(limit), EXPORT_LIMIT))
    needle = _like_term(term)
    with get_conn() as conn:
        scope, country = _place_http(conn, scope_id, country_id if country_ids is None else None)
        chosen = _view_countries(conn, scope, country_id, country_ids)
        extra, extra_params = _search_place(scope, country, chosen)
        params = (needle, needle, needle, needle, needle, needle, *extra_params)
        total = conn.execute(f"SELECT COUNT(*) AS total {SEARCH_MATCH}{extra}", params).fetchone()["total"]
        rows = conn.execute(
            f"""
            SELECT t.name AS track_name, sc.name AS scope_name, c.name AS country_name,
                   s.track_id, s.check_date, s.submitted_by, s.finalized,
                   i.task_title, i.status, i.comment, i.reference
            {SEARCH_MATCH}{extra}
            ORDER BY s.check_date DESC, t.sort_order, i.id
            LIMIT ?
            """,
            (*params, bounded),
        ).fetchall()
        results = [
            {
                "track_id": row["track_id"],
                "track_name": row["track_name"],
                "scope_name": row["scope_name"] or "",
                "country_name": row["country_name"] or "",
                "check_date": row["check_date"],
                "submitted_by": row["submitted_by"],
                "finalized": bool(row["finalized"]),
                "task_title": row["task_title"],
                "status": row["status"],
                "comment": row["comment"],
                "reference": row["reference"] or "",
            }
            for row in rows
        ]
        return {
            "q": term,
            "total": total,
            "shown": len(results),
            "export_limit": EXPORT_LIMIT,
            "results": results,
        }


@app.get("/api/search")
def search(
    q: str = "",
    limit: int = Query(default=50, ge=1, le=100),
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    return _search_matches(q, limit, scope_id, country_id, country_ids)


def _history_country_sql(country_key: int | None, chosen: list[int] | None) -> tuple[str, list]:
    if chosen is None:
        if country_key is None:
            return " AND t.country_id IS NULL", []
        return " AND t.country_id = ?", [country_key]
    if not chosen:
        return " AND 1 = 0", []
    marks = ", ".join("?" for _ in chosen)
    return f" AND t.country_id IN ({marks})", list(chosen)


@app.get("/api/history")
def history(
    days: int = Query(default=30, ge=7, le=90),
    end: str | None = None,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    end_date = parse_date(end or today_iso(), allow_future=True)
    if end_date > today_iso():
        raise HTTPException(status_code=400, detail="A future day cannot be opened.")
    end_value = datetime.strptime(end_date, "%Y-%m-%d").date()
    dates = [(end_value - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    start = dates[0]
    with get_conn() as conn:
        scope, country = _place_http(conn, scope_id, country_id if country_ids is None else None)
        chosen = _view_countries(conn, scope, country_id, country_ids)
        country_key = None if country is None else country["id"]
        country_sql, country_params = _history_country_sql(country_key, chosen)
        rows = conn.execute(
            f"""
            SELECT s.track_id, s.check_date, i.status
            FROM submissions s
            JOIN submission_items i ON i.submission_id = s.id
            JOIN tracks t ON t.id = s.track_id
            WHERE s.check_date BETWEEN ? AND ?
              AND s.finalized = 1
              AND t.scope_id = ?
              {country_sql}
            """,
            (start, end_date, scope["id"], *country_params),
        ).fetchall()
        grouped: dict[tuple[int, str], list[str]] = {}
        for row in rows:
            grouped.setdefault((row["track_id"], row["check_date"]), []).append(row["status"])
        tracks = []
        for track in list_tracks(
            conn,
            between=(start, end_date),
            scope_id=scope["id"],
            country_id=None,
            country_ids=chosen,
        ):
            tracks.append(
                {
                    "id": track["id"],
                    "name": track["name"],
                    "country_id": track.get("country_id"),
                    "days": [
                        {
                            "date": day,
                            "overall": overall_for(grouped.get((track["id"], day), [])),
                        }
                        for day in dates
                    ],
                }
            )
        return {
            "dates": dates,
            "scope": scope_out(scope),
            "country": None if country is None else country_out(country),
            "tracks": tracks,
        }


class ItsmIn(BaseModel):
    base_url: str
    token: str | None = None
    username: str | None = None
    password: str | None = None
    clear_secret: bool = False


def _import_rows(conn, rows: list[dict], scope, country_id: int | None) -> dict:
    created_tracks = 0
    created_checks = 0
    updated_checks = 0
    errors = []
    for record in rows:
        try:
            track_name = clean_title(record.get("track", ""), "Track name")
            title = clean_title(record.get("title", ""), "Check title")
            guidance = clean_guidance(record.get("guidance", ""))
        except HTTPException as exc:
            errors.append({"row": record.get("row"), "message": exc.detail})
            continue
        order = record.get("order") or ""
        sort_order = None
        if order:
            try:
                number = int(float(order))
            except ValueError:
                errors.append({"row": record.get("row"), "message": "Order must be a whole number from 1 to 99."})
                continue
            if number < 1 or number > 99:
                errors.append({"row": record.get("row"), "message": "Order must be a whole number from 1 to 99."})
                continue
            sort_order = number * 10
        track = conn.execute(
            """
            SELECT * FROM tracks
            WHERE scope_id = ? AND COALESCE(country_id, 0) = ? AND lower(name) = lower(?)
            """,
            (scope["id"], country_id or 0, track_name),
        ).fetchone()
        if track is None:
            next_order = conn.execute(
                """
                SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM tracks
                WHERE scope_id = ? AND COALESCE(country_id, 0) = ?
                """,
                (scope["id"], country_id or 0),
            ).fetchone()["n"]
            cursor = conn.execute(
                """
                INSERT INTO tracks (scope_id, country_id, slug, name, sort_order, active)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (
                    scope["id"],
                    country_id,
                    unique_slug(conn, slugify(track_name), scope["id"], country_id),
                    track_name,
                    next_order,
                ),
            )
            track_id = cursor.lastrowid
            created_tracks += 1
        else:
            track_id = track["id"]
            if not track["active"]:
                conn.execute("UPDATE tracks SET active = 1 WHERE id = ?", (track_id,))
        existing = conn.execute(
            "SELECT * FROM tasks WHERE track_id = ? AND lower(title) = lower(?)",
            (track_id, title),
        ).fetchone()
        if sort_order is None:
            sort_order = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) + 10 AS n FROM tasks WHERE track_id = ?",
                (track_id,),
            ).fetchone()["n"]
        if existing is None:
            conn.execute(
                """
                INSERT INTO tasks (track_id, title, guidance, sort_order, active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (track_id, title, guidance, sort_order),
            )
            created_checks += 1
        else:
            conn.execute(
                "UPDATE tasks SET title = ?, guidance = ?, sort_order = ?, active = 1 WHERE id = ?",
                (title, guidance, sort_order, existing["id"]),
            )
            updated_checks += 1
    return {
        "created_tracks": created_tracks,
        "created_checks": created_checks,
        "updated_checks": updated_checks,
        "errors": errors,
    }


@app.post("/api/tasks/import")
async def import_tasks(
    request: Request,
    file: UploadFile = File(...),
    scope_id: int | None = Form(None),
    country_id: int | None = Form(None),
):
    require_admin(request)
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=422, detail="The file must be 2 MB or smaller.")
    try:
        rows = parse_task_file(file.filename or "", raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with get_conn() as conn:
        scope, country_id = _place_for_write(conn, scope_id, country_id)
        return _import_rows(conn, rows, scope, country_id)


def _file(content: bytes, filename: str, media_type: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _xlsx(content: bytes, filename: str) -> Response:
    return _file(
        content,
        filename,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _pdf(content: bytes, filename: str) -> Response:
    return _file(content, filename, "application/pdf")


def _pptx(content: bytes, filename: str) -> Response:
    return _file(
        content,
        filename,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


def _report_format(fmt: str) -> str:
    if fmt not in {"xlsx", "pdf"}:
        raise HTTPException(status_code=400, detail="Choose an Excel or PDF report.")
    return fmt


@app.get("/api/reports/day")
def report_day(
    date: str | None = None,
    format: str = "xlsx",
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    payload = board(date, scope_id, country_id, country_ids)
    if format == "pptx":
        return _pptx(management_slides(payload), report_filename("day", payload["date"], "pptx"))
    chosen = _report_format(format)
    if chosen == "pdf":
        return _pdf(pdf_report(f"Daily Health {payload['date']}", day_sections(payload)), report_filename("day", payload["date"], "pdf"))
    return _xlsx(day_workbook(payload), report_filename("day", payload["date"]))


@app.get("/api/reports/history")
def report_history(
    days: int = Query(default=30, ge=7, le=90),
    end: str | None = None,
    format: str = "xlsx",
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    chosen = _report_format(format)
    payload = history(days, end, scope_id, country_id, country_ids)
    stamp = payload["dates"][-1]
    if chosen == "pdf":
        return _pdf(pdf_report(f"Daily Health history to {stamp}", history_sections(payload)), report_filename("history", stamp, "pdf"))
    return _xlsx(history_workbook(payload), report_filename("history", stamp))


@app.get("/api/reports/search")
def report_search(
    q: str = "",
    format: str = "xlsx",
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    chosen = _report_format(format)
    payload = _search_matches(q, EXPORT_LIMIT, scope_id, country_id, country_ids)
    stamp = today_iso()
    title = f"Daily Health search {payload['q']}"
    if chosen == "pdf":
        return _pdf(pdf_report(title, search_sections(payload)), report_filename("search", stamp, "pdf"))
    return _xlsx(search_workbook(payload), report_filename("search", stamp))


class MailIn(BaseModel):
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    from_address: str = ""
    use_tls: bool = True
    recipients: str = ""


class EmailReportIn(BaseModel):
    kind: str
    to: str
    date: str | None = None
    days: int = 30
    q: str = ""
    scope_id: int | None = None
    country_id: int | None = None
    country_ids: str | None = None


def _recipient_list(value: str) -> list[str]:
    found = []
    seen = set()
    for part in re.split(r"[\s,;]+", value.strip()):
        if not part:
            continue
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", part):
            raise HTTPException(status_code=422, detail=f"Enter a valid recipient address: {part}")
        key = part.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(part)
    if len(found) > 20:
        raise HTTPException(status_code=422, detail="Save up to 20 recipients.")
    return found


def _mail_settings(conn) -> dict:
    port_text = get_setting(conn, "smtp_port") or "587"
    try:
        port = int(port_text)
    except ValueError:
        port = 587
    stored = get_setting(conn, "smtp_recipients") or ""
    return {
        "host": (get_setting(conn, "smtp_host") or "").strip(),
        "port": port,
        "username": get_setting(conn, "smtp_username") or "",
        "password": get_setting(conn, "smtp_password") or "",
        "from_address": (get_setting(conn, "smtp_from") or "").strip(),
        "use_tls": (get_setting(conn, "smtp_tls") or "1") != "0",
        "recipients": [part for part in stored.splitlines() if part.strip()],
    }


def _public_mail(saved: dict) -> dict:
    return {
        "host": saved["host"],
        "port": saved["port"],
        "username": saved["username"],
        "from_address": saved["from_address"],
        "use_tls": saved["use_tls"],
        "recipients": saved["recipients"],
        "has_password": bool(saved["password"]),
        "configured": bool(saved["host"] and saved["from_address"]),
    }


@app.get("/api/mail")
def mail_view():
    with get_conn() as conn:
        return _public_mail(_mail_settings(conn))


@app.put("/api/mail")
def update_mail(body: MailIn, request: Request):
    require_admin(request)
    host = body.host.strip()
    sender = body.from_address.strip()
    if host and (" " in host or len(host) > 253):
        raise HTTPException(status_code=422, detail="Enter a mail server host name.")
    if not 1 <= body.port <= 65535:
        raise HTTPException(status_code=422, detail="Mail server port must be between 1 and 65535.")
    if sender and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", sender):
        raise HTTPException(status_code=422, detail="Enter a valid From address.")
    with get_conn() as conn:
        set_setting(conn, "smtp_host", host)
        set_setting(conn, "smtp_port", str(body.port))
        set_setting(conn, "smtp_username", body.username.strip())
        set_setting(conn, "smtp_from", sender)
        set_setting(conn, "smtp_tls", "1" if body.use_tls else "0")
        if body.password:
            set_setting(conn, "smtp_password", body.password)
        elif not host:
            set_setting(conn, "smtp_password", "")
        set_setting(conn, "smtp_recipients", "\n".join(_recipient_list(body.recipients)))
        saved = _mail_settings(conn)
        return _public_mail(saved)


def _report_pair(
    kind: str,
    day: str | None,
    days: int,
    query: str,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: str | None = None,
):
    if kind == "day":
        payload = board(day, scope_id, country_id, country_ids)
        stamp = payload["date"]
        title = f"Daily Health {stamp}"
        return stamp, title, day_workbook(payload), pdf_report(title, day_sections(payload)), None
    if kind == "history":
        payload = history(days, day, scope_id, country_id, country_ids)
        stamp = payload["dates"][-1]
        title = f"Daily Health history to {stamp}"
        return stamp, title, history_workbook(payload), pdf_report(title, history_sections(payload)), None
    if kind == "search":
        payload = _search_matches(query, EXPORT_LIMIT, scope_id, country_id, country_ids)
        stamp = today_iso()
        title = f"Daily Health search {payload['q']}"
        return stamp, title, search_workbook(payload), pdf_report(title, search_sections(payload)), None
    if kind == "unfiled":
        payload = board(day, scope_id, country_id, country_ids)
        if not unfiled_rows(payload):
            raise HTTPException(status_code=422, detail="Every track is submitted for this day.")
        stamp = payload["date"]
        title = f"Daily Health tracks still open {stamp}"
        return stamp, title, unfiled_workbook(payload), pdf_report(title, unfiled_sections(payload)), unfiled_message(payload)
    raise HTTPException(status_code=400, detail="Choose a day, history, search, or unfiled report.")


@app.post("/api/reports/email")
def email_report(body: EmailReportIn, request: Request):
    require_user(request)
    recipient = body.to.strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", recipient):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if body.kind == "history" and not 7 <= body.days <= 90:
        raise HTTPException(status_code=422, detail="History email covers 7 to 90 days.")
    with get_conn() as conn:
        settings = _mail_settings(conn)
    if not settings["host"] or not settings["from_address"]:
        raise HTTPException(status_code=422, detail="An admin needs to save the mail server on the Admin page.")
    allowed = {item.lower() for item in settings["recipients"]}
    if recipient.lower() not in allowed:
        raise HTTPException(status_code=422, detail="Choose a recipient saved on the Admin page.")
    stamp, title, workbook, document, message = _report_pair(
        body.kind, body.date, body.days, body.q, body.scope_id, body.country_id, body.country_ids
    )
    attachments = [
        (report_filename(body.kind, stamp), workbook, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        (report_filename(body.kind, stamp, "pdf"), document, "application/pdf"),
    ]
    try:
        deliver(settings, recipient, title, attachments, message)
    except (OSError, smtplib.SMTPException) as exc:
        raise HTTPException(status_code=502, detail="The report could not be emailed.") from exc
    return {"sent": True, "to": recipient}


def _itsm_settings(conn) -> dict:
    return {
        "base_url": get_setting(conn, "itsm_base_url") or "",
        "token": get_setting(conn, "itsm_token") or "",
        "username": get_setting(conn, "itsm_username") or "",
        "password": get_setting(conn, "itsm_password") or "",
    }


@app.get("/api/itsm")
def itsm_view():
    with get_conn() as conn:
        settings = _itsm_settings(conn)
    empty = {"incidents": 0, "requests": 0, "priority_one": 0}
    if not settings["base_url"]:
        return {
            "configured": False,
            "base_url": "",
            "username": "",
            "has_secret": False,
            "summary": empty,
            "incidents": [],
            "requests": [],
        }
    try:
        payload = itsm_dashboard(
            settings["base_url"],
            settings["token"],
            settings["username"],
            settings["password"],
        )
    except ItsmError as exc:
        payload = {
            "configured": True,
            "base_url": settings["base_url"],
            "summary": empty,
            "incidents": [],
            "requests": [],
            "error": str(exc),
        }
    payload["username"] = settings["username"]
    payload["has_secret"] = bool(settings["token"] or settings["password"])
    return payload


@app.put("/api/itsm")
def update_itsm(body: ItsmIn, request: Request):
    require_admin(request)
    try:
        base_url = clean_base_url(body.base_url)
    except ItsmError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with get_conn() as conn:
        set_setting(conn, "itsm_base_url", base_url)
        username = " ".join((body.username or "").split())
        if body.clear_secret:
            delete_setting(conn, "itsm_token")
            delete_setting(conn, "itsm_password")
        elif body.token is not None and body.token.strip():
            set_setting(conn, "itsm_token", body.token.strip())
            delete_setting(conn, "itsm_password")
        elif body.password is not None and body.password.strip():
            set_setting(conn, "itsm_password", body.password.strip())
            delete_setting(conn, "itsm_token")
        if username:
            set_setting(conn, "itsm_username", username)
        elif body.token and body.token.strip():
            delete_setting(conn, "itsm_username")
        saved = _itsm_settings(conn)
    return {
        "configured": True,
        "base_url": saved["base_url"],
        "username": saved["username"],
        "has_secret": bool(saved["token"] or saved["password"]),
    }


class DatabaseIn(BaseModel):
    engine: str
    host: str | None = None
    port: int | None = None
    name: str | None = None
    user: str | None = None
    password: str | None = None
    sslmode: str | None = None


@app.get("/api/database")
def database_status(request: Request):
    require_admin(request)
    return public_config()


@app.put("/api/database")
def update_database(body: DatabaseIn, request: Request):
    require_admin(request)
    if body.engine == "sqlite":
        write_config({"engine": "sqlite"})
        return public_config()
    if body.engine != "postgres":
        raise HTTPException(status_code=422, detail="Choose the built-in database or Postgres.")
    try:
        cfg = check_postgres_fields(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        conn = connect_postgres(cfg)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Could not connect to that Postgres database. Check the host, port, name, user, and password.",
        ) from exc
    try:
        conn.executescript(PG_SCHEMA)
        copied = copy_sqlite_into(conn)
        migrate_scopes(conn)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise HTTPException(
            status_code=422,
            detail="Connected, but the database could not be prepared.",
        ) from exc
    finally:
        conn.close()
    write_config(cfg)
    result = public_config()
    result["copied"] = copied
    return result


def static_version() -> str:
    digest = hashlib.sha256()
    for name in ("app.js", "styles.css"):
        digest.update((STATIC_DIR / name).read_bytes())
    return digest.hexdigest()[:12]


@app.get("/")
def index():
    version = static_version()
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("/static/styles.css", f"/static/styles.css?v={version}")
    html = html.replace("/static/app.js", f"/static/app.js?v={version}")
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
