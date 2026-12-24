import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "health.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS scopes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    uses_countries INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS countries (
    id INTEGER PRIMARY KEY,
    scope_id INTEGER NOT NULL REFERENCES scopes(id),
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    UNIQUE (scope_id, name)
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    scope_id INTEGER NOT NULL,
    country_id INTEGER,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    title TEXT NOT NULL,
    guidance TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    check_date TEXT NOT NULL,
    submitted_by TEXT NOT NULL,
    finalized INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (track_id, check_date)
);

CREATE TABLE IF NOT EXISTS submission_items (
    id INTEGER PRIMARY KEY,
    submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    task_title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('red', 'amber', 'green')),
    comment TEXT NOT NULL DEFAULT '',
    reference TEXT NOT NULL DEFAULT '',
    UNIQUE (submission_id, task_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    source TEXT NOT NULL CHECK (source IN ('local', 'ad')),
    password_hash TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_tasks_track ON tasks(track_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_submissions_date ON submissions(check_date);
CREATE INDEX IF NOT EXISTS idx_items_submission ON submission_items(submission_id);
"""

DEFAULT_TRACKS = [
    (
        "Windows",
        [
            (
                "Directory and core services",
                "Domain controllers, DNS, and other required Windows services are healthy.",
            ),
            (
                "Patch posture",
                "Critical and security updates are within the agreed window.",
            ),
            (
                "Disk capacity",
                "System and data volumes are under the capacity threshold.",
            ),
            (
                "Event and service health",
                "No repeating critical errors, and required services are running.",
            ),
            (
                "Identity replication",
                "Active Directory replication is current, with no unresolved failures.",
            ),
        ],
    ),
    (
        "VMware",
        [
            (
                "vCenter and clusters",
                "Management services and clusters are healthy.",
            ),
            (
                "Host state",
                "No production host is disconnected, failed, or stuck in maintenance.",
            ),
            (
                "Datastore capacity",
                "Datastores are above the free-space threshold.",
            ),
            (
                "Snapshot age",
                "No snapshots are older than the agreed window.",
            ),
            (
                "Production alarms",
                "No unresolved red alarms remain on production workloads.",
            ),
        ],
    ),
    (
        "Storage",
        [
            (
                "Array health",
                "Controllers, ports, and paths are online.",
            ),
            (
                "Capacity headroom",
                "Pools and file systems are above the free-space threshold.",
            ),
            (
                "Drives and spares",
                "No unresolved failed media, and hot spares are available.",
            ),
            (
                "Protection copies",
                "Replication or snapshot schedules completed as expected.",
            ),
            (
                "Performance",
                "Latency and throughput are within agreed limits.",
            ),
        ],
    ),
    (
        "Backup",
        [
            (
                "Scheduled jobs",
                "Production backup jobs completed successfully.",
            ),
            (
                "Failures and misses",
                "No unresolved failed or missed jobs remain.",
            ),
            (
                "Repository capacity",
                "Backup storage is above the free-space threshold.",
            ),
            (
                "Secondary copies",
                "Offsite or immutable copies are current.",
            ),
            (
                "Backup platform",
                "Backup servers, proxies, and agents are reachable.",
            ),
        ],
    ),
    (
        "Database",
        [
            (
                "Instance availability",
                "Production instances are up and accepting connections.",
            ),
            (
                "Backup currency",
                "Full and log backups completed within policy.",
            ),
            (
                "Space",
                "Data files, logs, and tablespaces are within threshold.",
            ),
            (
                "High availability",
                "Clustering, replicas, or Always On status is healthy.",
            ),
            (
                "Errors and blocking",
                "No sustained blocking or repeating severe errors.",
            ),
        ],
    ),
    (
        "Linux",
        [
            (
                "Host availability",
                "Production hosts are reachable.",
            ),
            (
                "Filesystem capacity",
                "Disk and inode usage is within threshold.",
            ),
            (
                "Core services",
                "Required daemons are running.",
            ),
            (
                "Security updates",
                "Critical patches are not overdue.",
            ),
            (
                "Resource health",
                "No sustained CPU, memory, or recurring error spikes.",
            ),
        ],
    ),
]


def database_path() -> Path:
    return Path(os.environ.get("DATABASE_PATH", DEFAULT_DB))


def timezone_name() -> str:
    return os.environ.get("TZ", "Asia/Kolkata")


def current_zone():
    try:
        return ZoneInfo(timezone_name())
    except ZoneInfoNotFoundError:
        return datetime.now().astimezone().tzinfo


def now_local() -> datetime:
    return datetime.now(current_zone())


def today_iso() -> str:
    return now_local().date().isoformat()


def now_iso() -> str:
    return now_local().isoformat(timespec="seconds")


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "track"


PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS scopes (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    uses_countries INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS countries (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    scope_id INTEGER NOT NULL REFERENCES scopes(id),
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    UNIQUE (scope_id, name)
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    scope_id INTEGER NOT NULL,
    country_id INTEGER,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    title TEXT NOT NULL,
    guidance TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    check_date TEXT NOT NULL,
    submitted_by TEXT NOT NULL,
    finalized INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (track_id, check_date)
);
CREATE TABLE IF NOT EXISTS submission_items (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    task_title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('red', 'amber', 'green')),
    comment TEXT NOT NULL DEFAULT '',
    reference TEXT NOT NULL DEFAULT '',
    UNIQUE (submission_id, task_id)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    source TEXT NOT NULL CHECK (source IN ('local', 'ad')),
    password_hash TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_tasks_track ON tasks(track_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_submissions_date ON submissions(check_date);
CREATE INDEX IF NOT EXISTS idx_items_submission ON submission_items(submission_id);
"""

class Cursor:
    def __init__(self, inner, postgres: bool):
        self.inner = inner
        self.postgres = postgres
        self.lastrowid = None

    def execute(self, sql, params=()):
        statement = sql.strip()
        values = tuple(params or ())
        if self.postgres:
            statement = statement.replace("?", "%s")
            if (
                re.match(r"INSERT INTO (scopes|countries|tracks|tasks|submissions|submission_items|users)\b", statement, re.I)
                and "returning" not in statement.lower()
            ):
                statement = statement.rstrip().rstrip(";") + " RETURNING id"
                self.inner.execute(statement, values)
                row = self.inner.fetchone()
                self.lastrowid = None if row is None else row["id"]
                return self
        self.inner.execute(statement, values)
        self.lastrowid = getattr(self.inner, "lastrowid", None)
        return self

    def fetchone(self):
        return self.inner.fetchone()

    def fetchall(self):
        return self.inner.fetchall()

    def __iter__(self):
        return iter(self.inner)


class Conn:
    def __init__(self, raw, engine: str):
        self.raw = raw
        self.engine = engine

    def execute(self, sql, params=()):
        cursor = Cursor(self.raw.cursor(), self.engine == "postgres")
        return cursor.execute(sql, params)

    def executescript(self, script: str):
        if self.engine == "sqlite":
            self.raw.executescript(script)
            return
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def _postgres_config() -> dict | None:
    from app.database_config import read_config

    saved = read_config()
    if saved.get("engine") == "postgres" and saved.get("host"):
        return saved
    return None


def connect_postgres(saved: dict) -> Conn:
    import psycopg
    from psycopg.rows import dict_row

    raw = psycopg.connect(
        host=saved["host"],
        port=int(saved.get("port") or 5432),
        dbname=saved["name"],
        user=saved["user"],
        password=saved.get("password") or "",
        sslmode=saved.get("sslmode") or "prefer",
        connect_timeout=5,
        row_factory=dict_row,
    )
    return Conn(raw, "postgres")


def _connect():
    saved = _postgres_config()
    if saved:
        return connect_postgres(saved)
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path, timeout=10)
    raw.row_factory = sqlite3.Row
    wrapped = Conn(raw, "sqlite")
    wrapped.execute("PRAGMA foreign_keys = ON")
    wrapped.execute("PRAGMA journal_mode = WAL").fetchone()
    return wrapped


@contextmanager
def get_conn():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_names(conn: Conn, table: str) -> set[str]:
    if conn.engine == "postgres":
        rows = conn.execute(
            "SELECT column_name AS name FROM information_schema.columns WHERE table_name = ?",
            (table,),
        ).fetchall()
    else:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(PG_SCHEMA if conn.engine == "postgres" else SCHEMA)
        if "active" not in _column_names(conn, "tracks"):
            conn.execute("ALTER TABLE tracks ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        if "reference" not in _column_names(conn, "submission_items"):
            conn.execute(
                "ALTER TABLE submission_items ADD COLUMN reference TEXT NOT NULL DEFAULT ''"
            )
        if "finalized" not in _column_names(conn, "submissions"):
            conn.execute(
                "ALTER TABLE submissions ADD COLUMN finalized INTEGER NOT NULL DEFAULT 1"
            )
        migrate_scopes(conn)
        seed(conn)
        from app.users import ensure_bootstrap_admin

        ensure_bootstrap_admin(conn)


def ensure_scopes(conn: sqlite3.Connection) -> None:
    for name, uses_countries, sort_order in (("SRP1", 0, 1), ("SRP2", 1, 2)):
        row = conn.execute("SELECT id FROM scopes WHERE name = ?", (name,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO scopes (name, uses_countries, sort_order, active) VALUES (?, ?, ?, 1)",
                (name, uses_countries, sort_order),
            )
        else:
            conn.execute(
                "UPDATE scopes SET uses_countries = ?, active = 1 WHERE id = ?",
                (uses_countries, row["id"]),
            )


def migrate_scopes(conn: Conn) -> None:
    if "scope_id" not in _column_names(conn, "tracks"):
        conn.execute("ALTER TABLE tracks ADD COLUMN scope_id INTEGER")
    if "country_id" not in _column_names(conn, "tracks"):
        conn.execute("ALTER TABLE tracks ADD COLUMN country_id INTEGER")
    ensure_scopes(conn)
    srp1 = conn.execute("SELECT id FROM scopes WHERE name = 'SRP1'").fetchone()["id"]
    conn.execute("UPDATE tracks SET scope_id = ? WHERE scope_id IS NULL", (srp1,))
    if conn.engine == "sqlite":
        _sqlite_relax_track_uniqueness(conn)
    else:
        _postgres_relax_track_uniqueness(conn)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS tracks_place_name "
        "ON tracks (scope_id, COALESCE(country_id, 0), lower(name))"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS tracks_place_slug "
        "ON tracks (scope_id, COALESCE(country_id, 0), slug)"
    )


def _sqlite_relax_track_uniqueness(conn: Conn) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tracks'"
    ).fetchone()
    sql = (row["sql"] or "") if row else ""
    if "UNIQUE" not in sql.upper():
        return
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DROP TABLE IF EXISTS tracks_new")
    conn.execute(
        """
        CREATE TABLE tracks_new (
            id INTEGER PRIMARY KEY,
            scope_id INTEGER NOT NULL,
            country_id INTEGER,
            slug TEXT NOT NULL,
            name TEXT NOT NULL,
            sort_order INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    conn.execute(
        """
        INSERT INTO tracks_new (id, scope_id, country_id, slug, name, sort_order, active)
        SELECT id, scope_id, country_id, slug, name, sort_order, active FROM tracks
        """
    )
    conn.execute("DROP TABLE tracks")
    conn.execute("ALTER TABLE tracks_new RENAME TO tracks")
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")


def _postgres_relax_track_uniqueness(conn: Conn) -> None:
    rows = conn.execute(
        """
        SELECT con.conname AS name
        FROM pg_constraint AS con
        JOIN pg_class AS rel ON rel.oid = con.conrelid
        WHERE rel.relname = 'tracks' AND con.contype = 'u'
        """
    ).fetchall()
    for row in rows:
        name = row["name"]
        if "name" in name or "slug" in name:
            conn.execute(f'ALTER TABLE tracks DROP CONSTRAINT "{name}"')


class PlaceError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def list_scopes(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM scopes WHERE active = 1 ORDER BY sort_order, name"
    ).fetchall()
    return [scope_out(row) for row in rows]


def list_countries(conn: sqlite3.Connection, scope_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT * FROM countries
        WHERE scope_id = ? AND active = 1
        ORDER BY sort_order, name
        """,
        (scope_id,),
    ).fetchall()
    return [country_out(row) for row in rows]


def scope_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "uses_countries": bool(row["uses_countries"]),
    }


