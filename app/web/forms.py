from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import unquote, urlsplit

LOGIN_CSRF_MAX_AGE_SECONDS = 600


def safe_next_path(value: str | None, *, default: str = "/") -> str:
    """只允许同应用内的绝对路径，拒绝协议相对、反斜杠和控制字符。"""
    if not value or len(value) > 512:
        return default
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return default
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return default
    decoded = unquote(value)
    if (
        not decoded.startswith("/")
        or decoded.startswith("//")
        or "\\" in decoded
        or any(ord(char) < 32 or ord(char) == 127 for char in decoded)
    ):
        return default
    parsed = urlsplit(decoded)
    if parsed.scheme or parsed.netloc:
        return default
    return value


def safe_unlock_next_path(value: str | None, *, method: str = "GET") -> str:
    """Return a local, query-free GET destination after unlock.

    Queries are intentionally dropped: they may contain search terms or filter
    values. POST targets are mapped to safe GET pages so a rejected write is
    never replayed automatically.
    """
    candidate = safe_next_path(value)
    path = urlsplit(candidate).path or "/"
    if (
        path in {"/login", "/unlock", "/logout"}
        or path == "/api"
        or path.startswith("/api/")
    ):
        return "/"
    match = re.fullmatch(r"/exports/([^/]+)/download", path)
    if match:
        # 下载是一次性副作用；解锁后先回详情页，由用户显式点击。
        return f"/exports/{match.group(1)}"
    if method.upper() != "POST":
        return path

    if path == "/records":
        return "/"
    if path.startswith("/organize/classify"):
        return "/organize/classify"
    if path.startswith("/organize/knowledge"):
        return "/organize/knowledge"
    if path.startswith("/organize/daily"):
        return "/organize/daily"
    if path.startswith("/organize/recall"):
        return "/organize/recall"
    if path in {"/life/people"} or path.startswith("/life/people/"):
        return "/life/people"
    if path.startswith("/manage/privacy"):
        return "/manage/privacy"
    if path.startswith("/manage/security"):
        return "/manage/security"
    match = re.fullmatch(r"/records/([^/]+)(?:/.*)?", path)
    if match:
        return f"/records/{match.group(1)}"
    match = re.fullmatch(r"/reviews/([^/]+)(?:/.*)?", path)
    if match:
        return f"/reviews/{match.group(1)}"
    match = re.fullmatch(r"/days/([^/]+)/select", path)
    if match:
        return f"/days/{match.group(1)}/compare"
    if path == "/analysis/grants/preview":
        return "/analysis/grants/new"
    match = re.fullmatch(r"/analysis/grants/([^/]+)/(?:confirm|review)", path)
    if match:
        return f"/analysis/grants/{match.group(1)}"
    if path == "/analysis/jobs":
        return "/inbox"
    match = re.fullmatch(r"/analysis/jobs/([^/]+)/cancel", path)
    if match:
        return f"/analysis/jobs/{match.group(1)}"
    if path in {"/exports", "/exports/preview"}:
        return "/exports"
    match = re.fullmatch(r"/exports/([^/]+)/download", path)
    if match:
        return f"/exports/{match.group(1)}"
    if path in {"/deletions", "/deletions/preview"}:
        return "/organize/classify"
    match = re.fullmatch(r"/deletions/([^/]+)/sync-manifest", path)
    if match:
        return f"/deletions/{match.group(1)}"
    if path.startswith("/knowledge"):
        return "/organize/knowledge"
    if path.startswith("/people"):
        return "/life/people"
    if path.startswith("/styles"):
        return "/organize/daily/styles"
    return "/"


def _sign(secret: str, token: str, issued_at: int) -> str:
    message = f"{issued_at}.{token}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def issue_login_csrf(secret: str, *, now: int | None = None) -> tuple[str, str]:
    issued_at = int(time.time()) if now is None else now
    token = secrets.token_urlsafe(32)
    signature = _sign(secret, token, issued_at)
    return token, f"{issued_at}.{token}.{signature}"


def verify_login_csrf(
    secret: str,
    *,
    form_token: str | None,
    cookie_value: str | None,
    now: int | None = None,
) -> bool:
    if not form_token or not cookie_value:
        return False
    try:
        issued_text, cookie_token, signature = cookie_value.split(".", 2)
        issued_at = int(issued_text)
    except (ValueError, AttributeError):
        return False
    current = int(time.time()) if now is None else now
    if not (current - LOGIN_CSRF_MAX_AGE_SECONDS <= issued_at <= current + 60):
        return False
    expected = _sign(secret, cookie_token, issued_at)
    return hmac.compare_digest(signature, expected) and hmac.compare_digest(
        form_token, cookie_token
    )
