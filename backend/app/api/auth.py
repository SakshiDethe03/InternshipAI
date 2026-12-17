import hmac
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from typing import Mapping, Optional, Tuple

SESSION_COOKIE_NAME = "internshipai_session"
DEFAULT_SESSION_TTL_SECONDS = 12 * 3600
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def is_loopback_host(host: str) -> bool:
    """Returns True if the bound host is strictly local loopback."""
    return (host or "").strip().lower() in LOOPBACK_HOSTS


class DashboardAuthManager:
    """
    Lightweight, zero-dependency session authentication manager for the Dashboard REST API.

    Enforces authentication automatically when:
    - Binding outside loopback (e.g., 0.0.0.0 or LAN IP), OR
    - INTERNSHIP_AI_AUTH_ENABLED=true / auth_enabled=True, OR
    - INTERNSHIP_AI_DASHBOARD_PASSWORD (or explicit password) is configured.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        auth_enabled: Optional[bool] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
    ) -> None:
        env_enabled = os.getenv("INTERNSHIP_AI_AUTH_ENABLED", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        env_password = os.getenv("INTERNSHIP_AI_DASHBOARD_PASSWORD", "").strip()
        non_local_bind = not is_loopback_host(host)

        resolved_password = password if password is not None else (env_password or None)

        if auth_enabled is not None:
            self.auth_required = bool(auth_enabled) or non_local_bind
        else:
            self.auth_required = env_enabled or bool(resolved_password) or non_local_bind

        self.username = (
            username
            or os.getenv("INTERNSHIP_AI_DASHBOARD_USER", "candidate").strip()
            or "candidate"
        )
        self.generated_password = False

        if self.auth_required and not resolved_password:
            resolved_password = secrets.token_urlsafe(12)
            self.generated_password = True

        self._password = resolved_password
        self._ttl = session_ttl_seconds
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[str, float]] = {}

    def get_startup_password_notice(self) -> Optional[str]:
        """Returns the auto-generated password once for startup logging if applicable."""
        if self.generated_password:
            return self._password
        return None

    def verify_credentials(self, username: str, password: str) -> bool:
        """Constant-time credential validation."""
        if not self.auth_required or not self._password:
            return False
        user_ok = hmac.compare_digest((username or "").strip(), self.username)
        pass_ok = hmac.compare_digest(password or "", self._password)
        return user_ok and pass_ok

    def create_session(self, username: Optional[str] = None) -> str:
        """Issues a new cryptographically random session token."""
        token = secrets.token_urlsafe(32)
        expires_at = time.time() + self._ttl
        with self._lock:
            self._sessions[token] = (username or self.username, expires_at)
        return token

    def validate_token(self, token: Optional[str]) -> Optional[str]:
        """Validates a session token and returns the associated username if active."""
        if not token:
            return None
        now = time.time()
        with self._lock:
            entry = self._sessions.get(token)
            if not entry:
                return None
            user, expires_at = entry
            if now >= expires_at:
                del self._sessions[token]
                return None
            return user

    def revoke_token(self, token: Optional[str]) -> bool:
        """Revokes an existing session token."""
        if not token:
            return False
        with self._lock:
            return self._sessions.pop(token, None) is not None

    @staticmethod
    def extract_token_from_headers(headers: Mapping[str, str]) -> Optional[str]:
        """Extracts Bearer token or HttpOnly session cookie from HTTP headers."""
        auth_header = ""
        cookie_header = ""
        for k, v in headers.items():
            kl = k.lower()
            if kl == "authorization":
                auth_header = v or ""
            elif kl == "cookie":
                cookie_header = v or ""

        if auth_header.lower().startswith("bearer "):
            tok = auth_header[7:].strip()
            if tok:
                return tok

        if cookie_header:
            cookie = SimpleCookie()
            try:
                cookie.load(cookie_header)
                if SESSION_COOKIE_NAME in cookie:
                    return cookie[SESSION_COOKIE_NAME].value
            except Exception:
                pass

        return None

    def authenticate_request(self, headers: Mapping[str, str]) -> Tuple[bool, Optional[str]]:
        """
        Checks whether an incoming HTTP request is authorized.
        Returns (is_allowed, username_or_none).
        """
        if not self.auth_required:
            return True, self.username
        token = self.extract_token_from_headers(headers)
        user = self.validate_token(token)
        return (user is not None), user
