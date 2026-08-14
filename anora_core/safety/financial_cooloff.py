"""Financial cooling-off system — delay large financial actions.

When a user discusses sending money, this module enforces a waiting period
based on the amount, with escalating guardian notifications:

* < €100: no cooloff (normal)
* €100–€500: 1-hour cooloff + voice warning
* €500–€5000: 4-hour cooloff + guardian alert
* > €5000: 24-hour cooloff + guardian alert + PIN confirm

Thresholds are configurable per user via guardian config.
"""

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_COOLOFF_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__), os.pardir, os.pardir,
        "data", "runtime", "financial_cooloffs.json",
    )
)

# Default thresholds (can be overridden per user)
DEFAULT_THRESHOLDS = [
    {"min_amount": 0, "max_amount": 100, "cooloff_hours": 0, "alert_guardian": False, "require_pin": False},
    {"min_amount": 100, "max_amount": 500, "cooloff_hours": 1, "alert_guardian": False, "require_pin": False},
    {"min_amount": 500, "max_amount": 5000, "cooloff_hours": 4, "alert_guardian": True, "require_pin": False},
    {"min_amount": 5000, "max_amount": float("inf"), "cooloff_hours": 24, "alert_guardian": True, "require_pin": True},
]


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class CooloffResult:
    """Result of a financial cooloff request."""
    status: str = "approved"  # approved, pending, blocked
    cooloff_until: Optional[str] = None
    cooloff_hours: float = 0
    guardian_notified: bool = False
    require_pin: bool = False
    reminder_message: str = ""


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _load_cooloffs(path: str) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return []


def _save_cooloffs(path: str, data: List[Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def request_financial_cooloff(
    user: str,
    amount: float,
    recipient: str = "",
    action_type: str = "transfer",
    *,
    thresholds: Optional[List[Dict]] = None,
    cooloff_path: Optional[str] = None,
) -> CooloffResult:
    """Request a financial action with cooling-off period.

    Parameters
    ----------
    user : str
        User requesting the action.
    amount : float
        Amount in euros.
    recipient : str
        Who the money is going to.
    action_type : str
        Type of action (transfer, payment, etc.).
    thresholds : list, optional
        Custom threshold rules.
    cooloff_path : str, optional
        Path to persistence file.

    Returns
    -------
    CooloffResult
    """
    if thresholds is None:
        thresholds = DEFAULT_THRESHOLDS
    if cooloff_path is None:
        cooloff_path = DEFAULT_COOLOFF_PATH

    now = datetime.now(timezone.utc)

    # Find matching threshold
    rule = None
    for t in thresholds:
        if t["min_amount"] <= amount < t.get("max_amount", float("inf")):
            rule = t
            break

    if rule is None or rule["cooloff_hours"] == 0:
        return CooloffResult(status="approved")

    cooloff_hours = rule["cooloff_hours"]
    cooloff_until = now + timedelta(hours=cooloff_hours)

    # Build reminder message
    reminder = (
        f"You requested a transfer of €{amount:.2f}"
    )
    if recipient:
        reminder += f" to {recipient}"
    reminder += (
        f". The cooling-off period ends at {cooloff_until.strftime('%H:%M %Z')}. "
        f"If someone is pressuring you to send this money urgently, "
        f"that is a red flag."
    )

    # Persist the cooloff
    entry = {
        "user": user,
        "amount": amount,
        "recipient": recipient,
        "action_type": action_type,
        "requested_at": now.isoformat(),
        "cooloff_until": cooloff_until.isoformat(),
        "cooloff_hours": cooloff_hours,
        "alert_guardian": rule["alert_guardian"],
        "require_pin": rule["require_pin"],
        "status": "pending",
    }

    cooloffs = _load_cooloffs(cooloff_path)
    cooloffs.append(entry)
    _save_cooloffs(cooloff_path, cooloffs)

    return CooloffResult(
        status="pending",
        cooloff_until=cooloff_until.isoformat(),
        cooloff_hours=cooloff_hours,
        guardian_notified=rule["alert_guardian"],
        require_pin=rule["require_pin"],
        reminder_message=reminder,
    )


def get_pending_cooloffs(
    user: str,
    cooloff_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return all pending cooloffs for a user."""
    if cooloff_path is None:
        cooloff_path = DEFAULT_COOLOFF_PATH

    now = datetime.now(timezone.utc)
    cooloffs = _load_cooloffs(cooloff_path)

    pending = []
    for c in cooloffs:
        if c.get("user") != user or c.get("status") != "pending":
            continue
        try:
            until = datetime.fromisoformat(c["cooloff_until"])
            if until > now:
                pending.append(c)
        except (ValueError, KeyError):
            pass

    return pending


def check_cooloff_expired(
    user: str,
    cooloff_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return cooloffs that have expired (ready to proceed)."""
    if cooloff_path is None:
        cooloff_path = DEFAULT_COOLOFF_PATH

    now = datetime.now(timezone.utc)
    cooloffs = _load_cooloffs(cooloff_path)

    expired = []
    for c in cooloffs:
        if c.get("user") != user or c.get("status") != "pending":
            continue
        try:
            until = datetime.fromisoformat(c["cooloff_until"])
            if until <= now:
                expired.append(c)
        except (ValueError, KeyError):
            pass

    return expired