def country_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "scope_id": row["scope_id"],
        "name": row["name"],
    }


def scope_filter(conn: sqlite3.Connection, scope_id: int | None):
    if scope_id is None:
        return conn.execute("SELECT * FROM scopes WHERE name = 'SRP1'").fetchone()
    row = conn.execute("SELECT * FROM scopes WHERE id = ?", (scope_id,)).fetchone()
    if row is None:
        raise PlaceError(404, "Choose a scope.")
    return row


def resolve_place(conn: sqlite3.Connection, scope_id: int | None, country_id: int | None):
    scope = scope_filter(conn, scope_id)
    if scope["uses_countries"]:
        if not country_id:
            raise PlaceError(422, "Choose a country.")
        country = conn.execute(
            "SELECT * FROM countries WHERE id = ? AND scope_id = ? AND active = 1",
            (country_id, scope["id"]),
        ).fetchone()
        if country is None:
            raise PlaceError(422, "Choose a country in this scope.")
        return scope, country["id"]
    return scope, None


def selected_country(conn: sqlite3.Connection, scope, country_id: int | None):
    if not scope["uses_countries"] or country_id is None:
        return None
    country = conn.execute(
        "SELECT * FROM countries WHERE id = ? AND scope_id = ? AND active = 1",
        (country_id, scope["id"]),
    ).fetchone()
    if country is None:
        raise PlaceError(422, "Choose a country in this scope.")
    return country


