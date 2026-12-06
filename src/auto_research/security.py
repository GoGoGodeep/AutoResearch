from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import get_settings, new_id, now_iso
from .db import get_conn, query_one


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def hash_password(password: str, n: int = 2**14, r: int = 8, p: int = 1) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(
            password.encode("utf-8"), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=len(_unb64(digest))
        )
        return hmac.compare_digest(calc, _unb64(digest))
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_user(username: str, password: str, role: str = "admin") -> dict[str, Any]:
    username = username.strip()
    if len(username) < 3:
        raise ValueError("用户名至少 3 个字符")
    if len(password) < 10:
        raise ValueError("密码至少 10 个字符")
    uid = new_id("usr")
    get_conn().execute(
        "INSERT INTO users(id,username,password_hash,role,created_at) VALUES(?,?,?,?,?)",
        (uid, username, hash_password(password), role, now_iso()),
    )
    return {"id": uid, "username": username, "role": role}


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    row = query_one("SELECT * FROM users WHERE username=?", (username.strip(),))
    if not row or not verify_password(password, row["password_hash"]):
        return None
    get_conn().execute("UPDATE users SET last_login_at=? WHERE id=?", (now_iso(), row["id"]))
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def create_session(user_id: str, ip: str | None, user_agent: str | None) -> dict[str, Any]:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    expires = (datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours)).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")
    sid = new_id("ses")
    get_conn().execute(
        "INSERT INTO sessions(id,user_id,token_hash,csrf_token,created_at,expires_at,ip,user_agent) VALUES(?,?,?,?,?,?,?,?)",
        (sid, user_id, token_hash(token), csrf, now_iso(), expires, ip, (user_agent or "")[:300]),
    )
    return {"session_id": sid, "token": token, "csrf": csrf, "expires_at": expires}


def resolve_session(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    row = query_one(
        """SELECT s.id AS session_id, s.csrf_token, s.expires_at, u.id AS user_id, u.username, u.role
           FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?""",
        (token_hash(token),),
    )
    if not row:
        return None
    try:
        exp = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
    except ValueError:
        return None
    if exp <= datetime.now(timezone.utc):
        get_conn().execute("DELETE FROM sessions WHERE id=?", (row["session_id"],))
        return None
    return row


def revoke_session(token: str | None) -> None:
    if token:
        get_conn().execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))


def create_api_token(name: str, role: str = "worker", worker_provider: str | None = None) -> dict[str, Any]:
    token = "arl_" + secrets.token_urlsafe(32)
    tid = new_id("tok")
    get_conn().execute(
        "INSERT INTO api_tokens(id,name,token_hash,role,worker_provider,created_at) VALUES(?,?,?,?,?,?)",
        (tid, name, token_hash(token), role, worker_provider, now_iso()),
    )
    return {"id": tid, "name": name, "token": token, "role": role, "worker_provider": worker_provider}


def verify_api_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    row = query_one(
        "SELECT * FROM api_tokens WHERE token_hash=? AND revoked_at IS NULL",
        (token_hash(token),),
    )
    if not row:
        return None
    get_conn().execute("UPDATE api_tokens SET last_used_at=? WHERE id=?", (now_iso(), row["id"]))
    return {"id": row["id"], "name": row["name"], "role": row["role"], "worker_provider": row["worker_provider"]}


class RateLimiter:
    """Small in-memory sliding window limiter for login attempts per IP."""

    def __init__(self, limit: int, window_s: int = 60):
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


_login_limiter: RateLimiter | None = None


def login_limiter() -> RateLimiter:
    global _login_limiter
    if _login_limiter is None:
        _login_limiter = RateLimiter(get_settings().login_rate_limit)
    return _login_limiter