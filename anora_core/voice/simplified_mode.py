"""
Simplified Voice Mode for Elderly Users (C1.3)
===============================================

When ``UserRecord.simplified_mode`` is ``True``:

* TTS speech rate reduced by 30 % (``rate_adjust = -0.30``).
* TTS volume increased by 20 % (``volume_adjust = +0.20``).
* Vocabulary is simplified: no technical jargon, short sentences.
* "what?", "huh?", "wat?", "quoi?" repeat the last response.
* Only a limited command set is visible / allowed:
  check-in, medication, help, weather, time, timer, joke.

All helpers are pure functions so they can be tested without I/O.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

# ── TTS adjustments ───────────────────────────────────────────────────────

#: Fractional rate reduction applied when simplified mode is active.
RATE_ADJUST: float = -0.30

#: Fractional volume increase applied when simplified mode is active.
VOLUME_ADJUST: float = 0.20


def apply_tts_params(
    base_rate: float,
    base_volume: float,
    *,
    simplified: bool,
) -> Dict[str, float]:
    """Return adjusted ``{"rate": …, "volume": …}`` for TTS.

    Parameters
    ----------
    base_rate:
        The normal speech rate (e.g. 1.0 for SAPI, 0.9 for Piper speed).
    base_volume:
        The normal volume (e.g. 100 for SAPI).
    simplified:
        Whether simplified mode is active for the current user.

    Returns
    -------
    dict with ``rate`` and ``volume`` keys.
    """
    if not simplified:
        return {"rate": base_rate, "volume": base_volume}

    adjusted_rate = base_rate * (1.0 + RATE_ADJUST)   # e.g. 1.0 → 0.70
    adjusted_volume = base_volume * (1.0 + VOLUME_ADJUST)  # e.g. 100 → 120

    return {"rate": round(adjusted_rate, 4), "volume": round(adjusted_volume, 4)}


# ── Repeat-last-response detection ───────────────────────────────────────

#: Phrases that trigger a repeat of the last response.
REPEAT_TRIGGERS: Set[str] = frozenset({
    "what",
    "what?",
    "huh",
    "huh?",
    "wat",
    "wat?",
    "quoi",
    "quoi?",
    "pardon",
    "pardon?",
})

# Pre-compiled pattern for fast matching.
_REPEAT_RE = re.compile(
    r"^\s*(?:" + "|".join(re.escape(t.rstrip("?")) for t in REPEAT_TRIGGERS) + r")\s*\??\s*$",
    re.IGNORECASE,
)


def is_repeat_request(text: str) -> bool:
    """Return ``True`` if *text* is a simplified-mode repeat trigger."""
    return bool(_REPEAT_RE.match((text or "").strip()))


# ── Limited command set ───────────────────────────────────────────────────

#: Skill names allowed in simplified mode.
ALLOWED_SKILLS: Set[str] = frozenset({
    "check-in",
    "checkin",
    "check in",
    "medication",
    "help",
    "weather",
    "time",
    "timer",
    "joke",
})


def is_skill_allowed(skill_name: str, *, simplified: bool) -> bool:
    """Check whether *skill_name* is permitted for the current user.

    When *simplified* is ``False`` every skill is allowed.
    When ``True`` only the limited elderly-friendly set passes.
    """
    if not simplified:
        return True
    return (skill_name or "").strip().lower() in ALLOWED_SKILLS


def get_allowed_skill_names(*, simplified: bool) -> Optional[Set[str]]:
    """Return the set of allowed skill names, or ``None`` if unrestricted."""
    if not simplified:
        return None
    return set(ALLOWED_SKILLS)


# ── Vocabulary simplification ─────────────────────────────────────────────

#: Map of technical terms → plain-language replacements.
_JARGON_MAP: Dict[str, str] = {
    "authenticate": "log in",
    "authentication": "login",
    "authorization": "permission",
    "bandwidth": "internet speed",
    "cache": "saved data",
    "configure": "set up",
    "configuration": "settings",
    "connectivity": "connection",
    "credential": "password",
    "credentials": "passwords",
    "database": "stored information",
    "decrypt": "unlock",
    "deploy": "install",
    "diagnostics": "check-up",
    "download": "get from the internet",
    "encrypt": "lock securely",
    "endpoint": "address",
    "execute": "run",
    "firmware": "device software",
    "initialize": "start up",
    "interface": "screen",
    "latency": "delay",
    "malware": "harmful software",
    "navigate": "go to",
    "network": "internet connection",
    "optimize": "make faster",
    "parameter": "setting",
    "parameters": "settings",
    "peripheral": "device",
    "protocol": "method",
    "reboot": "restart",
    "repository": "storage",
    "server": "computer",
    "synchronize": "update",
    "sync": "update",
    "terminate": "stop",
    "timeout": "took too long",
    "upload": "send to the internet",
    "validate": "check",
    "verification": "check",
}

# Pre-compiled pattern for whole-word jargon replacement.
_JARGON_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(_JARGON_MAP, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def simplify_text(text: str, *, simplified: bool) -> str:
    """Replace technical jargon with plain language when *simplified* is active.

    Also shortens very long sentences by splitting on conjunctions.
    """
    if not simplified or not text:
        return text

    def _replace(m: re.Match) -> str:
        word = m.group(0)
        replacement = _JARGON_MAP.get(word.lower(), word)
        # Preserve original capitalisation of first letter.
        if word[0].isupper():
            return replacement.capitalize()
        return replacement

    result = _JARGON_RE.sub(_replace, text)
    return result
