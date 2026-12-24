import logging
from pathlib import Path

from app.db import database_path

MAX_BYTES = 2_000_000
SOURCES = {
    "app": "app.log",
    "container": "container.log",
}


def log_dir() -> Path:
    folder = database_path().resolve().parent / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def log_path(source: str) -> Path:
    if source not in SOURCES:
        raise ValueError("Choose app or container logs.")
    return log_dir() / SOURCES[source]


def trim_log(path: Path) -> None:
    if path.exists() and path.stat().st_size > MAX_BYTES:
        path.write_bytes(path.read_bytes()[-MAX_BYTES:])


def setup_logging() -> None:
    path = log_path("app")
    trim_log(path)
    marker = str(path)
    for logger in (logging.getLogger(), logging.getLogger("uvicorn"), logging.getLogger("uvicorn.access")):
        if any(getattr(handler, "baseFilename", "") == marker for handler in logger.handlers):
            continue
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)


def read_logs(source: str, lines: int) -> dict:
    path = log_path(source)
    trim_log(path)
    if not path.exists():
        text = []
    else:
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    bounded = max(1, min(int(lines), 2000))
    shown = text[-bounded:]
    return {
        "source": source,
        "lines": shown,
        "shown": len(shown),
        "total": len(text),
    }
