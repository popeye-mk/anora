"""
Source Confidence Scoring (Step 3.2)
=====================================

Computes a per-KB-result confidence score using three factors:

    source_confidence = match_score × recency_weight × source_reliability

- **match_score** (0.0–1.0): how well the KB result matches the query
  (cosine similarity, keyword overlap, or Belgium KB scoring).
- **recency_weight** (0.0–1.0): facts updated < 30 days ago score higher;
  facts > 365 days old are flagged as potentially stale.
- **source_reliability** (0.0–1.0): official Belgian sources (gov.be, etc.)
  score higher than generic web sources.

Public API:
    compute_source_confidence(match_score, updated_at, source_url, cfg) -> SourceConfidence
    is_stale_result(updated_at, stale_days) -> bool
    STALE_NOTE  — trilingual note appended to stale results
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Stale result notes (trilingual)
# ---------------------------------------------------------------------------

STALE_NOTES: Dict[str, str] = {
    "english": "Note: this information may be outdated. Please verify with an official source.",
    "dutch": "Let op: deze informatie kan verouderd zijn. Controleer dit bij een officiële bron.",
    "french": "Remarque : cette information peut être obsolète. Veuillez vérifier auprès d'une source officielle.",
}

# ---------------------------------------------------------------------------
# No-match fallback messages (trilingual)
# ---------------------------------------------------------------------------

NO_KB_MATCH_MESSAGES: Dict[str, str] = {
    "english": "I don't have reliable information on that.",
    "dutch": "Ik heb daar geen betrouwbare informatie over.",
    "french": "Je n'ai pas d'informations fiables à ce sujet.",
}

# ---------------------------------------------------------------------------
# Configuration defaults
# ---------------------------------------------------------------------------

# Days after which a KB result is considered stale
DEFAULT_STALE_DAYS = 365

# Days within which a KB result gets a recency boost
DEFAULT_FRESH_DAYS = 30

# Default source reliability when URL is unknown
DEFAULT_SOURCE_RELIABILITY = 0.5


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class SourceConfidence:
    """Result of source confidence scoring for a single KB result."""

    match_score: float
    """How well the result matched the query (0.0–1.0)."""

    recency_weight: float
    """Recency factor (0.0–1.0). Higher for recently updated facts."""

    source_reliability: float
    """Source trustworthiness (0.0–1.0). Higher for official sources."""

    composite_score: float
    """Final composite: match_score × recency_weight × source_reliability."""

    is_stale: bool
    """True if the result is older than the stale threshold."""

    stale_note: str
    """Trilingual note to append if the result is stale (empty if not stale)."""

    source_url: str
    """The source URL used for reliability scoring."""


# ---------------------------------------------------------------------------
# Recency weight computation
# ---------------------------------------------------------------------------

def _compute_recency_weight(
    updated_at: Optional[str],
    fresh_days: int = DEFAULT_FRESH_DAYS,
    stale_days: int = DEFAULT_STALE_DAYS,
) -> float:
    """Compute recency weight from an ISO timestamp or epoch.

    - Updated < fresh_days ago → 1.0
    - Updated between fresh_days and stale_days → linear decay from 1.0 to 0.5
    - Updated > stale_days ago → 0.4
    - No timestamp → 0.6 (neutral)

    Parameters
    ----------
    updated_at : str or None
        ISO 8601 timestamp or Unix epoch string.
    fresh_days : int
        Days within which the result is considered fresh.
    stale_days : int
        Days after which the result is considered stale.

    Returns
    -------
    float
        Recency weight in [0.4, 1.0].
    """
    if not updated_at:
        return 0.6  # No timestamp → neutral

    try:
        # Try ISO 8601 first
        if isinstance(updated_at, str) and "T" in updated_at:
            dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        elif isinstance(updated_at, (int, float)):
            dt = datetime.fromtimestamp(float(updated_at), tz=timezone.utc)
        elif isinstance(updated_at, str):
            # Try parsing as epoch
            dt = datetime.fromtimestamp(float(updated_at), tz=timezone.utc)
        else:
            return 0.6
    except (ValueError, TypeError, OSError):
        return 0.6

    now = datetime.now(timezone.utc)
    age_days = (now - dt).total_seconds() / 86400

    if age_days < 0:
        return 1.0  # Future date → treat as fresh
    if age_days <= fresh_days:
        return 1.0
    if age_days <= stale_days:
        # Linear decay from 1.0 to 0.5
        progress = (age_days - fresh_days) / (stale_days - fresh_days)
        return 1.0 - (progress * 0.5)
    return 0.4  # Very old


def is_stale_result(
    updated_at: Optional[str],
    stale_days: int = DEFAULT_STALE_DAYS,
) -> bool:
    """Return True if the result is older than stale_days.

    Parameters
    ----------
    updated_at : str or None
        ISO 8601 timestamp or Unix epoch string.
    stale_days : int
        Days after which the result is considered stale.

    Returns
    -------
    bool
    """
    if not updated_at:
        return False  # No timestamp → can't determine staleness

    try:
        if isinstance(updated_at, str) and "T" in updated_at:
            dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        elif isinstance(updated_at, (int, float)):
            dt = datetime.fromtimestamp(float(updated_at), tz=timezone.utc)
        elif isinstance(updated_at, str):
            dt = datetime.fromtimestamp(float(updated_at), tz=timezone.utc)
        else:
            return False
    except (ValueError, TypeError, OSError):
        return False

    now = datetime.now(timezone.utc)
    age_days = (now - dt).total_seconds() / 86400
    return age_days > stale_days


# ---------------------------------------------------------------------------
# Source reliability scoring
# ---------------------------------------------------------------------------

def _compute_source_reliability(source_url: Optional[str]) -> float:
    """Score source reliability based on the URL domain.

    Delegates to ``anora_core.knowledge.web.score_source_credibility``
    when available, otherwise uses a simple heuristic.

    Parameters
    ----------
    source_url : str or None
        The URL of the source.

    Returns
    -------
    float
        Reliability score in [0.0, 1.0].
    """
    if not source_url or not source_url.strip():
        return DEFAULT_SOURCE_RELIABILITY

    try:
        from anora_core.knowledge.web import score_source_credibility
        return score_source_credibility(source_url)
    except ImportError:
        pass

    # Fallback: simple domain-based heuristic
    url_lower = source_url.lower()
    if any(d in url_lower for d in (".gov.be", "belgium.be", "fgov.be", "vlaanderen.be")):
        return 0.95
    if any(d in url_lower for d in (".gov", ".edu", ".ac.be")):
        return 0.80
    if any(d in url_lower for d in ("wikipedia.org", "europa.eu")):
        return 0.80
    if any(d in url_lower for d in ("vrt.be", "rtbf.be", "standaard.be")):
        return 0.80
    return DEFAULT_SOURCE_RELIABILITY


# ---------------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------------

def compute_source_confidence(
    match_score: float,
    updated_at: Optional[str] = None,
    source_url: Optional[str] = None,
    cfg: Optional[Dict[str, Any]] = None,
    language: str = "english",
) -> SourceConfidence:
    """Compute source confidence for a single KB result.

    Formula:
        composite = match_score × recency_weight × source_reliability

    Parameters
    ----------
    match_score : float
        How well the result matched the query (0.0–1.0).
    updated_at : str or None
        ISO 8601 timestamp or Unix epoch of when the KB entry was last updated.
    source_url : str or None
        URL of the source (for reliability scoring).
    cfg : dict or None
        Application configuration (for threshold overrides).
    language : str
        Response language for stale notes.

    Returns
    -------
    SourceConfidence
        Detailed scoring result.
    """
    cfg = cfg or {}

    # Clamp match_score
    match_score = max(0.0, min(1.0, float(match_score)))

    # Compute factors
    fresh_days = int(cfg.get("kb_fresh_days", DEFAULT_FRESH_DAYS))
    stale_days = int(cfg.get("kb_stale_days", DEFAULT_STALE_DAYS))

    recency = _compute_recency_weight(updated_at, fresh_days, stale_days)
    reliability = _compute_source_reliability(source_url)
    stale = is_stale_result(updated_at, stale_days)

    # Composite score
    composite = match_score * recency * reliability
    composite = max(0.0, min(1.0, round(composite, 4)))

    # Resolve language for stale note
    lang = _resolve_lang(language)
    stale_note = STALE_NOTES.get(lang, STALE_NOTES["english"]) if stale else ""

    return SourceConfidence(
        match_score=round(match_score, 4),
        recency_weight=round(recency, 4),
        source_reliability=round(reliability, 4),
        composite_score=composite,
        is_stale=stale,
        stale_note=stale_note,
        source_url=source_url or "",
    )


def _resolve_lang(language: str) -> str:
    """Normalise a language string to 'english', 'dutch', or 'french'."""
    if not language:
        return "english"
    lang = language.lower().strip()
    if lang in ("nl", "dutch", "nederlands"):
        return "dutch"
    if lang in ("fr", "french", "français", "francais"):
        return "french"
    return "english"
