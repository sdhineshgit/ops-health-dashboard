import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "health.db"))
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-pass")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    with TestClient(app) as test_client:
        yield test_client


def login(client):
    response = client.post("/api/login", json={"username": "admin", "password": "test-admin-pass"})
    assert response.status_code == 200
    assert response.json()["admin"] is True


def track_id(client, name):
    tracks = client.get("/api/tracks").json()
    return next(track["id"] for track in tracks if track["name"] == name)


def submit(
    client,
    name,
    status="green",
    comment="",
    submitted_by="Priya",
    day=None,
    overrides=None,
    reference="",
):
    login(client)
    day = day or client.get("/api/meta").json()["today"]
    selected = track_id(client, name)
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    items = []
    for index, task in enumerate(tasks):
        item_status = status
        item_comment = comment
        item_reference = reference
        if overrides and index in overrides:
            item_status = overrides[index]["status"]
            item_comment = overrides[index].get("comment", "")
            item_reference = overrides[index].get("reference", reference)
        items.append(
            {
                "task_id": task["id"],
                "status": item_status,
                "comment": item_comment,
                "reference": item_reference,
            }
        )
    response = client.post(
        "/api/submissions",
        json={
            "track_id": selected,
            "check_date": day,
            "submitted_by": submitted_by,
            "items": items,
        },
    )
    return response


def test_seed_tracks_and_home(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    names = [track["name"] for track in client.get("/api/tracks").json()]
    assert names == ["Windows", "VMware", "Storage", "Backup", "Database", "Linux"]
    page = client.get("/")
    assert page.status_code == 200
    assert "Daily Health" in page.text
    assert "/static/app.js?v=" in page.text
    assert "/static/styles.css?v=" in page.text
    assert page.headers["cache-control"] == "no-store"
    tasks = client.get("/api/tasks", params={"track_id": track_id(client, "Backup")}).json()
    assert len(tasks) == 5


def test_green_submission_rolls_up(client):
    saved = submit(client, "Linux")
    assert saved.status_code == 200
    body = saved.json()
    assert body["overall"] == "green"
    assert body["counts"] == {"red": 0, "amber": 0, "green": 5}

    board = client.get("/api/board").json()
    linux = next(track for track in board["tracks"] if track["name"] == "Linux")
    assert linux["overall"] == "green"
    assert board["summary"] == {"red": 0, "amber": 0, "green": 1, "missing": 5}


def test_amber_and_red_require_a_real_comment(client):
    missing = submit(client, "Windows", status="green", overrides={0: {"status": "amber", "comment": ""}})
    assert missing.status_code == 422
    assert missing.json()["detail"]["fields"][0]["field"] == "comment"

    placeholder = submit(client, "Windows", status="green", overrides={0: {"status": "red", "comment": "N/A"}})
    assert placeholder.status_code == 422

    saved = submit(
        client,
        "Windows",
        status="green",
        overrides={1: {"status": "amber", "comment": "Two hosts are low on disk", "reference": "INC0012345"}},
    )
    assert saved.status_code == 200
    assert saved.json()["overall"] == "amber"

    red = submit(
        client,
        "Windows",
        status="amber",
        comment="Replica lag is climbing",
        reference="SR123456",
        overrides={0: {"status": "red", "comment": "Domain controller DC1 is down", "reference": "RITM0012345"}},
    )
    assert red.status_code == 200
    assert red.json()["overall"] == "red"
    assert red.json()["submitted_by"] == "Priya"


def test_reference_required_for_amber_and_red_but_not_green(client):
    missing = submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit",
        reference="",
    )
    assert missing.status_code == 422
    assert missing.json()["detail"]["fields"][0]["field"] == "reference"

    punctuation = submit(
        client,
        "Linux",
        status="red",
        comment="Primary array is offline",
        reference="---",
    )
    assert punctuation.status_code == 422

    short = submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit",
        reference="ab",
    )
    assert short.status_code == 422

    too_long = submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit",
        reference="INC" + ("1" * 40),
    )
    assert too_long.status_code == 422

    for ticket in ("INC0012345", "SR123456", "RITM0012345", "A12"):
        saved = submit(
            client,
            "Linux",
            status="amber",
            comment="Queue depth is above the limit",
            reference=ticket,
        )
        assert saved.status_code == 200
        assert all(item["reference"] == ticket for item in saved.json()["items"])

    ignored = submit(client, "Storage", reference="INC0012345")
    assert ignored.status_code == 200
    assert all(item["reference"] == "" for item in ignored.json()["items"])

    green = submit(client, "VMware")
    assert green.status_code == 200
    assert all(item["reference"] == "" for item in green.json()["items"])


