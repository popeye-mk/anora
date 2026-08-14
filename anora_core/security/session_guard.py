"""
anora_core/security/session_guard.py

Session fixation and replay attack protection for Anora.

Attack vectors covered:
  - Session fixation: attacker pre-sets session ID before auth
  - Session replay: reuse of an old/stolen session token
  - Session hijacking: stolen token used from different context
  - Concurrent session abuse: same token used from multiple IPs simultaneously
  - Session ID prediction: weak/sequential IDs

Design:
  - Sessions are regenerated on every successful auth (fixes fixation)
  - Tokens are bound to issuing context (user agent hash) 
  - Replay window: tokens rejected if > max_age seconds old
  - Concurrent IP limit: alert if same token used from 2+ IPs
  - All session IDs are cryptographically random (128 bits)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config defaults
# ---------------------------------------------------------------------------

DEFAULT_MAX_AGE_SECONDS = 3600          # 1 hour
DEFAULT_MAX_CONCURRENT_IPS = 1          # 1 IP per session (strict)
SESSION_ID_BYTES = 16                   # 128-bit session IDs
REPLAY_WINDOW_SECONDS = 300             # tokens seen before are rejected for 5 min


# ---------------------------------------------------------------------------
# Session record
# ---------------------------------------------------------------------------

@dataclass
class SessionRecord:
    session_id: str
    user: str
    issued_at: float
    last_seen: float
    context_hash: str                   # hash of user-agent / speaker ID
    seen_ips: set[str] = field(default_factory=set)
    invalidated: bool = False
    invalidation_reason: str = ""

    def is_expired(self, max_age: float = DEFAULT_MAX_AGE_SECONDS) -> bool:
        return (time.time() - self.issued_at) > max_age

    def age_seconds(self) -> float:
        return time.time() - self.issued_at


# ---------------------------------------------------------------------------
# Guard
# ---------------------------------------------------------------------------

class SessionGuard:
    """
    Manages session lifecycle with fixation and replay protection.

    Wire into server.py auth flow:
        guard = get_session_guard()

        # On login:
        session_id = guard.create_session(user, context_hash, ip)

        # On each request:
        result = guard.validate(session_id, context_hash, ip)
        if not result.valid:
            return 401

        # On logout:
        guard.invalidate(session_id, reason="logout")
    """

    def __init__(self,
                 max_age: float = DEFAULT_MAX_AGE_SECONDS,
                 max_concurrent_ips: int = DEFAULT_MAX_CONCURRENT_IPS):
        self._sessions: dict[str, SessionRecord] = {}
        self._seen_ids: set[str] = set()   # all IDs ever issued (replay detection)
        self._lock = Lock()
        self.max_age = max_age
        self.max_concurrent_ips = max_concurrent_ips

    # ------------------------------------------------------------------
    # Session creation
    # ------------------------------------------------------------------

    def create_session(self, user: str, context_hash: str,
                       ip: str = "") -> str:
        """
        Create a new cryptographically random session ID.
        Always generates a fresh ID — never reuses existing ones.
        This is the fix for session fixation: the server always decides the ID.
        """
        session_id = self._generate_id()
        now = time.time()

        record = SessionRecord(
            session_id=session_id,
            user=user,
            issued_at=now,
            last_seen=now,
            context_hash=context_hash,
            seen_ips={ip} if ip else set(),
        )

        with self._lock:
            self._sessions[session_id] = record
            self._seen_ids.add(session_id)

        logger.info("session_created user=%s session_id=%.8s... ip=%s", user, session_id, ip)
        return session_id

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @dataclass
    class ValidationResult:
        valid: bool
        reason: str = ""
        session: Optional["SessionRecord"] = None
        alert: bool = False             # True = log security event
        alert_type: str = ""

    def validate(self, session_id: str, context_hash: str,
                 ip: str = "") -> "SessionGuard.ValidationResult":
        """
        Validate a session ID on every request.
        Returns ValidationResult — check .valid before proceeding.
        """
        if not session_id:
            return self.ValidationResult(valid=False, reason="no_session_id")

        with self._lock:
            # Replay detection: was this ID ever issued by us?
            # If it's not in _seen_ids at all, it was never issued — reject
            if session_id not in self._seen_ids:
                logger.warning("session_fixation_attempt unknown_id=%.8s... ip=%s",
                               session_id, ip)
                return self.ValidationResult(
                    valid=False, reason="unknown_session_id",
                    alert=True, alert_type="session_fixation"
                )

            # Does it still exist (not invalidated)?
            record = self._sessions.get(session_id)
            if record is None:
                # ID was issued but session no longer exists — replay of old token
                logger.warning("session_replay_attempt id=%.8s... ip=%s",
                               session_id, ip)
                return self.ValidationResult(
                    valid=False, reason="session_expired_or_invalidated",
                    alert=True, alert_type="session_replay"
                )

            if record.invalidated:
                return self.ValidationResult(
                    valid=False,
                    reason=f"session_invalidated:{record.invalidation_reason}",
                    alert=True, alert_type="use_after_invalidation"
                )

            # Expiry check
            if record.is_expired(self.max_age):
                record.invalidated = True
                record.invalidation_reason = "expired"
                del self._sessions[session_id]
                return self.ValidationResult(
                    valid=False, reason="session_expired"
                )

            # Context binding check (detects stolen tokens used from wrong context)
            if context_hash and record.context_hash:
                if not hmac.compare_digest(context_hash, record.context_hash):
                    logger.warning(
                        "session_context_mismatch id=%.8s... expected=%.8s... got=%.8s...",
                        session_id, record.context_hash, context_hash
                    )
                    return self.ValidationResult(
                        valid=False, reason="context_mismatch",
                        alert=True, alert_type="session_hijacking"
                    )

            # Concurrent IP check
            if ip:
                record.seen_ips.add(ip)
                if len(record.seen_ips) > self.max_concurrent_ips:
                    logger.warning(
                        "session_concurrent_ips id=%.8s... ips=%s",
                        session_id, record.seen_ips
                    )
                    # Alert but don't block — could be NAT/proxy
                    # Invalidate if wildly different IPs (>2)
                    if len(record.seen_ips) > 2:
                        record.invalidated = True
                        record.invalidation_reason = "concurrent_ip_abuse"
                        del self._sessions[session_id]
                        return self.ValidationResult(
                            valid=False, reason="concurrent_ip_abuse",
                            alert=True, alert_type="session_hijacking"
                        )
                    return self.ValidationResult(
                        valid=True, session=record,
                        alert=True, alert_type="concurrent_ip_warning"
                    )

            # All good — update last seen
            record.last_seen = time.time()
            return self.ValidationResult(valid=True, session=record)

    # ------------------------------------------------------------------
    # Rotation (call after privilege change, e.g. PIN confirmation)
    # ------------------------------------------------------------------

    def rotate(self, old_session_id: str, context_hash: str,
               ip: str = "") -> Optional[str]:
        """
        Invalidate old session and issue a new one.
        Call this after PIN auth or any privilege elevation.
        Prevents fixation: even if attacker knew old ID, new one is fresh.
        """
        with self._lock:
            old = self._sessions.get(old_session_id)
            if old is None:
                return None
            user = old.user
            old.invalidated = True
            old.invalidation_reason = "rotated"
            del self._sessions[old_session_id]

        new_id = self.create_session(user, context_hash, ip)
        logger.info("session_rotated user=%s old=%.8s... new=%.8s...",
                    user, old_session_id, new_id)
        return new_id

    # ------------------------------------------------------------------
    # Invalidation
    # ------------------------------------------------------------------

    def invalidate(self, session_id: str, reason: str = "logout") -> bool:
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return False
            record.invalidated = True
            record.invalidation_reason = reason
            del self._sessions[session_id]
        logger.info("session_invalidated id=%.8s... reason=%s", session_id, reason)
        return True

    def invalidate_all_for_user(self, user: str, reason: str = "force_logout") -> int:
        """Invalidate every active session for a given user (e.g. after PIN change)."""
        with self._lock:
            to_remove = [sid for sid, r in self._sessions.items() if r.user == user]
            for sid in to_remove:
                self._sessions[sid].invalidated = True
                self._sessions[sid].invalidation_reason = reason
                del self._sessions[sid]
        logger.info("session_invalidate_all user=%s count=%d", user, len(to_remove))
        return len(to_remove)

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def purge_expired(self) -> int:
        """Remove expired sessions. Call periodically (e.g. every 10 min)."""
        with self._lock:
            expired = [sid for sid, r in self._sessions.items()
                       if r.is_expired(self.max_age)]
            for sid in expired:
                del self._sessions[sid]
        return len(expired)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _generate_id(self) -> str:
        """Generate a cryptographically random session ID."""
        return secrets.token_hex(SESSION_ID_BYTES)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)


# ---------------------------------------------------------------------------
# Context hash helper
# ---------------------------------------------------------------------------

def build_context_hash(speaker_id: str, user_agent: str = "") -> str:
    """
    Build a stable context hash from speaker identity + optional user agent.
    Used to bind sessions to a specific client context.
    Not a secret — just a consistency check.
    """
    raw = f"{speaker_id}:{user_agent}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_guard: Optional[SessionGuard] = None


def get_session_guard() -> SessionGuard:
    global _guard
    if _guard is None:
        _guard = SessionGuard()
    return _guard