def seed(conn: sqlite3.Connection) -> None:
    ensure_scopes(conn)
    existing = conn.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()["n"]
    if existing:
        return
    srp1 = conn.execute("SELECT id FROM scopes WHERE name = 'SRP1'").fetchone()["id"]
    for index, (name, tasks) in enumerate(DEFAULT_TRACKS, start=1):
        slug = unique_slug(conn, slugify(name), srp1, None)
        cursor = conn.execute(
            "INSERT INTO tracks (scope_id, slug, name, sort_order, active) VALUES (?, ?, ?, ?, 1)",
            (srp1, slug, name, index),
        )
        track_id = cursor.lastrowid
        for task_index, (title, guidance) in enumerate(tasks, start=1):
            conn.execute(
                """
                INSERT INTO tasks (track_id, title, guidance, sort_order, active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (track_id, title, guidance, task_index * 10),
            )


def unique_slug(conn: sqlite3.Connection, base: str, scope_id: int, country_id: int | None) -> str:
    slug = base
    suffix = 2
    country_key = 0 if country_id is None else country_id
    while conn.execute(
        """
        SELECT 1 FROM tracks
        WHERE slug = ? AND scope_id = ? AND COALESCE(country_id, 0) = ?
        """,
        (slug, scope_id, country_key),
    ).fetchone():
        slug = f"{base}-{suffix}"
        suffix += 1
    return slug


def overall_for(statuses: list[str]) -> str | None:
    if not statuses:
        return None
    if "red" in statuses:
        return "red"
    if "amber" in statuses:
        return "amber"
    return "green"


def counts_for(statuses: list[str]) -> dict:
    return {
        "red": sum(status == "red" for status in statuses),
        "amber": sum(status == "amber" for status in statuses),
        "green": sum(status == "green" for status in statuses),
    }


def track_out(row: sqlite3.Row) -> dict:
    data = {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "sort_order": row["sort_order"],
        "active": bool(row["active"]),
    }
    if "scope_id" in row.keys():
        data["scope_id"] = row["scope_id"]
        data["country_id"] = row["country_id"]
    return data


def task_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "track_id": row["track_id"],
        "title": row["title"],
        "guidance": row["guidance"],
        "sort_order": row["sort_order"],
        "active": bool(row["active"]),
    }


def _place_sql(
    scope_id: int | None,
    country_id: int | None,
    alias: str = "t",
    country_ids: list[int] | None = None,
) -> tuple[str, list]:
    if scope_id is None:
        return "", []
    clauses = [f"{alias}.scope_id = ?"]
    params: list = [scope_id]
    if country_ids is not None:
        if not country_ids:
            clauses.append("1 = 0")
        else:
            marks = ", ".join("?" for _ in country_ids)
            clauses.append(f"{alias}.country_id IN ({marks})")
            params.extend(country_ids)
    elif country_id is not None:
        clauses.append(f"{alias}.country_id = ?")
        params.append(country_id)
    else:
        clauses.append(f"{alias}.country_id IS NULL")
    return " AND " + " AND ".join(clauses), params


def list_tracks(
    conn: sqlite3.Connection,
    include_inactive: bool = False,
    on_date: str | None = None,
    between: tuple[str, str] | None = None,
    scope_id: int | None = None,
    country_id: int | None = None,
    country_ids: list[int] | None = None,
) -> list[dict]:
    place, place_params = _place_sql(scope_id, country_id, country_ids=country_ids)
    if include_inactive:
        rows = conn.execute(
            f"SELECT * FROM tracks AS t WHERE 1 = 1{place} ORDER BY t.sort_order, t.name",
            place_params,
        ).fetchall()
    elif on_date:
        rows = conn.execute(
            f"""
            SELECT * FROM tracks AS t
            WHERE (t.active = 1
               OR EXISTS (
                    SELECT 1 FROM submissions AS s
                    WHERE s.track_id = t.id AND s.check_date = ? AND s.finalized = 1
               )){place}
            ORDER BY t.sort_order, t.name
            """,
            (on_date, *place_params),
        ).fetchall()
    elif between:
        rows = conn.execute(
            f"""
            SELECT * FROM tracks AS t
            WHERE (t.active = 1
               OR EXISTS (
                    SELECT 1 FROM submissions AS s
                    WHERE s.track_id = t.id AND s.check_date BETWEEN ? AND ? AND s.finalized = 1
               )){place}
            ORDER BY t.sort_order, t.name
            """,
            (*between, *place_params),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT * FROM tracks AS t WHERE t.active = 1{place} ORDER BY t.sort_order, t.name",
            place_params,
        ).fetchall()
    return [track_out(row) for row in rows]


def get_track(conn: sqlite3.Connection, track_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()


def list_tasks(conn: sqlite3.Connection, track_id: int, include_inactive: bool) -> list[dict]:
    if include_inactive:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE track_id = ? ORDER BY sort_order, id",
            (track_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE track_id = ? AND active = 1 ORDER BY sort_order, id",
            (track_id,),
        ).fetchall()
    return [task_out(row) for row in rows]


def submission_payload(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    items = conn.execute(
        """
        SELECT i.task_id, i.task_title, i.status, i.comment, i.reference,
               COALESCE(t.sort_order, 9999) AS sort_order
        FROM submission_items i
        LEFT JOIN tasks t ON t.id = i.task_id
        WHERE i.submission_id = ?
        ORDER BY sort_order, i.id
        """,
        (row["id"],),
    ).fetchall()
    statuses = [item["status"] for item in items]
    return {
        "id": row["id"],
        "track_id": row["track_id"],
        "check_date": row["check_date"],
        "submitted_by": row["submitted_by"],
        "finalized": bool(row["finalized"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "overall": overall_for(statuses),
        "counts": counts_for(statuses),
        "items": [
            {
                "task_id": item["task_id"],
                "task_title": item["task_title"],
                "status": item["status"],
                "comment": item["comment"],
                "reference": item["reference"] or "",
            }
            for item in items
        ],
    }


DEFAULT_BANNER = "#1f3d36"


def get_setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO settings (key, value) VALUES (?, ?)
        ON CONFLICT (key) DO UPDATE SET value = excluded.value
        """,
        (key, value),
    )