def test_legacy_database_gains_reference_column(tmp_path, monkeypatch):
    import sqlite3

    from app.db import find_submission, get_conn, init_db

    path = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_PATH", str(path))
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE tracks (
            id INTEGER PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY,
            track_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            guidance TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE submissions (
            id INTEGER PRIMARY KEY,
            track_id INTEGER NOT NULL,
            check_date TEXT NOT NULL,
            submitted_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (track_id, check_date)
        );
        CREATE TABLE submission_items (
            id INTEGER PRIMARY KEY,
            submission_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            task_title TEXT NOT NULL,
            status TEXT NOT NULL,
            comment TEXT NOT NULL DEFAULT '',
            UNIQUE (submission_id, task_id)
        );
        CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        INSERT INTO tracks (slug, name, sort_order, active) VALUES ('linux', 'Linux', 1, 1);
        INSERT INTO tasks (track_id, title, guidance, sort_order, active)
            VALUES (1, 'Host availability', 'Production hosts are reachable.', 10, 1);
        INSERT INTO submissions (track_id, check_date, submitted_by, created_at, updated_at)
            VALUES (1, '2026-01-01', 'Priya', '2026-01-01T09:00:00', '2026-01-01T09:00:00');
        INSERT INTO submission_items (submission_id, task_id, task_title, status, comment)
            VALUES (1, 1, 'Host availability', 'green', '');
        """
    )
    conn.commit()
    conn.close()

    init_db()
    with get_conn() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(submission_items)")}
        assert "reference" in columns
        saved = find_submission(conn, 1, "2026-01-01")
    assert saved["items"][0]["reference"] == ""
    assert saved["items"][0]["comment"] == ""


def test_name_future_date_and_checklist_mismatch(client):
    nameless = submit(client, "Storage", submitted_by=" ")
    assert nameless.status_code == 422

    future = submit(client, "Storage", day="2999-01-01")
    assert future.status_code == 400

    selected = track_id(client, "Storage")
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    login(client)
    partial = client.post(
        "/api/submissions",
        json={
            "track_id": selected,
            "check_date": client.get("/api/meta").json()["today"],
            "submitted_by": "Priya",
            "items": [{"task_id": tasks[0]["id"], "status": "green", "comment": ""}],
        },
    )
    assert partial.status_code == 422
    assert "checklist" in partial.json()["detail"]["message"].lower()


def test_past_day_cannot_be_changed(client):
    past = submit(client, "Windows", day="2020-01-01")
    assert past.status_code == 400
    assert "past" in past.json()["detail"].lower()

    selected = track_id(client, "Windows")
    today = client.get("/api/meta").json()["today"]
    client.post("/api/logout")
    closed = client.get("/api/entry", params={"track_id": selected, "date": "2020-01-01"})
    assert closed.status_code == 200
    assert closed.json()["editable"] is False
    current = client.get("/api/entry", params={"track_id": selected, "date": today})
    assert current.json()["editable"] is True
    assert current.json()["can_edit"] is False


def test_history_country_sql_avoids_null_parameter_for_postgres():
    from app.main import _history_country_sql

    sql, params = _history_country_sql(None, None)
    assert sql == " AND t.country_id IS NULL"
    assert params == []
    assert "? IS NULL" not in sql
    assert "%s IS NULL" not in sql
    assert None not in params

    sql_id, params_id = _history_country_sql(7, None)
    assert sql_id == " AND t.country_id = ?"
    assert params_id == [7]

    sql_empty, params_empty = _history_country_sql(None, [])
    assert sql_empty == " AND 1 = 0"
    assert params_empty == []

    sql_in, params_in = _history_country_sql(None, [2, 3])
    assert sql_in == " AND t.country_id IN (?, ?)"
    assert params_in == [2, 3]


def test_history_shows_today(client):
    today = client.get("/api/meta").json()["today"]
    assert submit(
        client,
        "Database",
        overrides={2: {"status": "red", "comment": "Log volume is full", "reference": "INC0098765"}},
    ).status_code == 200
    history = client.get("/api/history", params={"days": 7, "end": today}).json()
    database = next(track for track in history["tracks"] if track["name"] == "Database")
    assert database["days"][-1] == {"date": today, "overall": "red"}
    assert database["days"][0]["overall"] is None

    entry = client.get("/api/entry", params={"track_id": track_id(client, "Database"), "date": today}).json()
    assert entry["submission"]["overall"] == "red"
    assert any(item["status"] == "red" for item in entry["submission"]["items"])


def test_hidden_check_is_not_required_on_next_save(client):
    login(client)
    selected = track_id(client, "VMware")
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    hidden = client.patch(f"/api/tasks/{tasks[-1]['id']}", json={"active": False})
    assert hidden.status_code == 200
    saved = submit(client, "VMware")
    assert saved.status_code == 200
    assert saved.json()["counts"]["green"] == 4
    active = client.get("/api/tasks", params={"track_id": selected}).json()
    assert len(active) == 4
    including_hidden = client.get(
        "/api/tasks",
        params={"track_id": selected, "include_inactive": True},
    ).json()
    assert len(including_hidden) == 5


def test_reorder_and_add_check(client):
    login(client)
    selected = track_id(client, "Linux")
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    moved = client.patch(f"/api/tasks/{tasks[1]['id']}", json={"move": "up"})
    assert moved.status_code == 200
    again = client.get("/api/tasks", params={"track_id": selected}).json()
    assert [task["id"] for task in again[:2]] == [tasks[1]["id"], tasks[0]["id"]]

    created = client.post(
        "/api/tasks",
        json={
            "track_id": selected,
            "title": "Certificate expiry",
            "guidance": "TLS certificates are inside the renewal window.",
        },
    )
    assert created.status_code == 201
    titles = [task["title"] for task in client.get("/api/tasks", params={"track_id": selected}).json()]
    assert titles[-1] == "Certificate expiry"


def test_admin_login_gates_track_and_task_changes(client):
    assert client.get("/api/session").json()["admin"] is False
    blocked = client.post("/api/tracks", json={"name": "Network"})
    assert blocked.status_code == 401
    wrong = client.post("/api/login", json={"username": "admin", "password": "nope"})
    assert wrong.status_code == 401

    login(client)
    created = client.post("/api/tracks", json={"name": "Network"})
    assert created.status_code == 201
    removed = client.delete(f"/api/tracks/{created.json()['id']}")
    assert removed.status_code == 200
    assert removed.json()["kept_history"] is False
    assert "Network" not in [track["name"] for track in client.get("/api/tracks").json()]

    logged_out = client.post("/api/logout")
    assert logged_out.status_code == 200
    assert client.post("/api/tasks", json={"track_id": 1, "title": "Should fail", "guidance": ""}).status_code == 401


def test_viewing_stays_open_and_filing_needs_login(client):
    today = client.get("/api/meta").json()["today"]
    selected = track_id(client, "Linux")
    assert client.get("/api/board").status_code == 200
    assert client.get("/api/history", params={"days": 7}).status_code == 200
    assert client.get("/api/search", params={"q": "Linux"}).status_code == 200
    assert client.get("/api/itsm").status_code == 200
    entry = client.get("/api/entry", params={"track_id": selected, "date": today})
    assert entry.status_code == 200
    assert entry.json()["can_edit"] is False
    blocked = client.post(
        "/api/submissions",
        json={
            "track_id": selected,
            "check_date": today,
            "submitted_by": "Priya",
            "items": [],
        },
    )
    assert blocked.status_code == 401
    assert client.post("/api/reports/email", json={"kind": "day", "to": "ops@example.com"}).status_code == 401

    login(client)
    created = client.post(
        "/api/users",
        json={"username": "priya", "password": "local-user-pass", "role": "user"},
    )
    assert created.status_code == 201
    client.post("/api/logout")
    signed = client.post("/api/login", json={"username": "priya", "password": "local-user-pass"})
    assert signed.status_code == 200
    assert signed.json()["role"] == "user"
    opened = client.get("/api/entry", params={"track_id": selected, "date": today})
    assert opened.json()["can_edit"] is True
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    saved = client.post(
        "/api/submissions",
        json={
            "track_id": selected,
            "check_date": today,
            "submitted_by": "Priya",
            "items": [
                {"task_id": task["id"], "status": "green", "comment": "", "reference": ""}
                for task in tasks
            ],
        },
    )
    assert saved.status_code == 200
    client.post("/api/logout")
    viewed = client.get("/api/entry", params={"track_id": selected, "date": today})
    assert viewed.status_code == 200
    assert viewed.json()["submission"]["submitted_by"] == "Priya"
    assert viewed.json()["can_edit"] is False


def test_removed_track_stays_in_history(client):
    login(client)
    assert submit(client, "Backup").status_code == 200
    selected = track_id(client, "Backup")
    removed = client.delete(f"/api/tracks/{selected}")
    assert removed.status_code == 200
    assert removed.json()["kept_history"] is True
    names = [track["name"] for track in client.get("/api/tracks").json()]
    assert "Backup" not in names
    history = client.get("/api/history", params={"days": 7}).json()
    assert any(track["name"] == "Backup" for track in history["tracks"])
    assert client.get("/api/entry", params={"track_id": selected}).status_code == 404


def test_admin_can_set_logo_and_banner_colour(client):
    branding = client.get("/api/branding")
    assert branding.status_code == 200
    assert branding.json() == {"banner_color": "#1f3d36", "has_logo": False}
    assert client.put("/api/branding", json={"banner_color": "#112233"}).status_code == 401

    login(client)
    rejected = client.put("/api/branding", json={"banner_color": "blue"})
    assert rejected.status_code == 422
    png = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    saved = client.put("/api/branding", json={"banner_color": "#0B3D91", "logo_data_url": png})
    assert saved.status_code == 200
    assert saved.json() == {"banner_color": "#0b3d91", "has_logo": True}
    logo = client.get("/api/branding/logo")
    assert logo.status_code == 200
    assert logo.headers["content-type"].startswith("image/png")
    assert logo.content.startswith(b"\x89PNG")

    removed = client.put("/api/branding", json={"remove_logo": True})
    assert removed.json()["has_logo"] is False
    assert client.get("/api/branding/logo").status_code == 404


def test_admin_can_publish_scrolling_notice(client):
    empty = client.get("/api/notice")
    assert empty.status_code == 200
    assert empty.json() == {"enabled": False, "kind": "news", "text": ""}
    assert client.put("/api/notice", json={"enabled": True, "kind": "news", "text": "Tonight"}).status_code == 401
    login(client)
    missing = client.put("/api/notice", json={"enabled": True, "kind": "maintenance", "text": "  "})
    assert missing.status_code == 422
    saved = client.put(
        "/api/notice",
        json={"enabled": True, "kind": "maintenance", "text": "Database work tonight from 22:00."},
    )
    assert saved.status_code == 200
    assert saved.json() == {
        "enabled": True,
        "kind": "maintenance",
        "text": "Database work tonight from 22:00.",
    }
    client.post("/api/logout")
    public = client.get("/api/notice")
    assert public.json()["text"] == "Database work tonight from 22:00."
    session = client.get("/api/session")
    assert session.json()["display_name"] == ""


def test_add_track_and_reject_duplicate(client):
    login(client)
    created = client.post("/api/tracks", json={"name": "Network"})
    assert created.status_code == 201
    duplicate = client.post("/api/tracks", json={"name": "network"})
    assert duplicate.status_code == 409
    board = client.get("/api/board").json()
    assert [track["name"] for track in board["tracks"]][-1] == "Network"
    assert board["summary"]["missing"] == 7


def _task_workbook():
    from io import BytesIO

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Task list"
    sheet.append(["Track", "Check title", "What good looks like", "Order"])
    sheet.append(["Network", "Circuit health", "Core links are up.", 1])
    sheet.append(["Windows", "Directory and core services", "Domain services answer.", 1])
    sheet.append(["", "", "", ""])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_admin_can_import_task_list(client):
    blocked = client.post(
        "/api/tasks/import",
        files={"file": ("tasks.xlsx", _task_workbook(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert blocked.status_code == 401
    login(client)
    imported = client.post(
        "/api/tasks/import",
        files={"file": ("tasks.xlsx", _task_workbook(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert imported.status_code == 200
    body = imported.json()
    assert body["created_tracks"] == 1
    assert body["created_checks"] == 1
    assert body["updated_checks"] == 1
    names = [track["name"] for track in client.get("/api/tracks").json()]
    assert "Network" in names
    windows = client.get("/api/tasks", params={"track_id": track_id(client, "Windows")}).json()
    directory = next(task for task in windows if task["title"] == "Directory and core services")
    assert directory["guidance"] == "Domain services answer."


def test_day_report_downloads(client):
    assert submit(client, "Linux").status_code == 200
    report = client.get("/api/reports/day")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    from io import BytesIO

    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(report.content))
    rows = list(workbook["Tracks"].iter_rows(values_only=True))
    assert rows[0][1] == "Track"
    assert any(row[1] == "Linux" and row[2] == "green" for row in rows[1:])
    board = client.get("/api/board").json()
    assert board["check_counts"]["green"] == 5


def test_database_choice_keeps_the_password_off_the_page(client):
    assert client.get("/api/database").status_code == 401
    login(client)
    current = client.get("/api/database")
    assert current.status_code == 200
    assert current.json()["engine"] == "sqlite"
    rejected = client.put(
        "/api/database",
        json={
            "engine": "postgres",
            "host": "127.0.0.1",
            "port": 1,
            "name": "health",
            "user": "health",
            "password": "secret-db",
            "sslmode": "disable",
        },
    )
    assert rejected.status_code == 422
    assert "secret-db" not in rejected.text
    assert client.get("/api/database").json()["engine"] == "sqlite"
    builtin = client.put("/api/database", json={"engine": "sqlite"})
    assert builtin.status_code == 200
    assert builtin.json()["engine"] == "sqlite"
    assert "password" not in builtin.json()


def test_itsm_settings_stay_secret_and_reject_bad_addresses(client, monkeypatch):
    assert client.get("/api/itsm").json()["configured"] is False
    assert client.put("/api/itsm", json={"base_url": "https://itsm.example.com", "token": "secret-token"}).status_code == 401
    login(client)
    rejected = client.put("/api/itsm", json={"base_url": "file:///etc/passwd", "token": "secret-token"})
    assert rejected.status_code == 422
    saved = client.put("/api/itsm", json={"base_url": "https://itsm.example.com", "token": "secret-token"})
    assert saved.status_code == 200
    assert saved.json()["has_secret"] is True
    assert "secret-token" not in saved.text

    def fake_fetch(url, headers, timeout=12):
        assert headers["Authorization"] == "Bearer secret-token"
        if url.startswith("https://itsm.example.com/api/now/table/incident"):
            return {"result": [{"number": "INC001", "short_description": "Mail down", "state": "New", "priority": "1", "sys_updated_on": "2026-10-20"}]}
        return {"result": [{"number": "RITM001", "short_description": "Laptop", "state": "Open", "priority": "3", "sys_updated_on": "2026-10-20"}]}

    monkeypatch.setattr("app.itsm.fetch_json", fake_fetch)
    dashboard = client.get("/api/itsm").json()
    assert dashboard["summary"] == {"incidents": 1, "requests": 1, "priority_one": 1}
    assert dashboard["incidents"][0]["number"] == "INC001"
    assert "secret-token" not in client.get("/api/itsm").text


def test_draft_can_omit_required_details_until_submit(client):
    login(client)
    day = client.get("/api/meta").json()["today"]
    selected = track_id(client, "Linux")
    tasks = client.get("/api/tasks", params={"track_id": selected}).json()
    draft = client.post(
        "/api/submissions",
        json={
            "track_id": selected,
            "check_date": day,
            "submitted_by": "",
            "finalize": False,
            "items": [
                {"task_id": tasks[0]["id"], "status": "amber", "comment": "", "reference": ""},
            ],
        },
    )
    assert draft.status_code == 200
    assert draft.json()["finalized"] is False
    assert draft.json()["items"] == [
        {
            "task_id": tasks[0]["id"],
            "task_title": tasks[0]["title"],
            "status": "amber",
            "comment": "",
            "reference": "",
        }
    ]

    board = client.get("/api/board").json()
    linux = next(track for track in board["tracks"] if track["name"] == "Linux")
    assert linux["draft"] is True
    assert linux["overall"] is None
    assert board["summary"] == {"red": 0, "amber": 0, "green": 0, "missing": 6}

    entry = client.get("/api/entry", params={"track_id": selected, "date": day}).json()
    assert entry["submission"]["finalized"] is False
    assert entry["submission"]["items"][0]["status"] == "amber"

    finished = submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit",
        reference="INC0012345",
    )
    assert finished.status_code == 200
    assert finished.json()["finalized"] is True
    assert finished.json()["overall"] == "amber"
    board = client.get("/api/board").json()
    linux = next(track for track in board["tracks"] if track["name"] == "Linux")
    assert linux["draft"] is False
    assert linux["overall"] == "amber"


def test_search_finds_comment_text_and_ticket_number(client):
    submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit on host db-2",
        reference="INC0099887",
    )
    short = client.get("/api/search", params={"q": "i"})
    assert short.status_code == 400

    by_ticket = client.get("/api/search", params={"q": "inc0099887"}).json()
    assert len(by_ticket["results"]) == 5
    assert {item["reference"] for item in by_ticket["results"]} == {"INC0099887"}
    assert by_ticket["results"][0]["track_name"] == "Linux"

    by_text = client.get("/api/search", params={"q": "db-2"}).json()
    assert len(by_text["results"]) == 5
    assert all("db-2" in item["comment"] for item in by_text["results"])

    other = client.get("/api/search", params={"q": "RITM0000001"}).json()
    assert other["results"] == []
    assert other["total"] == 0

    page = client.get("/api/search", params={"q": "INC0099887", "limit": 1}).json()
    assert page["total"] == 5
    assert page["shown"] == 1
    assert len(page["results"]) == 1
    from io import BytesIO

    from openpyxl import load_workbook

    exported = client.get("/api/reports/search", params={"q": "INC0099887", "format": "xlsx"})
    exported_rows = list(load_workbook(BytesIO(exported.content))["Search"].iter_rows(values_only=True))
    assert len(exported_rows) == 6


def test_reports_export_as_pdf_excel_and_email(client, monkeypatch):
    submit(
        client,
        "Linux",
        status="amber",
        comment="Queue depth is above the limit on host db-2",
        reference="INC0099887",
    )
    pdf = client.get("/api/reports/day", params={"format": "pdf"})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF-1.4")
    assert b"Linux" in pdf.content
    assert b"INC0099887" in pdf.content

    slides = client.get("/api/reports/day", params={"format": "pptx"})
    assert slides.status_code == 200
    assert slides.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    assert slides.content.startswith(b"PK")
    from io import BytesIO
    from zipfile import ZipFile

    deck = ZipFile(BytesIO(slides.content))
    slide_xml = "\n".join(deck.read(name).decode("utf-8") for name in deck.namelist() if name.startswith("ppt/slides/slide"))
    assert "Management summary" in slide_xml
    assert "Linux" in slide_xml
    assert "INC0099887" in slide_xml
    assert "Queue depth is above the limit on host db-2" in slide_xml
    assert "What good looks like" in slide_xml

    workbook = client.get("/api/reports/search", params={"q": "INC0099887", "format": "xlsx"})
    assert workbook.status_code == 200
    assert workbook.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    from io import BytesIO

    from openpyxl import load_workbook

    rows = list(load_workbook(BytesIO(workbook.content))["Search"].iter_rows(values_only=True))
    assert rows[0][5] == "Ticket"
    assert any(row[5] == "INC0099887" for row in rows[1:])

    client.post("/api/logout")
    blocked = client.post("/api/reports/email", json={"kind": "day", "to": "ops@example.com"})
    assert blocked.status_code == 401
    assert client.put("/api/mail", json={"host": "mail.example.com", "from_address": "health@example.com", "password": "secret-mail"}).status_code == 401
    login(client)
    missing = client.post("/api/reports/email", json={"kind": "day", "to": "ops@example.com"})
    assert missing.status_code == 422
    assert "mail server" in missing.json()["detail"]
    saved = client.put(
        "/api/mail",
        json={
            "host": "mail.example.com",
            "port": 2525,
            "username": "health",
            "password": "secret-mail",
            "from_address": "health@example.com",
            "use_tls": False,
            "recipients": "ops@example.com",
        },
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["has_password"] is True
    assert body["configured"] is True
    assert body["recipients"] == ["ops@example.com"]
    assert "secret-mail" not in saved.text
    assert "password" not in body

    closed = client.post("/api/reports/email", json={"kind": "day", "to": "other@example.com"})
    assert closed.status_code == 422
    assert "recipient" in closed.json()["detail"]

    sent = {}

    def fake_deliver(settings, recipient, subject, attachments, body=None):
        sent["settings"] = settings
        sent["recipient"] = recipient
        sent["subject"] = subject
        sent["attachments"] = attachments
        sent["body"] = body

    monkeypatch.setattr("app.main.deliver", fake_deliver)
    emailed = client.post("/api/reports/email", json={"kind": "search", "to": "ops@example.com", "q": "db-2"})
    assert emailed.status_code == 200
    assert emailed.json()["to"] == "ops@example.com"
    assert sent["recipient"] == "ops@example.com"
    assert sent["settings"]["password"] == "secret-mail"
    assert len(sent["attachments"]) == 2
    assert sent["attachments"][0][0].endswith(".xlsx")
    assert sent["attachments"][1][0].endswith(".pdf")
    assert sent["attachments"][1][1].startswith(b"%PDF-1.4")
    assert b"Ticket" in sent["attachments"][1][1]

    reminder = client.post("/api/reports/email", json={"kind": "unfiled", "to": "ops@example.com"})
    assert reminder.status_code == 200
    assert b"Windows" in sent["attachments"][1][1]
    assert "Tracks still open" in sent["body"]


def test_srp2_countries_have_their_own_techs(client):
    login(client)
    scopes = client.get("/api/scopes").json()
    assert [item["name"] for item in scopes] == ["SRP1", "SRP2"]
    srp1 = next(item for item in scopes if item["name"] == "SRP1")
    srp2 = next(item for item in scopes if item["name"] == "SRP2")
    assert srp1["uses_countries"] is False
    assert srp2["uses_countries"] is True

    original = client.get("/api/tracks", params={"scope_id": srp1["id"]}).json()
    assert [track["name"] for track in original] == ["Windows", "VMware", "Storage", "Backup", "Database", "Linux"]
    assert all(track["country_id"] is None for track in original)
    assert len(client.get("/api/board").json()["tracks"]) == 6

    missing_country = client.post("/api/tracks", json={"name": "Linux", "scope_id": srp2["id"]})
    assert missing_country.status_code == 422

    india = client.post("/api/countries", json={"scope_id": srp2["id"], "name": "India"})
    germany = client.post("/api/countries", json={"scope_id": srp2["id"], "name": "Germany"})
    assert india.status_code == 201
    assert germany.status_code == 201
    empty = client.get("/api/board", params={"scope_id": srp2["id"]})
    assert empty.status_code == 200
    assert empty.json()["tracks"] == []

    created = client.post(
        "/api/tracks",
        json={"name": "Linux", "scope_id": srp2["id"], "country_id": india.json()["id"]},
    )
    assert created.status_code == 201
    other = client.post(
        "/api/tracks",
        json={"name": "Linux", "scope_id": srp2["id"], "country_id": germany.json()["id"]},
    )
    assert other.status_code == 201
    assert other.json()["id"] != created.json()["id"]

    srp1_names = [track["name"] for track in client.get("/api/board", params={"scope_id": srp1["id"]}).json()["tracks"]]
    assert srp1_names == ["Windows", "VMware", "Storage", "Backup", "Database", "Linux"]
    india_board = client.get(
        "/api/board",
        params={"scope_id": srp2["id"], "country_id": india.json()["id"]},
    ).json()
    assert [track["name"] for track in india_board["tracks"]] == ["Linux"]
    assert india_board["tracks"][0]["id"] == created.json()["id"]

    task = client.post(
        "/api/tasks",
        json={"track_id": created.json()["id"], "title": "Country capacity", "guidance": "Disks are within range."},
    )
    assert task.status_code == 201
    day = client.get("/api/meta").json()["today"]
    filed = client.post(
        "/api/submissions",
        json={
            "track_id": created.json()["id"],
            "check_date": day,
            "submitted_by": "Priya",
            "items": [{"task_id": task.json()["id"], "status": "green", "comment": "", "reference": ""}],
        },
    )
    assert filed.status_code == 200
    found = client.get(
        "/api/search",
        params={"q": "Country capacity", "scope_id": srp2["id"], "country_id": india.json()["id"]},
    ).json()
    assert found["total"] == 1
    assert found["results"][0]["scope_name"] == "SRP2"
    assert found["results"][0]["country_name"] == "India"
    assert client.get("/api/search", params={"q": "Country capacity"}).json()["total"] == 0

    both = client.get(
        "/api/board",
        params={"scope_id": srp2["id"], "country_ids": f"{india.json()['id']},{germany.json()['id']}"},
    ).json()
    assert sorted(track["name"] for track in both["tracks"]) == ["Linux", "Linux"]
    every = client.get(
        "/api/board",
        params={
            "scope_id": srp2["id"],
            "country_ids": f"{india.json()['id']},{germany.json()['id']}",
        },
    ).json()
    assert len(every["tracks"]) == 2


def test_local_user_role_and_admin_logs(client, monkeypatch):
    assert client.get("/api/logs").status_code == 401
    login(client)
    created = client.post(
        "/api/users",
        json={"username": "priya", "password": "local-user-pass", "role": "user"},
    )
    assert created.status_code == 201
    assert created.json()["role"] == "user"
    client.post("/api/logout")
    signed = client.post("/api/login", json={"username": "priya", "password": "local-user-pass"})
    assert signed.status_code == 200
    assert signed.json()["admin"] is False
    assert signed.json()["role"] == "user"
    assert client.post("/api/tracks", json={"name": "Network"}).status_code == 401
    logs = client.get("/api/logs")
    assert logs.status_code == 401

    client.post("/api/logout")
    login(client)
    app_logs = client.get("/api/logs", params={"source": "app"})
    assert app_logs.status_code == 200
    assert "lines" in app_logs.json()
    container = client.get("/api/logs", params={"source": "container"})
    assert container.status_code == 200

    saved = client.put(
        "/api/ad",
        json={"enabled": True, "host": "dc.example.com", "port": 636, "domain": "example.com", "use_tls": True, "verify": False},
    )
    assert saved.status_code == 200
    monkeypatch.setattr("app.main.directory_bind", lambda *args, **kwargs: True)
    client.post("/api/logout")
    directory = client.post("/api/login", json={"username": "ravi", "password": "directory-pass"})
    assert directory.status_code == 200
    assert directory.json()["role"] == "user"
    assert directory.json()["username"] == "ravi"

    client.post("/api/logout")
    login(client)
    bad = client.post(
        "/api/tls",
        files={
            "certificate": ("cert.pem", b"not-a-certificate", "application/x-pem-file"),
            "private_key": ("key.pem", b"not-a-key", "application/x-pem-file"),
        },
    )
    assert bad.status_code == 422
    assert client.get("/api/tls").json()["https_port"] == 8080


def test_http_redirect_keeps_path_and_host():
    from app.serve import redirect_target

    request = b"GET /api/health?ready=1 HTTP/1.1\r\nHost: health.internal:8080\r\n\r\n"
    assert redirect_target(request, "127.0.0.1:8080") == "https://health.internal:8080/api/health?ready=1"

