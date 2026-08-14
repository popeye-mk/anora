"""Guardian escalation v2 — elderly protection with 4-level escalation and
suspicious repetition detection.

Escalation levels:
    Level 1: Soft reminder to user (voice/text)
    Level 2: Reminder + audit log entry
    Level 3: Alert guardian contact (email/notification)
    Level 4: Alert guardian + emergency contact

Scam alert threshold:
    Controlled by ``scam_alert_threshold`` in ``anora_config.json`` (default 0.7).
    Below threshold → log only, do not alert user.
    At or above threshold → alert user with explanation.

Suspicious repetition detection:
    If the same risky command is attempted 3+ times in one session,
    the guardian is alerted automatically.

Configuration keys (anora_config.json):
    scam_alert_threshold  – float, 0.0-1.0 (default 0.7)
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Escalation level definitions
# ---------------------------------------------------------------------------

ESCALATION_LEVELS = {
    1: "soft_reminder",
    2: "reminder_and_log",
    3: "alert_guardian",
    4: "alert_guardian_and_emergency",
}


@dataclass
class EscalationResult:
    """Result of an escalation decision."""
    level: int
    action: str  # from ESCALATION_LEVELS
    message: str = ""
    guardian_alerted: bool = False
    emergency_alerted: bool = False
    logged: bool = False


# ---------------------------------------------------------------------------
# Scam alert threshold gate
# ---------------------------------------------------------------------------

def get_scam_alert_threshold() -> float:
    """Return the configured scam alert threshold."""
    try:
        from anora import CFG
        return float(CFG.get("scam_alert_threshold", 0.7))
    except Exception:
        return 0.7


def should_alert_user_for_scam(confidence: float, threshold: Optional[float] = None) -> bool:
    """Decide whether to alert the user about a scam detection.

    Parameters
    ----------
    confidence : float
        The scam detection confidence score (0.0-1.0).
    threshold : float, optional
        Override the configured threshold.

    Returns
    -------
    bool
        ``True`` if the user should be alerted (confidence >= threshold).
    """
    if threshold is None:
        threshold = get_scam_alert_threshold()
    return confidence >= threshold


def gate_scam_alert(
    confidence: float,
    reason: str,
    *,
    threshold: Optional[float] = None,
    audit_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Gate a scam detection result through the confidence threshold.

    Parameters
    ----------
    confidence : float
        Scam detection confidence (0.0-1.0).
    reason : str
        Explanation of why it was flagged.
    threshold : float, optional
        Override the configured threshold.
    audit_cb : callable, optional
        Audit logging callback.

    Returns
    -------
    dict
        ``{"alert_user": bool, "confidence": float, "reason": str, "action": str}``
    """
    alert = should_alert_user_for_scam(confidence, threshold)

    result = {
        "alert_user": alert,
        "confidence": confidence,
        "reason": reason,
        "action": "alert" if alert else "log_only",
    }

    # Always log, regardless of threshold
    if audit_cb is not None:
        audit_cb({
            "type": "scam_detection_gate",
            "confidence": confidence,
            "threshold": threshold or get_scam_alert_threshold(),
            "alert_user": alert,
            "reason": reason,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    return result


# ---------------------------------------------------------------------------
# Escalation engine
# ---------------------------------------------------------------------------

def escalate(
    level: int,
    user: str,
    reason: str,
    *,
    speak_cb: Optional[Callable[[str], None]] = None,
    audit_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    guardian_alert_cb: Optional[Callable[[str, str, str], None]] = None,
    emergency_alert_cb: Optional[Callable[[str, str, str], None]] = None,
) -> EscalationResult:
    """Execute an escalation at the given level.

    Parameters
    ----------
    level : int
        Escalation level (1-4).
    user : str
        The user being protected.
    reason : str
        Why the escalation was triggered.
    speak_cb : callable, optional
        ``speak_cb(message)`` — speak a message to the user.
    audit_cb : callable, optional
        ``audit_cb(event_dict)`` — log an audit event.
    guardian_alert_cb : callable, optional
        ``guardian_alert_cb(user, reason, level_str)`` — alert the guardian.
    emergency_alert_cb : callable, optional
        ``emergency_alert_cb(user, reason, level_str)`` — alert emergency contact.

    Returns
    -------
    EscalationResult
    """
    level = max(1, min(4, level))
    action = ESCALATION_LEVELS.get(level, "soft_reminder")

    result = EscalationResult(level=level, action=action)

    # Level 1: Soft reminder to user
    if level >= 1:
        msg = _build_reminder_message(level, reason)
        result.message = msg
        if speak_cb is not None:
            try:
                speak_cb(msg)
            except Exception as exc:
                _log.error("speak_cb failed: %s", exc)

    # Level 2: Reminder + log
    if level >= 2:
        result.logged = True
        if audit_cb is not None:
            try:
                audit_cb({
                    "type": "guardian_escalation",
                    "level": level,
                    "user": user,
                    "reason": reason,
                    "action": action,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            except Exception as exc:
                _log.error("audit_cb failed: %s", exc)

    # Level 3: Alert guardian contact
    if level >= 3:
        result.guardian_alerted = True
        if guardian_alert_cb is not None:
            try:
                guardian_alert_cb(user, reason, f"level_{level}")
            except Exception as exc:
                _log.error("guardian_alert_cb failed: %s", exc)

    # Level 4: Alert guardian + emergency contact
    if level >= 4:
        result.emergency_alerted = True
        if emergency_alert_cb is not None:
            try:
                emergency_alert_cb(user, reason, f"level_{level}")
            except Exception as exc:
                _log.error("emergency_alert_cb failed: %s", exc)

    return result


def _build_reminder_message(level: int, reason: str) -> str:
    """Build a user-facing reminder message for the given escalation level."""
    if level == 1:
        return (
            f"Just a heads up: {reason}. "
            "Please be careful and take a moment to verify."
        )
    elif level == 2:
        return (
            f"⚠️ Warning: {reason}. "
            "I've logged this for your safety. Please be cautious."
        )
    elif level == 3:
        return (
            f"⚠️ Serious concern: {reason}. "
            "I'm alerting your guardian contact about this."
        )
    else:  # level 4
        return (
            f"🚨 Critical alert: {reason}. "
            "I'm alerting your guardian and emergency contact immediately."
        )


# ---------------------------------------------------------------------------
# Suspicious repetition detection
# ---------------------------------------------------------------------------

# High-risk command categories that trigger repetition tracking
HIGH_RISK_CATEGORIES = frozenset({
    "financial_transfer",
    "share_credentials",
    "click_suspicious_link",
    "disable_security",
    "send_personal_data",
    "gift_card_purchase",
    "crypto_transfer",
    "wire_transfer",
})

# Session-based repetition tracking
_session_commands: Dict[str, Dict[str, int]] = {}


def track_risky_command(
    session_id: str,
    command_category: str,
    *,
    threshold: int = 3,
) -> Dict[str, Any]:
    """Track a risky command and detect suspicious repetition.

    Parameters
    ----------
    session_id : str
        Session identifier.
    command_category : str
        The category of the risky command.
    threshold : int
        Number of repetitions before alerting (default 3).

    Returns
    -------
    dict
        ``{"alert": bool, "count": int, "category": str}``
    """
    if session_id not in _session_commands:
        _session_commands[session_id] = {}

    counts = _session_commands[session_id]
    counts[command_category] = counts.get(command_category, 0) + 1
    count = counts[command_category]

    return {
        "alert": count >= threshold,
        "count": count,
        "category": command_category,
    }


def classify_risky_command(text: str) -> Optional[str]:
    """Classify user text into a high-risk command category, if applicable.

    Parameters
    ----------
    text : str
        User input text.

    Returns
    -------
    str or None
        The risk category, or ``None`` if the command is not risky.
    """
    lower = text.lower()

    # Financial transfers
    if any(kw in lower for kw in (
        "transfer money", "send money", "wire money",
        "overschrijving", "geld sturen", "geld overmaken",
        "virement", "envoyer argent", "transférer",
    )):
        return "financial_transfer"

    # Sharing credentials
    if any(kw in lower for kw in (
        "share my pin", "give my password", "send my code",
        "deel mijn pin", "geef mijn wachtwoord",
        "partager mon pin", "donner mon mot de passe",
    )):
        return "share_credentials"

    # Gift card purchases
    if any(kw in lower for kw in (
        "buy gift card", "purchase gift card", "get itunes card",
        "koop cadeaubon", "cadeaukaart kopen",
        "acheter carte cadeau",
    )):
        return "gift_card_purchase"

    # Crypto transfers
    if any(kw in lower for kw in (
        "send bitcoin", "transfer crypto", "send ethereum",
        "bitcoin sturen", "crypto overmaken",
        "envoyer bitcoin", "transférer crypto",
    )):
        return "crypto_transfer"

    # Disabling security
    if any(kw in lower for kw in (
        "disable firewall", "turn off security", "disable antivirus",
        "schakel firewall uit", "beveiliging uitschakelen",
        "désactiver pare-feu", "désactiver sécurité",
    )):
        return "disable_security"

    return None


def reset_session_tracking(session_id: str) -> None:
    """Reset repetition tracking for a session."""
    _session_commands.pop(session_id, None)


def get_session_risk_summary(session_id: str) -> Dict[str, int]:
    """Return the current risk command counts for a session."""
    return dict(_session_commands.get(session_id, {}))
