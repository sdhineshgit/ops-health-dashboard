import hashlib
import hmac
import os

from app.auth import admin_password, admin_username

ROLES = {"admin", "user"}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return hmac.compare_digest(digest, expected)


def user_out(row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "role": row["role"],
        "source": row["source"],
        "active": bool(row["active"]),
    }


def find_user(conn, username: str):
    return conn.execute(
        "SELECT * FROM users WHERE lower(username) = lower(?)",
        (username.strip(),),
    ).fetchone()


def ensure_bootstrap_admin(conn) -> None:
    password = admin_password()
    if not password:
        return
    username = admin_username().strip() or "admin"
    if find_user(conn, username) is None:
        conn.execute(
            """
            INSERT INTO users (username, display_name, role, source, password_hash, active)
            VALUES (?, ?, 'admin', 'local', ?, 1)
            """,
            (username, username, hash_password(password)),
        )


def admin_count(conn) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1"
    ).fetchone()["n"]