def delete_setting(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def branding_summary(conn: sqlite3.Connection) -> dict:
    return {
        "banner_color": get_setting(conn, "banner_color") or DEFAULT_BANNER,
        "has_logo": bool(get_setting(conn, "logo_data")),
    }


def notice_summary(conn: sqlite3.Connection) -> dict:
    text = (get_setting(conn, "notice_text") or "").strip()
    kind = get_setting(conn, "notice_kind") or "news"
    if kind not in {"news", "maintenance"}:
        kind = "news"
    enabled = get_setting(conn, "notice_enabled") == "1" and bool(text)
    return {"enabled": enabled, "kind": kind, "text": text}


def copy_sqlite_into(destination) -> bool:
    path = database_path()
    if not path.exists():
        return False
    raw = sqlite3.connect(path)
    raw.row_factory = sqlite3.Row
    source = Conn(raw, "sqlite")
    try:
        if not source.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()["n"]:
            return False
        if destination.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()["n"]:
            return False
        tables = [
            ("scopes", "id, name, uses_countries, sort_order, active"),
            ("countries", "id, scope_id, name, sort_order, active"),
            ("tracks", "id, scope_id, country_id, slug, name, sort_order, active"),
            ("tasks", "id, track_id, title, guidance, sort_order, active"),
            ("submissions", "id, track_id, check_date, submitted_by, finalized, created_at, updated_at"),
            ("submission_items", "id, submission_id, task_id, task_title, status, comment, reference"),
            ("settings", "key, value"),
            ("users", "id, username, display_name, role, source, password_hash, active"),
        ]
        for table, columns in tables:
            names = [name.strip() for name in columns.split(",")]
            holders = ", ".join("?" for _ in names)
            for row in source.execute(f"SELECT {columns} FROM {table}").fetchall():
                destination.execute(
                    f"INSERT INTO {table} ({columns}) VALUES ({holders})",
                    [row[name] for name in names],
                )
        for table in ("scopes", "countries", "tracks", "tasks", "submissions", "submission_items", "users"):
            destination.execute(
                "SELECT setval(pg_get_serial_sequence(?, 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table}), 1), true)",
                (table,),
            ).fetchone()
        return True
    finally:
        source.close()


def find_submission(conn: sqlite3.Connection, track_id: int, check_date: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM submissions WHERE track_id = ? AND check_date = ?",
        (track_id, check_date),
    ).fetchone()
    if row is None:
        return None
    return submission_payload(conn, row)
