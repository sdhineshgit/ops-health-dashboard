import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import HTTPException, Request, Response

COOKIE = "daily_health_admin"
SESSION_HOURS = 12


def admin_username() -> str:
    return os.environ.get("ADMIN_USERNAME", "admin")


def admin_password() -> str:
    return os.environ.get("ADMIN_PASSWORD", "")


def session_secret() -> str:
    return os.environ.get("SESSION_SECRET", "change-this-session-secret")


def secrets_equal(left: str, right: str) -> bool:
    left_bytes = left.encode()
    right_bytes = right.encode()
    if len(left_bytes) != len(right_bytes):
        hmac.compare_digest(left_bytes, left_bytes)
        return False
    return hmac.compare_digest(left_bytes, right_bytes)


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(raw: str) -> bytes:
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(raw + padding)


def issue_token(username: str, role: str) -> str:
    payload = json.dumps(
        {"u": username, "r": role, "exp": int(time.time()) + SESSION_HOURS * 3600},
        separators=(",", ":"),
    ).encode()
    signature = hmac.new(session_secret().encode(), payload, hashlib.sha256).digest()
    return f"{_encode(payload)}.{_encode(signature)}"


def read_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        payload_raw, signature_raw = token.split(".", 1)
        payload = _decode(payload_raw)
        expected = hmac.new(session_secret().encode(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _decode(signature_raw)):
            return None
        data = json.loads(payload)
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        role = data.get("r")
        username = data.get("u")
        if role not in {"admin", "user"} or not username:
            return None
        return {"username": username, "role": role}
    except Exception:
        return None


def current_user(request: Request) -> dict | None:
    return read_token(request.cookies.get(COOKIE))


def is_admin(request: Request) -> bool:
    user = current_user(request)
    return bool(user and user["role"] == "admin")


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(status_code=401, detail="Admin login is required.")


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to make changes.")
    return user


def set_session_cookie(response: Response, username: str, role: str) -> None:
    response.set_cookie(
        COOKIE,
        issue_token(username, role),
        httponly=True,
        samesite="lax",
        max_age=SESSION_HOURS * 3600,
        path="/",
    )


def clear_admin_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")
