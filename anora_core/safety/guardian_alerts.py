"""Guardian alert delivery — send notifications to guardians when risks are detected.

This module provides :func:`send_guardian_alert` which checks the
:class:`~anora_core.safety.guardian.GuardianManager` threshold and delivers
alerts via email + local audit log.

Alert types:
- ``scam_detected`` — phishing / scam text identified
- ``suspicious_url`` — URL flagged as malicious or homograph
- ``financial_risk`` — financial discussion with risk indicators
- ``authority_impersonation`` — fake police / bank / government
- ``romance_scam`` — romance scam pattern accumulation
- ``urgency_pressure`` — escalating urgency / pressure detected
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from anora_core.safety.guardian import GuardianManager

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_ALERTS_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__), os.pardir, os.pardir,
        "data", "runtime", "guardian_alerts.json",
    )
)

# Events that ALWAYS alert regardless of threshold
CRITICAL_EVENT_TYPES = frozenset({
    "financial_risk_high",
    "authority_impersonation",
})


# ---------------------------------------------------------------------------
# Alert log persistence
# ---------------------------------------------------------------------------

def _load_alerts(path: str) -> List[Dict[str, Any]]:
    """Load the append-only alert log."""
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def _append_alert(path: str, entry: Dict[str, Any]) -> None:
    """Append a single alert entry to the log file."""
    alerts = _load_alerts(path)
    alerts.append(entry)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(alerts, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def send_guardian_alert(
    elderly_user: str,
    event_type: str,
    details: str,
    risk_level: str,
    *,
    guardian_mgr: Optional[GuardianManager] = None,
    alerts_path: Optional[str] = None,
    email_cb: Optional[Callable[[str, str, str], None]] = None,
) -> Dict[str, Any]:
    """Send a guardian alert if the threshold is met.

    Parameters
    ----------
    elderly_user : str
        The user being protected.
    event_type : str
        Category of the event (e.g. ``"scam_detected"``).
    details : str
        Human-readable description of what happened.
    risk_level : str
        One of ``"low"``, ``"medium"``, ``"high"``.
    guardian_mgr : GuardianManager, optional
        Manager instance.  If ``None``, a default is created.
    alerts_path : str, optional
        Path to the alert log file.
    email_cb : callable, optional
        ``email_cb(to_email, subject, body)`` — called to deliver the
        email.  If ``None``, the alert is logged but not emailed.

    Returns
    -------
    dict
        ``{"alerted": bool, "reason": str, ...}``
    """
    if guardian_mgr is None:
        guardian_mgr = GuardianManager()
    if alerts_path is None:
        alerts_path = DEFAULT_ALERTS_PATH

    now = datetime.now(timezone.utc).isoformat()

    # Check if guardian is configured and threshold is met
    guardian = guardian_mgr.get_guardian(elderly_user)
    if guardian is None:
        _log.debug("No guardian for %s — alert not sent", elderly_user)
        return {"alerted": False, "reason": "no_guardian_configured"}

    # Critical events always alert
    is_critical = event_type in CRITICAL_EVENT_TYPES
    should_alert = is_critical or guardian_mgr.should_alert(elderly_user, risk_level)

    if not should_alert:
        _log.debug(
            "Guardian threshold not met for %s (risk=%s, threshold=%s)",
            elderly_user, risk_level, guardian.get("alert_level"),
        )
        return {"alerted": False, "reason": "below_threshold"}

    # Build alert entry
    alert_entry = {
        "timestamp": now,
        "elderly_user": elderly_user,
        "guardian_user": guardian["guardian_user"],
        "guardian_email": guardian["guardian_email"],
        "event_type": event_type,
        "risk_level": risk_level,
        "details": details,
        "is_critical": is_critical,
    }

    # Persist to log
    _append_alert(alerts_path, alert_entry)
    _log.info(
        "Guardian alert: %s for %s (risk=%s, type=%s)",
        guardian["guardian_email"], elderly_user, risk_level, event_type,
    )

    # Send email if callback provided
    if email_cb is not None:
        subject = f"[Anora Guardian] {_event_subject(event_type, risk_level)} — {elderly_user}"
        body = _format_alert_email(elderly_user, event_type, details, risk_level, now)
        try:
            email_cb(guardian["guardian_email"], subject, body)
            alert_entry["email_sent"] = True
        except Exception as exc:
            _log.error("Failed to send guardian email: %s", exc)
            alert_entry["email_sent"] = False
            alert_entry["email_error"] = str(exc)

    return {"alerted": True, "reason": "threshold_met", "entry": alert_entry}


def get_alert_history(
    elderly_user: Optional[str] = None,
    alerts_path: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Return recent guardian alerts, optionally filtered by user.

    Parameters
    ----------
    elderly_user : str, optional
        Filter to this user only.
    alerts_path : str, optional
        Path to the alert log.
    limit : int
        Maximum entries to return (most recent first).
    """
    if alerts_path is None:
        alerts_path = DEFAULT_ALERTS_PATH

    alerts = _load_alerts(alerts_path)
    if elderly_user:
        alerts = [a for a in alerts if a.get("elderly_user") == elderly_user]

    # Most recent first, limited
    return list(reversed(alerts[-limit:]))


# ---------------------------------------------------------------------------
# Email formatting helpers
# ---------------------------------------------------------------------------

def _event_subject(event_type: str, risk_level: str) -> str:
    """Generate a short subject line for the alert email."""
    subjects = {
        "scam_detected": "Scam attempt detected",
        "suspicious_url": "Suspicious URL detected",
        "financial_risk": "Financial risk detected",
        "financial_risk_high": "⚠️ HIGH Financial risk",
        "authority_impersonation": "⚠️ Authority impersonation detected",
        "romance_scam": "Romance scam pattern detected",
        "urgency_pressure": "Urgency pressure detected",
    }
    base = subjects.get(event_type, f"Alert: {event_type}")
    if risk_level == "high":
        return f"⚠️ {base}"
    return base


def _format_alert_email(
    elderly_user: str,
    event_type: str,
    details: str,
    risk_level: str,
    timestamp: str,
) -> str:
    """Format the full alert email body."""
    return (
        f"Anora Guardian Alert\n"
        f"{'=' * 40}\n\n"
        f"Protected person: {elderly_user}\n"
        f"Event type: {event_type}\n"
        f"Risk level: {risk_level.upper()}\n"
        f"Time: {timestamp}\n\n"
        f"Details:\n{details}\n\n"
        f"{'=' * 40}\n"
        f"This alert was sent by Anora's Guardian Mode.\n"
        f"If you believe this is a false alarm, no action is needed.\n"
        f"If you are concerned, please contact {elderly_user} directly.\n"
    )
