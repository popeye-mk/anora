"""
Role-Based Access Guard
=======================

Central enforcement point for role-based access control (RBAC).

Roles
-----
- **admin**: full access to everything.
- **user**: own data only (memory, tasks, notes). Cannot change config.
- **guest**: read-only. Can view data and use internet/TTS but cannot
  write memory, tasks, notes, or change config.

Usage::

    from anora_core.users.access_guard import check_write, check_admin, get_current_user

    # Block guests from writing
    if not check_write():
        return CommandResult(False, "Read-only access.")

    # Block non-admins from config changes
    if not check_admin():
        return CommandResult(False, "Admin access required.")
"""

from __future__ import annotations

from typing import Optional, Tuple

from anora_core.users.user_manager import DEFAULT_USER_ID, UserManager, UserRecord

# Singleton — set once at startup by anora.py or the dispatcher.
_manager: Optional[UserManager] = None

# ── Skills that are classified as write operations ────────────────────────
# Guests are blocked from these.  Non-exhaustive; the dispatcher also
# checks the permission system for fine-grained control.
WRITE_SKILLS = frozenset({
    # Tasks
    "taskadd", "task add", "taskdone", "task done", "taskdelete", "task delete",
    "taskclear", "task clear",
    # Notes
    "note", "add note", "deletenote", "delete note",
    # Memory
    "remember", "learn", "forget", "clearmemory", "clear memory",
    # Config
    "config", "set config",
    # User admin (already has own guard, but belt-and-suspenders)
    "create user", "delete user", "set pin", "disable user", "enable user",
    # Approvals / learning
    "approve", "reject", "cleanpending",
    # Ingest
    "ingest",
})

# ── Skills that require admin role ────────────────────────────────────────
ADMIN_ONLY_SKILLS = frozenset({
    "config", "set config",
    "create user", "delete user", "set pin", "disable user", "enable user",
    "list users", "permissions",
    "clearmemory", "clear memory",
    "cleanpending",
})

# ── Skill name → required permission mapping ─────────────────────────────
# If the user lacks the permission, the skill is blocked.
SKILL_PERMISSION_MAP = {
    # Internet-dependent skills
    "search": "internet",
    "google": "internet",
    "wiki": "internet",
    "wikipedia": "internet",
    "news": "internet",
    "weather": "internet",
    "speedtest": "internet",
    # File access
    "read file": "file_access",
    "write file": "file_access",
    "list files": "file_access",
    "search files": "file_access",
    # Learning
    "learn": "learning",
    "approve": "learning",
    "reject": "learning",
}


def init_guard(manager: UserManager) -> None:
    """Set the UserManager singleton. Called once at startup."""
    global _manager
    _manager = manager


def _get_manager() -> UserManager:
    global _manager
    if _manager is None:
        _manager = UserManager()
    return _manager


def get_current_user() -> Tuple[str, Optional[UserRecord]]:
    """Return (user_id, UserRecord) for the current request context."""
    try:
        import anora
        ctx = anora._active_request_context[0]
        uid = getattr(ctx, "user_id", DEFAULT_USER_ID)
    except Exception:
        uid = DEFAULT_USER_ID
    rec = _get_manager().get(uid)
    return uid, rec


def get_current_role() -> str:
    """Return the role string for the current request user."""
    _, rec = get_current_user()
    if rec is None:
        return "guest"
    return rec.role


def check_admin() -> bool:
    """Return True if the current user is an admin."""
    return get_current_role() == "admin"


def check_write() -> bool:
    """Return True if the current user may perform write operations.

    Admins and regular users can write; guests cannot.
    """
    return get_current_role() in ("admin", "user")


def check_skill_access(skill_name: str) -> Tuple[bool, str]:
    """Check whether the current user may execute ``skill_name``.

    Returns ``(allowed, reason)``.  An empty reason means access granted.
    """
    uid, rec = get_current_user()

    # Unknown / disabled user → block everything except read
    if rec is None or rec.disabled:
        return False, "Your account is disabled or unknown."

    role = rec.role

    # Admin → always allowed
    if role == "admin":
        return True, ""

    normalised = skill_name.strip().lower()

    # Admin-only skills
    if normalised in ADMIN_ONLY_SKILLS:
        return False, "This command requires admin access."

    # Guest → read-only (block all writes)
    if role == "guest" and normalised in WRITE_SKILLS:
        return False, "Read-only access — you cannot make changes."

    # Permission-gated skills
    required_perm = SKILL_PERMISSION_MAP.get(normalised)
    if required_perm and not _get_manager().has_permission(uid, required_perm):
        return False, f"You don't have the '{required_perm}' permission."

    return True, ""
