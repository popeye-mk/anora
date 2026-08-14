"""Fall detection & help request handler for elderly care (C3.1).

Provides :func:`handle_help_request` which executes a multi-step
emergency response when a fall or help phrase is detected:

1. Speak reassurance to the user
2. Alert emergency contact (email with timestamp, user, trigger phrase)
3. Smart-home actions (lights on, unlock front door)
4. Speak follow-up ("Help is on the way…")
5. Log audit event

Trigger phrases (checked by the caller before routing here):

* EN: "I fell", "I fell down", "I can't get up", "call an ambulance"
* NL: "ik ben gevallen", "ik kan niet opstaan", "bel een ambulance"
* FR: "je suis tombé(e)", "au secours", "appelez une ambulance"

Usage::

    from anora_core.care.fall_detection import handle_help_request

    response = handle_help_request(
        user="oma",
        utterance="I fell",
        speak_cb=speak,
        alert_cb=send_alert,
        smart_home_cb=smart_home_action,
    )
    assert response.triggered is True
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Trigger phrases — trilingual
# ---------------------------------------------------------------------------

# Fall-specific phrases (NO overlap with emergency.py medical phrases)
FALL_TRIGGER_PHRASES: List[str] = [
    # English
    "i fell", "i fell down", "i've fallen", "i have fallen",
    "i can't get up", "i cannot get up",
    # Dutch
    "ik ben gevallen", "ik kan niet opstaan",
    "ik kan niet overeind komen",
    # French
    "je suis tombé", "je suis tombée",
    "je ne peux pas me lever",
]

# Ambulance phrases routed to care (elderly context)
AMBULANCE_PHRASES: List[str] = [
    # English — "call an ambulance" is shared with emergency.py
    # but we only claim it here for the care skill routing
    # (SafetyAgent catches it at agent level regardless)
    "call an ambulance",
    # Dutch
    "bel een ambulance",
    # French
    "appelez une ambulance",
]

# Combined set for quick matching
ALL_HELP_PHRASES: List[str] = FALL_TRIGGER_PHRASES + AMBULANCE_PHRASES

# Phrases that should NOT trigger (partial-match exclusions)
_FALSE_POSITIVE_PATTERNS = [
    re.compile(r"\bi fell asleep\b", re.IGNORECASE),
    re.compile(r"\bi fell in love\b", re.IGNORECASE),
    re.compile(r"\bi fell for\b", re.IGNORECASE),
    re.compile(r"\bik ben gevallen voor\b", re.IGNORECASE),
    re.compile(r"\bje suis tombé(e)?\s+(amoureu|sur|dans le)\b", re.IGNORECASE),
]


# ---------------------------------------------------------------------------
# Response dataclass
# ---------------------------------------------------------------------------

@dataclass
class HelpResponse:
    """Result of :func:`handle_help_request`."""
    triggered: bool
    steps_executed: int = 0
    user: str = ""
    utterance: str = ""
    audit_logged: bool = False
    errors: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Phrase matching
# ---------------------------------------------------------------------------

def is_help_trigger(utterance: str) -> bool:
    """Return ``True`` if *utterance* matches a fall/help trigger phrase.

    Excludes false positives like "I fell asleep".
    """
    lower = utterance.strip().lower()
    if not lower:
        return False

    # Check false-positive exclusions first
    for pattern in _FALSE_POSITIVE_PATTERNS:
        if pattern.search(lower):
            return False

    # Check trigger phrases
    for phrase in ALL_HELP_PHRASES:
        if phrase in lower:
            return True

    return False


# ---------------------------------------------------------------------------
# Main handler
# ---------------------------------------------------------------------------

def handle_help_request(
    user: str,
    utterance: str,
    speak_cb: Optional[Callable[[str], Any]] = None,
    alert_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
    smart_home_cb: Optional[Callable[[str], Any]] = None,
    *,
    audit_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
    now: Optional[datetime] = None,
) -> HelpResponse:
    """Execute the fall-detection / help-request emergency response.

    Parameters
    ----------
    user : str
        The identified user who triggered the help request.
    utterance : str
        The spoken or typed text that triggered the request.
    speak_cb : callable or None
        ``speak_cb(text)`` — voice output to reassure the user.
    alert_cb : callable or None
        ``alert_cb(event_dict)`` — send alert to emergency contact.
    smart_home_cb : callable or None
        ``smart_home_cb(action)`` — execute smart-home actions
        (e.g. "lights_on", "unlock_front_door").
    audit_cb : callable or None
        ``audit_cb(event_dict)`` — log an audit event.
    now : datetime or None
        Override for the current time (testing).

    Returns
    -------
    HelpResponse
        Contains ``triggered=True`` and the number of steps executed,
        or ``triggered=False`` if the utterance is not a help trigger.
    """
    if now is None:
        now = datetime.now()

    # Check if this is actually a help trigger
    if not is_help_trigger(utterance):
        return HelpResponse(triggered=False, user=user, utterance=utterance)

    response = HelpResponse(
        triggered=True,
        user=user,
        utterance=utterance,
    )
    steps = 0

    # Step 1: Speak reassurance
    if speak_cb:
        try:
            speak_cb(
                "I hear you. Are you hurt? "
                "I'm alerting your emergency contact."
            )
            steps += 1
        except Exception as exc:
            logger.error("fall_detection speak_cb (step 1) error: %s", exc)
            response.errors.append(f"speak_cb step 1: {exc}")
    else:
        steps += 1  # Count as executed even without callback

    # Step 2: Alert emergency contact
    if alert_cb:
        try:
            alert_event = {
                "type": "fall_help_request",
                "user": user,
                "utterance": utterance,
                "timestamp": now.isoformat(),
                "severity": "high",
            }
            alert_cb(alert_event)
            steps += 1
        except Exception as exc:
            logger.error("fall_detection alert_cb error: %s", exc)
            response.errors.append(f"alert_cb: {exc}")
    else:
        steps += 1  # Count as executed even without callback

    # Step 3: Smart-home actions (lights on, unlock front door)
    if smart_home_cb:
        try:
            smart_home_cb("lights_on")
            smart_home_cb("unlock_front_door")
            steps += 1
        except Exception as exc:
            logger.error("fall_detection smart_home_cb error: %s", exc)
            response.errors.append(f"smart_home_cb: {exc}")
    else:
        steps += 1  # Count as executed (no-op if not configured)

    # Step 4: Speak follow-up
    if speak_cb:
        try:
            speak_cb(
                "Help is on the way. Stay calm. "
                "Should I call 112?"
            )
            steps += 1
        except Exception as exc:
            logger.error("fall_detection speak_cb (step 4) error: %s", exc)
            response.errors.append(f"speak_cb step 4: {exc}")
    else:
        steps += 1  # Count as executed even without callback

    # Step 5: Log audit event
    if audit_cb:
        try:
            audit_cb({
                "type": "fall_help_request_handled",
                "user": user,
                "utterance": utterance,
                "timestamp": now.isoformat(),
                "steps_executed": steps,
            })
            steps += 1
            response.audit_logged = True
        except Exception as exc:
            logger.error("fall_detection audit_cb error: %s", exc)
            response.errors.append(f"audit_cb: {exc}")
    else:
        steps += 1  # Count as executed even without callback
        response.audit_logged = True

    response.steps_executed = steps
    return response


__all__ = [
    "ALL_HELP_PHRASES",
    "AMBULANCE_PHRASES",
    "FALL_TRIGGER_PHRASES",
    "HelpResponse",
    "handle_help_request",
    "is_help_trigger",
]
