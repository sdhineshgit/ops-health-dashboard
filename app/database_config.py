import json
from pathlib import Path

SSL_MODES = {"disable", "prefer", "require"}


def config_file() -> Path:
    from app.db import database_path

    return database_path().parent / "database.json"


def read_config() -> dict:
    path = config_file()
    if not path.exists():
        return {"engine": "sqlite"}
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"engine": "sqlite"}
    if not isinstance(saved, dict) or saved.get("engine") not in {"sqlite", "postgres"}:
        return {"engine": "sqlite"}
    return saved


def public_config(saved: dict | None = None) -> dict:
    saved = read_config() if saved is None else saved
    return {
        "engine": saved.get("engine") or "sqlite",
        "host": saved.get("host") or "",
        "port": int(saved.get("port") or 5432),
        "name": saved.get("name") or "",
        "user": saved.get("user") or "",
        "sslmode": saved.get("sslmode") or "prefer",
        "has_password": bool(saved.get("password")),
    }


def write_config(payload: dict) -> None:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def check_postgres_fields(body: dict) -> dict:
    host = " ".join(str(body.get("host") or "").split())
    name = str(body.get("name") or "").strip()
    user = str(body.get("user") or "").strip()
    sslmode = str(body.get("sslmode") or "prefer").strip().lower()
    if not host or any(char.isspace() for char in host):
        raise ValueError("Enter the Postgres host.")
    if len(host) > 253 or len(name) > 63 or len(user) > 63:
        raise ValueError("The database details are too long.")
    if not name or not user:
        raise ValueError("Enter the database name and user.")
    if sslmode not in SSL_MODES:
        raise ValueError("SSL mode must be disable, prefer, or require.")
    try:
        port = int(body.get("port") or 5432)
    except (TypeError, ValueError) as exc:
        raise ValueError("Port must be a whole number.") from exc
    if port < 1 or port > 65535:
        raise ValueError("Port must be between 1 and 65535.")
    password = str(body.get("password") or "")
    if not password:
        password = str(read_config().get("password") or "")
    if not str(password):
        raise ValueError("Enter the database password.")
    return {
        "engine": "postgres",
        "host": host,
        "port": port,
        "name": name,
        "user": user,
        "password": str(password),
        "sslmode": sslmode,
    }
