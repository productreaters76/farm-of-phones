"""Stateless HMAC-SHA256 password authentication for the PhoneFarm Office Web Dashboard.

When `PHONEFARM_DASHBOARD_PASSWORD` (`CoreSettings.dashboard_password`) is empty, authentication
is disabled for frictionless local `127.0.0.1` development and backwards compatibility.
When non-empty, all `/api/*` management endpoints (except `/api/health` and `/api/auth/*`) and
`/ws/dashboard` require a valid operator session (`pf_session` HttpOnly cookie, `Bearer` header,
or `?token=` WebSocket query parameter).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from fastapi import Request, WebSocket
from pydantic import BaseModel, ConfigDict

DASHBOARD_SESSION_COOKIE = "pf_session"
DASHBOARD_SESSION_TTL_SEC = 30 * 24 * 3600

_PUBLIC_API_PATHS: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/auth/status",
        "/api/auth/login",
        "/api/auth/logout",
    }
)


class DashboardLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str


class DashboardAuthStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auth_required: bool
    authenticated: bool
    node_label: str
    token: str | None = None


def is_public_api_path(path: str) -> bool:
    return path in _PUBLIC_API_PATHS


class DashboardAuthManager:
    """Stateless HMAC-SHA256 session manager bound to `dashboard_password` and `node_label`."""

    def __init__(self, *, password: str, node_label: str) -> None:
        self._password = password.strip()
        self._node_label = node_label.strip() or "phonefarm"
        self._signing_key = hashlib.sha256(
            f"phonefarm-dashboard-v1:{self._node_label}:{self._password}".encode()
        ).digest()

    @property
    def enabled(self) -> bool:
        return bool(self._password)

    def verify_password(self, candidate: str) -> bool:
        if not self.enabled:
            return True
        cand = candidate.strip().encode()
        expected = self._password.encode()
        return hmac.compare_digest(cand, expected)

    def issue_session_token(self, *, now_sec: int | None = None) -> str:
        if not self.enabled:
            return ""
        now = int(now_sec if now_sec is not None else time.time())
        exp = now + DASHBOARD_SESSION_TTL_SEC
        nonce = secrets.token_hex(12)
        payload = f"v1.{exp}.{nonce}"
        sig = hmac.new(
            self._signing_key,
            payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        return f"{payload}.{sig}"

    def verify_session_token(self, token: str, *, now_sec: int | None = None) -> bool:
        if not self.enabled:
            return True
        cleaned = token.strip()
        if not cleaned:
            return False
        parts = cleaned.split(".")
        if len(parts) != 4 or parts[0] != "v1":
            return False
        _, exp_raw, nonce, sig_hex = parts
        if not nonce or not sig_hex:
            return False
        try:
            exp = int(exp_raw)
        except ValueError:
            return False
        now = int(now_sec if now_sec is not None else time.time())
        if exp < now:
            return False
        payload = f"v1.{exp}.{nonce}"
        expected_sig = hmac.new(
            self._signing_key,
            payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(sig_hex, expected_sig)

    def is_http_authenticated(self, request: Request) -> bool:
        if not self.enabled:
            return True
        cookie_tok = request.cookies.get(DASHBOARD_SESSION_COOKIE, "")
        if cookie_tok and self.verify_session_token(cookie_tok):
            return True
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            bearer_tok = auth_hdr[7:].strip()
            if bearer_tok and self.verify_session_token(bearer_tok):
                return True
        return False

    def is_ws_authenticated(self, websocket: WebSocket) -> bool:
        if not self.enabled:
            return True
        cookie_tok = websocket.cookies.get(DASHBOARD_SESSION_COOKIE, "")
        if cookie_tok and self.verify_session_token(cookie_tok):
            return True
        query_tok = websocket.query_params.get("token", "")
        if query_tok and self.verify_session_token(query_tok):
            return True
        auth_hdr = websocket.headers.get("authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            bearer_tok = auth_hdr[7:].strip()
            if bearer_tok and self.verify_session_token(bearer_tok):
                return True
        return False
