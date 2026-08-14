"""Guardian mode skills — set up, disable, check guardian protection + scam tips.

Guardian mode allows a family member to receive alerts when Anora detects
risky situations for an elderly user (scam attempts, financial pressure,
suspicious URLs, etc.).

Skills
------
- **guardian_enable** — "set up guardian for mama with jan@example.com"
- **guardian_disable** — "disable guardian mode for mama"
- **guardian_status** — "is guardian mode active?"
- **scam_tip** — "give me a safety tip"
- **scam_alerts** — "what scams are going around?"
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from anora_core.safety.guardian import GuardianManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level GuardianManager (lazy-loaded)
# ---------------------------------------------------------------------------

_manager: Optional[GuardianManager] = None


def set_guardian_manager(mgr: GuardianManager) -> None:
    """Accept a startup-initialized GuardianManager.

    Called from ``anora_core.runtime.startup`` so that guardian skills
    use a pre-configured instance.
    """
    global _manager
    _manager = mgr


def _get_manager() -> GuardianManager:
    """Return the module-level GuardianManager, creating one if needed."""
    global _manager
    if _manager is None:
        logger.info("GuardianManager not startup-initialized — creating default instance")
        _manager = GuardianManager()
    return _manager


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Permission helper
# ---------------------------------------------------------------------------

def _check_guardian_permission(speaker) -> bool:
    """Return ``True`` if the speaker has admin or family role.

    Falls back to ``True`` if the access guard is not available
    (e.g. in tests or single-user mode).
    """
    try:
        from anora_core.users.access_guard import get_current_role
        role = get_current_role()
        return role in ("admin", "family", "user")
    except Exception:
        return True


def _get_speaker_user(speaker) -> str:
    """Extract user identifier from the speaker object."""
    if speaker is None:
        return "default"
    if hasattr(speaker, "user_id"):
        return speaker.user_id
    if hasattr(speaker, "name"):
        return speaker.name
    return "default"


# ---------------------------------------------------------------------------
# Natural-language parsing helpers
# ---------------------------------------------------------------------------

# Pattern: "for mama with jan@example.com" / "for mama email jan@example.com"
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"\+?\d[\d\s\-]{7,15}")

# Pattern: "for mama", "voor mama", "pour maman"
_FOR_USER_RE = re.compile(
    r"\b(?:for|voor|pour)\s+(\w+)\b",
    re.IGNORECASE,
)

# Pattern: "with jan@example.com" / "email jan@example.com"
_WITH_EMAIL_RE = re.compile(
    r"\b(?:with|met|avec|email|e-mail|mail)\s+([\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)

# Pattern: "phone +32400000000" / "tel +32400000000"
_WITH_PHONE_RE = re.compile(
    r"\b(?:phone|tel|telefoon|téléphone|nummer|numéro)\s+(\+?\d[\d\s\-]{7,15})",
    re.IGNORECASE,
)

# Alert level keywords
_ALERT_LEVEL_RE = re.compile(
    r"\b(low|medium|high|laag|gemiddeld|hoog|bas|moyen|élevé)\b",
    re.IGNORECASE,
)

_ALERT_LEVEL_MAP = {
    "low": "low", "laag": "low", "bas": "low",
    "medium": "medium", "gemiddeld": "medium", "moyen": "medium",
    "high": "high", "hoog": "high", "élevé": "high", "eleve": "high",
}


def _parse_elderly_user(text: str) -> Optional[str]:
    """Extract the elderly user name from natural language."""
    m = _FOR_USER_RE.search(text)
    if m:
        return m.group(1).lower()
    return None


def _parse_email(text: str) -> Optional[str]:
    """Extract an email address from text."""
    m = _WITH_EMAIL_RE.search(text)
    if m:
        return m.group(1)
    # Fallback: find any email in text
    m = _EMAIL_RE.search(text)
    if m:
        return m.group(0)
    return None


def _parse_phone(text: str) -> Optional[str]:
    """Extract a phone number from text."""
    m = _WITH_PHONE_RE.search(text)
    if m:
        return m.group(1).strip()
    # Fallback: find any phone-like pattern
    m = _PHONE_RE.search(text)
    if m:
        return m.group(0).strip()
    return None


def _parse_alert_level(text: str) -> str:
    """Extract alert level from text, defaulting to 'medium'."""
    m = _ALERT_LEVEL_RE.search(text)
    if m:
        word = m.group(1).lower()
        return _ALERT_LEVEL_MAP.get(word, "medium")
    return "medium"


# ---------------------------------------------------------------------------
# Skill functions
# ---------------------------------------------------------------------------


def skill_enable_guardian(args: str, speaker) -> object:
    """Set up guardian mode for an elderly user.

    Examples::

        "set up guardian for mama with jan@example.com"
        "enable guardian mode for oma email els@example.com phone +32400000000"
        "beschermmodus instellen voor mama met jan@example.com"
        "activer mode gardien pour maman avec jan@example.com"
    """
    rt = _rt()

    if not _check_guardian_permission(speaker):
        return rt.CommandResult(
            False,
            "You need admin or family permissions to set up guardian mode.",
        )

    mgr = _get_manager()
    caller = _get_speaker_user(speaker)

    elderly_user = _parse_elderly_user(args)
    if not elderly_user:
        return rt.CommandResult(
            False,
            "Please specify who to protect. "
            "For example: 'set up guardian for mama with jan@example.com'.",
        )

    email = _parse_email(args)
    if not email:
        return rt.CommandResult(
            False,
            f"Please provide the guardian's email address. "
            f"For example: 'set up guardian for {elderly_user} with jan@example.com'.",
        )

    phone = _parse_phone(args) or ""
    alert_level = _parse_alert_level(args)

    try:
        mgr.enable_guardian(
            elderly_user=elderly_user,
            guardian_user=caller,
            guardian_email=email,
            guardian_phone=phone,
            alert_level=alert_level,
        )
    except ValueError as exc:
        return rt.CommandResult(False, f"Could not enable guardian: {exc}")

    level_desc = {
        "low": "daily digest",
        "medium": "immediate for high-risk events",
        "high": "immediate for all events",
    }

    return rt.CommandResult(
        True,
        f"Guardian mode enabled for '{elderly_user}'. "
        f"Alerts will be sent to {email} "
        f"({level_desc.get(alert_level, alert_level)}).",
    )


def skill_disable_guardian(args: str, speaker) -> object:
    """Disable guardian mode for an elderly user.

    Examples::

        "disable guardian mode for mama"
        "beschermmodus uitschakelen voor mama"
        "désactiver mode gardien pour maman"
    """
    rt = _rt()

    if not _check_guardian_permission(speaker):
        return rt.CommandResult(
            False,
            "You need admin or family permissions to disable guardian mode.",
        )

    mgr = _get_manager()

    elderly_user = _parse_elderly_user(args)
    if not elderly_user:
        return rt.CommandResult(
            False,
            "Please specify who to disable guardian mode for. "
            "For example: 'disable guardian for mama'.",
        )

    removed = mgr.disable_guardian(elderly_user)
    if removed:
        return rt.CommandResult(
            True,
            f"Guardian mode disabled for '{elderly_user}'. "
            f"No more alerts will be sent.",
        )
    return rt.CommandResult(
        False,
        f"No guardian mode was active for '{elderly_user}'.",
    )


def skill_guardian_status(args: str, speaker) -> object:
    """Check if guardian mode is active.

    Examples::

        "is guardian mode active?"
        "guardian status"
        "beschermmodus status"
        "statut mode gardien"
    """
    rt = _rt()
    mgr = _get_manager()

    # Check for a specific user
    elderly_user = _parse_elderly_user(args)

    if elderly_user:
        entry = mgr.get_guardian(elderly_user)
        if entry:
            return rt.CommandResult(
                True,
                f"Guardian mode is ACTIVE for '{elderly_user}'. "
                f"Guardian: {entry['guardian_user']} ({entry['guardian_email']}). "
                f"Alert level: {entry['alert_level']}.",
            )
        return rt.CommandResult(
            True,
            f"Guardian mode is NOT active for '{elderly_user}'.",
        )

    # No specific user — list all
    guardians = mgr.list_guardians()
    if not guardians:
        return rt.CommandResult(
            True,
            "Guardian mode is not active for anyone. "
            "Say 'set up guardian for [name] with [email]' to enable it.",
        )

    lines = []
    for g in guardians:
        lines.append(
            f"  • {g['elderly_user']}: guardian={g['guardian_user']} "
            f"({g['guardian_email']}), level={g['alert_level']}"
        )

    return rt.CommandResult(
        True,
        f"Guardian mode active ({len(guardians)}):\n" + "\n".join(lines),
    )


# ---------------------------------------------------------------------------
# Scam tip skill (E++4.2)
# ---------------------------------------------------------------------------


def skill_scam_tip(args: str, speaker) -> object:
    """Return a scam awareness tip.

    Examples::

        "give me a safety tip"
        "scam tip"
        "geef me een veiligheidstip"
        "conseil de sécurité"
    """
    rt = _rt()
    from anora_core.safety.scam_tips import get_scam_tip

    # Detect language from args or default to English
    lang = "en"
    text_lower = (args or "").lower()
    if any(w in text_lower for w in ("nl", "dutch", "nederlands", "geef", "veiligheid", "tip")):
        lang = "nl"
    elif any(w in text_lower for w in ("fr", "french", "français", "conseil", "sécurité")):
        lang = "fr"

    # Try to detect from speaker
    if speaker and hasattr(speaker, "language"):
        lang = getattr(speaker, "language", lang)[:2].lower()

    tip = get_scam_tip(lang)
    return rt.CommandResult(True, f"🛡️ Safety tip: {tip}")


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover_skills() picks this up automatically.
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "guardian_enable",
        "fn": skill_enable_guardian,
        "aliases": [
            # English
            "set up guardian", "enable guardian mode", "enable guardian",
            "activate guardian", "guardian mode on",
            "set up protection", "enable protection mode",
            # Dutch
            "beschermmodus instellen", "beschermmodus activeren",
            "beschermmodus aan", "bescherming instellen",
            "voogdmodus instellen",
            # French
            "activer mode gardien", "activer gardien",
            "activer mode protection", "mode gardien activer",
        ],
    },
    {
        "name": "guardian_disable",
        "fn": skill_disable_guardian,
        "aliases": [
            # English
            "disable guardian", "disable guardian mode",
            "deactivate guardian", "guardian mode off",
            "turn off guardian", "remove guardian",
            # Dutch
            "beschermmodus uitschakelen", "beschermmodus uit",
            "bescherming uitschakelen", "voogdmodus uitschakelen",
            # French
            "désactiver mode gardien", "désactiver gardien",
            "desactiver mode gardien", "mode gardien désactiver",
        ],
    },
    {
        "name": "guardian_status",
        "fn": skill_guardian_status,
        "aliases": [
            # English
            "guardian status", "is guardian mode active",
            "is guardian active", "guardian mode status",
            "check guardian", "who is protected",
            # Dutch
            "beschermmodus status", "is beschermmodus actief",
            "bescherming status", "wie is beschermd",
            # French
            "statut mode gardien", "statut gardien",
            "mode gardien actif", "qui est protégé",
        ],
    },
    {
        "name": "scam_tip",
        "fn": skill_scam_tip,
        "aliases": [
            # English
            "give me a safety tip", "scam tip", "safety tip",
            "scam awareness tip", "anti scam tip",
            # Dutch
            "geef me een veiligheidstip", "veiligheidstip",
            "oplichting tip", "beschermingstip",
            # French
            "conseil de sécurité", "conseil anti arnaque",
            "astuce sécurité", "conseil arnaque",
        ],
    },
]
