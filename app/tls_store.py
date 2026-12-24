import ssl
from pathlib import Path

from app.db import database_path


def tls_dir() -> Path:
    folder = database_path().resolve().parent / "tls"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def cert_path() -> Path:
    return tls_dir() / "cert.pem"


def key_path() -> Path:
    return tls_dir() / "key.pem"


def tls_files() -> tuple[str, str] | None:
    cert = cert_path()
    key = key_path()
    if cert.is_file() and key.is_file():
        return str(cert), str(key)
    return None


def tls_status() -> dict:
    files = tls_files()
    return {
        "installed": bool(files),
        "https_port": 8080,
        "restart_required": bool(files),
    }


def save_tls(cert_pem: bytes, key_pem: bytes) -> None:
    cert = cert_path()
    key = key_path()
    cert.write_bytes(cert_pem)
    key.write_bytes(key_pem)
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    except ssl.SSLError as exc:
        cert.unlink(missing_ok=True)
        key.unlink(missing_ok=True)
        raise ValueError("The certificate and private key do not match, or they are not PEM files.") from exc
    key.chmod(0o600)


def clear_tls() -> None:
    cert_path().unlink(missing_ok=True)
    key_path().unlink(missing_ok=True)
