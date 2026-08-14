"""
Anora User Manager
==================

User CRUD operations, per-user authentication, and session binding.

Storage layout per user::

    data/users/{user_id}/memory/memory.json
    data/users/{user_id}/memory/memory_episodic.json
    data/users/{user_id}/memory/memory_procedural.json
    data/users/{user_id}/runtime/tasks.json
    data/users/{user_id}/runtime/notes.json
    data/users/{user_id}/runtime/reminders.json
    data/users/{user_id}/profile.json

Shared (not isolated)::

    data/knowledge/   — Belgium KB, knowledge cache, etc.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
USERS_DIR = os.path.join(BASE_DIR, "data", "users")
USERS_INDEX_FILE = os.path.join(USERS_DIR, "users.json")

# Default user for backward compatibility (single-user mode)
DEFAULT_USER_ID = "default"

# ── Per-user permission toggles ───────────────────────────────────────────
# These are the switches the admin sets during initial setup or later.
# Each maps to a simple bool. New permissions can be added here; existing
# user records that lack a key will fall back to the default.
DEFAULT_PERMISSIONS: Dict[str, bool] = {
    "internet":      True,   # web searches, knowledge lookups
    "microphone":    True,   # voice input / STT
    "location":      True,   # GPS / client-location sharing
    "file_access":   True,   # safe-folder file operations
    "learning":      True,   # auto-learn facts from conversation
    "remote_access": True,   # access via web console / API
    "tts":           True,   # text-to-speech output
}

PERMISSION_LABELS: Dict[str, str] = {
    "internet":      "Internet access (web search, knowledge)",
    "microphone":    "Microphone (voice commands)",
    "location":      "Location sharing (GPS)",
    "file_access":   "File operations (safe folder)",
    "learning":      "Auto-learn from conversations",
    "remote_access": "Remote / web console access",
    "tts":           "Text-to-speech output",
}


@dataclass
class UserRecord:
    """Persisted metadata for a single user account."""

    user_id: str
    display_name: str = ""
    role: str = "user"  # admin | user | guest
    pin_hash: str = ""  # SHA-256 of normalised PIN (empty = no PIN set)
    permissions: Dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_PERMISSIONS))
    created_ts: str = ""
    last_login_ts: str = ""
    disabled: bool = False
    setup_completed: bool = False  # True after initial permission wizard
    simplified_mode: bool = False  # Elderly-friendly: slower TTS, louder, limited commands


def _now_ts() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _hash_pin(pin: str) -> str:
    """Hash a normalised PIN for storage. Empty string → empty hash."""
    normalised = "".join(ch for ch in (pin or "").strip() if ch.isalnum())
    if not normalised:
        return ""
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _verify_pin(pin: str, pin_hash: str) -> bool:
    """Constant-time comparison of PIN against stored hash."""
    if not pin_hash:
        return False
    candidate = _hash_pin(pin)
    return secrets.compare_digest(candidate, pin_hash)


class UserManager:
    """Thread-safe user CRUD backed by ``data/users/users.json``."""

    def __init__(self, users_dir: str = USERS_DIR) -> None:
        self._lock = threading.Lock()
        self._users_dir = users_dir
        self._index_file = os.path.join(users_dir, "users.json")
        self._users: Dict[str, UserRecord] = {}
        self._ensure_dirs()
        self._load()

    # -- persistence --------------------------------------------------------

    def _ensure_dirs(self) -> None:
        os.makedirs(self._users_dir, exist_ok=True)

    def _load(self) -> None:
        if not os.path.isfile(self._index_file):
            self._bootstrap_default_user()
            return
        try:
            with open(self._index_file, "r", encoding="utf-8") as fh:
                raw: Dict[str, dict] = json.load(fh)
            known = {f.name for f in UserRecord.__dataclass_fields__.values()}
            for uid, data in raw.items():
                filtered = {k: v for k, v in data.items() if k in known}
                # Back-fill default permissions for records saved before 7A.2
                if "permissions" not in filtered or not filtered["permissions"]:
                    filtered["permissions"] = dict(DEFAULT_PERMISSIONS)
                else:
                    merged = dict(DEFAULT_PERMISSIONS)
                    merged.update(filtered["permissions"])
                    filtered["permissions"] = merged
                self._users[uid] = UserRecord(**filtered)
        except Exception:
            self._bootstrap_default_user()

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._index_file), exist_ok=True)
        tmp = self._index_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(
                {uid: asdict(rec) for uid, rec in self._users.items()},
                fh,
                indent=2,
                ensure_ascii=False,
            )
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self._index_file)

    def _bootstrap_default_user(self) -> None:
        """Create a ``default`` admin user when no index exists (migration)."""
        rec = UserRecord(
            user_id=DEFAULT_USER_ID,
            display_name="Default User",
            role="admin",
            created_ts=_now_ts(),
        )
        self._users[DEFAULT_USER_ID] = rec
        self._ensure_user_dirs(DEFAULT_USER_ID)
        self._save()

    # -- directory layout ---------------------------------------------------

    def _user_base(self, user_id: str) -> str:
        return os.path.join(self._users_dir, user_id)

    def _ensure_user_dirs(self, user_id: str) -> None:
        base = self._user_base(user_id)
        os.makedirs(os.path.join(base, "memory"), exist_ok=True)
        os.makedirs(os.path.join(base, "runtime"), exist_ok=True)

    # -- public API ---------------------------------------------------------

    def list_users(self) -> List[UserRecord]:
        with self._lock:
            return list(self._users.values())

    def get(self, user_id: str) -> Optional[UserRecord]:
        with self._lock:
            return self._users.get(user_id)

    def create_user(
        self,
        user_id: str,
        *,
        display_name: str = "",
        role: str = "user",
        pin: str = "",
        permissions: Optional[Dict[str, bool]] = None,
    ) -> UserRecord:
        """Create a new user. Raises ``ValueError`` if ``user_id`` exists."""
        # Sanitise user_id: lowercase alphanumeric + underscore only
        sanitised = "".join(ch for ch in user_id.lower() if ch.isalnum() or ch == "_")
        if not sanitised or len(sanitised) < 2:
            raise ValueError("user_id must be at least 2 alphanumeric characters")
        # Merge caller overrides onto defaults
        merged_perms = dict(DEFAULT_PERMISSIONS)
        if permissions:
            for k, v in permissions.items():
                if k in DEFAULT_PERMISSIONS:
                    merged_perms[k] = bool(v)
        with self._lock:
            if sanitised in self._users:
                raise ValueError(f"User '{sanitised}' already exists")
            rec = UserRecord(
                user_id=sanitised,
                display_name=display_name or sanitised,
                role=role if role in ("admin", "user", "guest") else "user",
                pin_hash=_hash_pin(pin),
                permissions=merged_perms,
                created_ts=_now_ts(),
                setup_completed=bool(permissions),
            )
            self._users[sanitised] = rec
            self._ensure_user_dirs(sanitised)
            self._save()
            return rec

    def delete_user(self, user_id: str, *, delete_data: bool = False) -> bool:
        """Delete a user. Cannot delete the ``default`` user."""
        if user_id == DEFAULT_USER_ID:
            raise ValueError("Cannot delete the default user")
        with self._lock:
            if user_id not in self._users:
                return False
            del self._users[user_id]
            self._save()
        if delete_data:
            user_dir = self._user_base(user_id)
            if os.path.isdir(user_dir):
                shutil.rmtree(user_dir, ignore_errors=True)
        return True

    def update_user(
        self,
        user_id: str,
        *,
        display_name: Optional[str] = None,
        role: Optional[str] = None,
        pin: Optional[str] = None,
        disabled: Optional[bool] = None,
        permissions: Optional[Dict[str, bool]] = None,
        simplified_mode: Optional[bool] = None,
    ) -> Optional[UserRecord]:
        """Update user fields. Returns updated record or None if not found."""
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return None
            if display_name is not None:
                rec.display_name = display_name
            if role is not None and role in ("admin", "user", "guest"):
                rec.role = role
            if pin is not None:
                rec.pin_hash = _hash_pin(pin)
            if disabled is not None:
                rec.disabled = disabled
            if permissions is not None:
                for k, v in permissions.items():
                    if k in DEFAULT_PERMISSIONS:
                        rec.permissions[k] = bool(v)
            if simplified_mode is not None:
                rec.simplified_mode = bool(simplified_mode)
            self._save()
            return rec

    def authenticate(self, user_id: str, pin: str) -> bool:
        """Verify a user's PIN. Returns True on match."""
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None or rec.disabled:
                return False
            if not rec.pin_hash:
                # No PIN set — authentication passes (backward compat)
                return True
            return _verify_pin(pin, rec.pin_hash)

    def record_login(self, user_id: str) -> None:
        with self._lock:
            rec = self._users.get(user_id)
            if rec:
                rec.last_login_ts = _now_ts()
                self._save()

    # -- path helpers (used by isolation layer) -----------------------------

    def user_memory_dir(self, user_id: str) -> str:
        return os.path.join(self._user_base(user_id), "memory")

    def user_runtime_dir(self, user_id: str) -> str:
        return os.path.join(self._user_base(user_id), "runtime")

    def user_file(self, user_id: str, relative_path: str) -> str:
        """Resolve a file path inside a user's data directory.

        ``relative_path`` is relative to the user's base, e.g.
        ``memory/memory.json`` or ``runtime/tasks.json``.
        """
        resolved = os.path.normpath(
            os.path.join(self._user_base(user_id), relative_path)
        )
        # Guard against path traversal
        if not resolved.startswith(os.path.normpath(self._user_base(user_id))):
            raise ValueError("Path traversal detected")
        return resolved

    # -- permission helpers -------------------------------------------------

    def has_permission(self, user_id: str, permission: str) -> bool:
        """Check if a user has a specific permission enabled."""
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None or rec.disabled:
                return False
            if rec.role == "admin":
                return True  # admins always have all permissions
            if rec.role == "guest":
                # Guests: only internet and tts (read-only experience)
                return permission in ("internet", "tts") and rec.permissions.get(permission, False)
            return rec.permissions.get(permission, DEFAULT_PERMISSIONS.get(permission, False))

    def set_permission(self, user_id: str, permission: str, enabled: bool) -> bool:
        """Toggle a single permission for a user. Returns False if user not found."""
        if permission not in DEFAULT_PERMISSIONS:
            return False
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return False
            rec.permissions[permission] = bool(enabled)
            self._save()
            return True

    def complete_setup(self, user_id: str) -> bool:
        """Mark user's initial setup as done."""
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return False
            rec.setup_completed = True
            self._save()
            return True

    def needs_setup(self, user_id: str) -> bool:
        """Return True if the user hasn't gone through initial setup yet."""
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return True
            return not rec.setup_completed
