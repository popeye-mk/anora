"""User management skills: list users, create user, delete user, user permissions."""

from anora_core.users.user_manager import (
    DEFAULT_USER_ID,
    PERMISSION_LABELS,
    UserManager,
)

# Module-level manager instance (lazy-initialised on first use)
_manager = None


def _get_manager() -> UserManager:
    global _manager
    if _manager is None:
        _manager = UserManager()
    return _manager


def _rt():
    import anora
    return anora


def _require_admin(speaker) -> bool:
    """Check caller is admin. Returns True if authorised."""
    rt = _rt()
    ctx = rt._active_request_context[0]
    uid = getattr(ctx, "user_id", "default")
    rec = _get_manager().get(uid)
    return rec is not None and rec.role == "admin"


# ── Skills ────────────────────────────────────────────────────────────────

def skill_list_users(args, speaker):
    del args
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    users = _get_manager().list_users()
    if not users:
        return rt.CommandResult(True, "No users found.")
    lines = ["Users:"]
    for u in users:
        status = "disabled" if u.disabled else u.role
        setup = " (setup pending)" if not u.setup_completed else ""
        lines.append(f"  • {u.user_id} — {u.display_name} [{status}]{setup}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_create_user(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    parts = (args or "").strip().split(None, 1)
    if not parts:
        return rt.CommandResult(False, "Usage: create user <username> [display name]")
    uid = parts[0].lower()
    display = parts[1] if len(parts) > 1 else uid
    try:
        rec = _get_manager().create_user(uid, display_name=display, role="user")
        return rt.CommandResult(True, f"User '{rec.user_id}' created ({rec.display_name}). "
                                      f"Set their PIN with: set pin {rec.user_id} <pin>")
    except ValueError as exc:
        return rt.CommandResult(False, str(exc))


def skill_delete_user(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    uid = (args or "").strip().lower()
    if not uid:
        return rt.CommandResult(False, "Usage: delete user <username>")
    if uid == DEFAULT_USER_ID:
        return rt.CommandResult(False, "Cannot delete the default admin user.")
    try:
        ok = _get_manager().delete_user(uid, delete_data=False)
        if ok:
            return rt.CommandResult(True, f"User '{uid}' deleted. Their data is kept — "
                                          f"use 'purge user {uid}' to remove data too.")
        return rt.CommandResult(False, f"User '{uid}' not found.")
    except ValueError as exc:
        return rt.CommandResult(False, str(exc))


def skill_set_user_pin(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    parts = (args or "").strip().split(None, 1)
    if len(parts) < 2:
        return rt.CommandResult(False, "Usage: set pin <username> <new_pin>")
    uid, new_pin = parts[0].lower(), parts[1]
    rec = _get_manager().update_user(uid, pin=new_pin)
    if rec is None:
        return rt.CommandResult(False, f"User '{uid}' not found.")
    return rt.CommandResult(True, f"PIN updated for '{uid}'.")


def skill_user_permissions(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    parts = (args or "").strip().split()
    if not parts:
        return rt.CommandResult(False, "Usage: permissions <username> [permission on/off]")

    uid = parts[0].lower()
    mgr = _get_manager()
    rec = mgr.get(uid)
    if rec is None:
        return rt.CommandResult(False, f"User '{uid}' not found.")

    # Show permissions
    if len(parts) == 1:
        lines = [f"Permissions for {uid}:"]
        for key, label in PERMISSION_LABELS.items():
            state = "✓" if rec.permissions.get(key, False) else "✗"
            lines.append(f"  {state} {label}")
        lines.append(f"\nTo change: permissions {uid} <name> on/off")
        return rt.CommandResult(True, "\n".join(lines))

    # Toggle a permission
    if len(parts) >= 3:
        perm_name = parts[1].lower()
        toggle = parts[2].lower()
        if perm_name not in PERMISSION_LABELS:
            valid = ", ".join(PERMISSION_LABELS.keys())
            return rt.CommandResult(False, f"Unknown permission '{perm_name}'. Valid: {valid}")
        enabled = toggle in ("on", "yes", "true", "1", "enable")
        mgr.set_permission(uid, perm_name, enabled)
        state_word = "enabled" if enabled else "disabled"
        return rt.CommandResult(True, f"{PERMISSION_LABELS[perm_name]} {state_word} for {uid}.")

    return rt.CommandResult(False, "Usage: permissions <username> [permission on/off]")


def skill_disable_user(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    uid = (args or "").strip().lower()
    if not uid:
        return rt.CommandResult(False, "Usage: disable user <username>")
    if uid == DEFAULT_USER_ID:
        return rt.CommandResult(False, "Cannot disable the default admin.")
    rec = _get_manager().update_user(uid, disabled=True)
    if rec is None:
        return rt.CommandResult(False, f"User '{uid}' not found.")
    return rt.CommandResult(True, f"User '{uid}' disabled.")


def skill_enable_user(args, speaker):
    rt = _rt()
    if not _require_admin(speaker):
        return rt.CommandResult(False, "Only admins can manage users.")
    uid = (args or "").strip().lower()
    if not uid:
        return rt.CommandResult(False, "Usage: enable user <username>")
    rec = _get_manager().update_user(uid, disabled=False)
    if rec is None:
        return rt.CommandResult(False, f"User '{uid}' not found.")
    return rt.CommandResult(True, f"User '{uid}' enabled.")


SKILLS = [
    {
        "name": "list users",
        "fn": skill_list_users,
        "aliases": ["users", "show users", "who are the users"],
    },
    {
        "name": "create user",
        "fn": skill_create_user,
        "aliases": ["add user", "new user"],
    },
    {
        "name": "delete user",
        "fn": skill_delete_user,
        "aliases": ["remove user"],
    },
    {
        "name": "set pin",
        "fn": skill_set_user_pin,
        "aliases": ["change pin", "reset pin", "user pin"],
    },
    {
        "name": "permissions",
        "fn": skill_user_permissions,
        "aliases": ["user permissions", "show permissions", "set permissions"],
    },
    {
        "name": "disable user",
        "fn": skill_disable_user,
        "aliases": ["block user", "suspend user"],
    },
    {
        "name": "enable user",
        "fn": skill_enable_user,
        "aliases": ["unblock user", "unsuspend user", "activate user"],
    },
]
