"""
Anora Server Auth Module
========================

Rate limiting, session approval cache, token management,
IP filtering, and remote server bootstrap.

Public API:
- RateLimiter
- SessionApprovalCache
- TokenManager
- ip_allowed(ip, cfg)
- start_remote_server(speaker, cfg, ...)
"""

import os
import secrets
import socket
import threading
import time
from typing import Any, Callable, Dict, List, Optional


# ---------------------------------------------------------------------------
# Network / PIN bootstrap helpers (formerly inline in anora.py)
# ---------------------------------------------------------------------------

def get_lan_allowed_origins(port: int = 8787) -> list:
    """Build allowed-origin list from all active local adapter IPs (dynamic LAN support)."""
    ips = {"127.0.0.1", "localhost"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            addr = info[4][0]
            if ":" not in addr and not addr.startswith("169.254."):
                ips.add(addr)
    except Exception:
        pass
    origins = []
    for ip in sorted(ips):
        origins.append(f"https://{ip}:{port}")
        origins.append(f"http://{ip}:{port}")
    return origins


def load_pin() -> str:
    """Load PIN from JARVIS_PIN environment variable only. No fallback to plaintext files."""
    env_pin = os.environ.get("JARVIS_PIN", "").strip()
    if env_pin:
        return env_pin
    print("[WARNING] No JARVIS_PIN environment variable set. PIN is unset — high-risk actions will be blocked.")
    print("[SECURITY] Set JARVIS_PIN in your environment to enable remote access. Example: set JARVIS_PIN=123456")
    return ""


def normalize_pin_value(raw: str) -> str:
    """Normalize and validate PIN: accept 6+ alphanumeric characters (digits + letters)."""
    text = str(raw or "").strip()
    normalized = "".join(ch for ch in text if ch.isalnum())
    if len(normalized) < 6:
        print(f"[SECURITY WARNING] PIN too weak: '{text}' normalizes to '{normalized}' ({len(normalized)} chars). "
              f"Use 6+ alphanumeric characters (e.g., 'Anora2024' or '123456'). "
              f"Setting PIN to empty — high-risk actions will be blocked until a strong PIN is configured.")
        return ""
    if normalized.isdigit():
        print(f"[SECURITY NOTICE] PIN '{normalized}' is numeric-only. Consider adding letters for better security.")
    return normalized


class RateLimiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.events: List[float] = []

    def allow(self, limit_per_minute: int) -> bool:
        with self.lock:
            now = time.time()
            self.events = [event for event in self.events if now - event < 60]
            if len(self.events) >= limit_per_minute:
                return False
            self.events.append(now)
            return True


class SessionApprovalCache:
    """Track IP addresses that have validated PIN (no approval needed)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.approved_ips: Dict[str, float] = {}  # ip -> expiry timestamp

    def approve(self, ip: str, ttl_seconds: int = 3600) -> None:
        """Mark an IP as approved (PIN verified); no more approvals needed."""
        expiry = time.time() + max(60, int(ttl_seconds))
        with self.lock:
            self.approved_ips[ip] = expiry

    def is_approved(self, ip: str) -> bool:
        """Check if IP is currently approved."""
        now = time.time()
        with self.lock:
            exp = self.approved_ips.get(ip)
            if exp is None:
                return False
            if now > exp:
                del self.approved_ips[ip]
                return False
            return True

    def purge(self) -> None:
        """Remove expired approvals."""
        now = time.time()
        with self.lock:
            expiring = [ip for ip, exp in self.approved_ips.items() if now > exp]
            for ip in expiring:
                del self.approved_ips[ip]


class TokenManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.tokens: Dict[str, float] = {}

    def issue(self, ttl_seconds: int) -> str:
        token = f"tk_{secrets.token_hex(16)}{int(time.time())}"
        expires = time.time() + max(30, int(ttl_seconds))
        with self.lock:
            self.tokens[token] = expires
        return token

    def validate(self, token: str) -> bool:
        now = time.time()
        with self.lock:
            exp = self.tokens.get(token)
            if exp is None:
                return False
            if now > exp:
                del self.tokens[token]
                return False
            return True

    def purge(self) -> None:
        now = time.time()
        with self.lock:
            for token, exp in list(self.tokens.items()):
                if now > exp:
                    del self.tokens[token]

    def revoke(self, token: str) -> bool:
        token = str(token or "").strip()
        if not token:
            return False
        with self.lock:
            if token in self.tokens:
                del self.tokens[token]
                return True
            return False

    def revoke_all(self) -> int:
        with self.lock:
            count = len(self.tokens)
            self.tokens.clear()
            return count


class AuthGuard:
    """Encapsulates origin validation, IP blocking, and brute-force tracking.

    Extracted from server.py closures so auth logic lives in the security domain.
    """

    def __init__(
        self,
        allowed_origins: set,
        fail_limit: int,
        fail_window_seconds: int,
        block_duration_seconds: int,
        audit_fn: Callable,
        security_alert_fn: Callable,
        brute_force_shutdown_fn: Optional[Callable] = None,
    ) -> None:
        self._allowed_origins = allowed_origins
        self._fail_limit = fail_limit
        self._fail_window_seconds = fail_window_seconds
        self._block_duration_seconds = block_duration_seconds
        self._audit = audit_fn
        self._security_alert = security_alert_fn
        self._brute_force_shutdown = brute_force_shutdown_fn

        self._lock = threading.Lock()
        self._failures: Dict[str, list] = {}
        self._blocked_until: Dict[str, float] = {}

    # -- origin helpers --------------------------------------------------

    @staticmethod
    def normalize_origin(origin: str) -> str:
        return str(origin or "").strip().rstrip("/").lower()

    def is_origin_allowed(self, origin: str) -> bool:
        if not self._allowed_origins:
            return False
        return self.normalize_origin(origin) in self._allowed_origins

    # -- IP blocking / brute-force ---------------------------------------

    def is_ip_blocked(self, ip: str) -> float:
        """Return remaining block seconds for *ip*, or 0.0 if not blocked."""
        now = time.time()
        with self._lock:
            until = float(self._blocked_until.get(ip, 0.0) or 0.0)
            if until <= now:
                self._blocked_until.pop(ip, None)
                return 0.0
            return until - now

    def register_auth_failure(self, ip: str, path: str, reason: str) -> bool:
        """Record a failed auth attempt; return True if IP is now blocked."""
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(ip, []) if now - t <= self._fail_window_seconds]
            recent.append(now)
            self._failures[ip] = recent
            should_block = len(recent) >= self._fail_limit
            if should_block:
                self._blocked_until[ip] = now + self._block_duration_seconds
                self._failures.pop(ip, None)

        if should_block:
            event = {
                "type": "remote_bruteforce_blocked",
                "ip": ip,
                "path": path,
                "reason": reason,
                "duration_seconds": self._block_duration_seconds,
                "fail_limit": self._fail_limit,
                "fail_window_seconds": self._fail_window_seconds,
            }
            self._audit(event)
            try:
                self._security_alert(event)
            except Exception as exc:
                self._audit({"type": "security_alert_error", "error": str(exc)})
            if self._brute_force_shutdown:
                try:
                    self._brute_force_shutdown(event)
                except Exception as exc:
                    self._audit({"type": "security_shutdown_error", "error": str(exc)})
        return should_block

    def clear_auth_failures(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)


def ip_allowed(ip: str, cfg: dict) -> bool:
    return any(ip.startswith(prefix) for prefix in cfg["allow_remote_ip_prefixes"])


def start_remote_server(
    speaker,
    cfg: dict,
    remote_html: str,
    normalize_pin_value_fn: Callable,
    ip_allowed_fn: Callable,
    rate_limiter: RateLimiter,
    tokens: TokenManager,
    session_approvals: SessionApprovalCache,
    audit_fn: Callable,
    require_approval_fn: Callable,
    handle_command_fn: Callable,
    localized_text_fn: Callable,
    security_alert_fn: Callable,
    get_config_cb: Callable,
    save_config_cb: Callable,
) -> None:
    import server as remote_server_mod

    def _shutdown_on_bruteforce(event: dict) -> None:
        if not bool(cfg.get("shutdown_on_remote_bruteforce", True)):
            audit_fn({"type": "security_shutdown_skipped", "reason": "config_disabled"})
            return

        delay_seconds = max(0, int(cfg.get("shutdown_on_remote_bruteforce_delay_seconds", 2)))
        audit_fn({
            "type": "security_shutdown_scheduled",
            "delay_seconds": delay_seconds,
            "event_type": str(event.get("type", "unknown")),
        })

        def _do_shutdown() -> None:
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            audit_fn({"type": "security_shutdown_now", "reason": "remote_bruteforce_blocked"})
            os._exit(3)

        threading.Thread(target=_do_shutdown, daemon=True).start()

    remote_server_mod.start_remote_server(
        speaker=speaker,
        cfg=cfg,
        remote_html=remote_html,
        normalize_pin_value=normalize_pin_value_fn,
        ip_allowed=ip_allowed_fn,
        rate_allow=rate_limiter.allow,
        tokens=tokens,
        session_approvals=session_approvals,
        audit=audit_fn,
        require_approval=require_approval_fn,
        handle_command=handle_command_fn,
        localized_text=localized_text_fn,
        security_alert=security_alert_fn,
        brute_force_shutdown=_shutdown_on_bruteforce,
        get_config_cb=get_config_cb,
        save_config_cb=save_config_cb,
    )
