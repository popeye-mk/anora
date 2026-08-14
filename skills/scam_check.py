"""Scam analysis skills: check messages for phishing/scam and report them.

Includes integration with the Safeonweb.be Belgian scam alert feed (E++4.1).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from anora_core.safety.scam_analyzer import ScamAnalyzer
from anora_core.safety.safeonweb_feed import (
    SafeonwebFeed,
    match_text_against_alerts,
    get_latest_alerts,
    search_alerts,
)

logger = logging.getLogger(__name__)

# Default paths (relative to project root).
_PATTERNS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "data", "runtime", "scam_patterns.json")
)
_REPORTS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "data", "runtime", "scam_reports.json")
)

# Module-level analyser (lazy-loaded).
_analyzer: ScamAnalyzer | None = None
# Module-level Safeonweb feed (lazy-loaded).
_safeonweb_feed: SafeonwebFeed | None = None


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_analyzer() -> ScamAnalyzer:
    """Return the module-level ScamAnalyzer, creating it on first call."""
    global _analyzer
    if _analyzer is None:
        _analyzer = ScamAnalyzer(_PATTERNS_PATH)
    return _analyzer


def _get_safeonweb_feed() -> SafeonwebFeed:
    """Return the module-level SafeonwebFeed, creating it on first call."""
    global _safeonweb_feed
    if _safeonweb_feed is None:
        _safeonweb_feed = SafeonwebFeed()
    return _safeonweb_feed


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------


def skill_is_this_a_scam(args: str, speaker) -> object:
    """Analyse user-provided text for scam/phishing indicators.

    Also cross-references against the Safeonweb.be alert feed when
    cached alerts are available (E++4.1).
    """
    del speaker
    rt = _rt()

    text = (args or "").strip()
    if not text:
        return rt.CommandResult(
            False,
            "Please read or paste the message you want me to check. "
            "For example: 'is this a scam urgent action required click here kbc-secure.com'",
        )

    analyzer = _get_analyzer()
    result = analyzer.analyze_text(text)

    # Cross-reference with Safeonweb.be cached alerts (no network call).
    safeonweb_hint = ""
    try:
        feed = _get_safeonweb_feed()
        match = feed.match_text(text)
        if match.matched and match.alert:
            safeonweb_hint = (
                f"\n\n🔔 Safeonweb.be alert match: \"{match.alert.title}\". "
                f"More info: {match.alert.link}"
            )
            # Boost confidence if pattern analysis was borderline
            if not result.is_scam and match.score >= 0.4:
                result = type(result)(
                    is_scam=True,
                    confidence=min(1.0, result.confidence + 0.3),
                    reason=result.reason + "; Safeonweb.be alert match",
                    matched_categories=result.matched_categories + ["safeonweb_alert"],
                )
    except Exception as exc:
        logger.debug("Safeonweb cross-reference failed: %s", exc)

    if result.is_scam:
        cats = ", ".join(result.matched_categories) if result.matched_categories else "general"
        return rt.CommandResult(
            True,
            f"⚠ This looks like a scam (confidence {result.confidence:.0%}, "
            f"categories: {cats}). Do NOT click any links. "
            f"Reason: {result.reason}{safeonweb_hint}",
        )

    return rt.CommandResult(
        True,
        f"This message appears safe (confidence {result.confidence:.0%}). "
        f"Stay vigilant — if something feels off, don't click any links.{safeonweb_hint}",
    )


def skill_report_scam(args: str, speaker) -> object:
    """Save a reported scam message to the local scam log for learning."""
    del speaker
    rt = _rt()

    text = (args or "").strip()
    if not text:
        return rt.CommandResult(
            False,
            "Please provide the scam message text you want to report.",
        )

    # Analyse the text before storing.
    analyzer = _get_analyzer()
    result = analyzer.analyze_text(text)

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "text": text,
        "analysis": {
            "is_scam": result.is_scam,
            "confidence": result.confidence,
            "reason": result.reason,
            "matched_categories": result.matched_categories,
        },
    }

    # Append to the reports file (create if missing).
    reports: list = []
    if os.path.isfile(_REPORTS_PATH):
        try:
            with open(_REPORTS_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                reports = data.get("reports", [])
        except (json.JSONDecodeError, OSError):
            reports = []

    reports.append(entry)

    os.makedirs(os.path.dirname(_REPORTS_PATH), exist_ok=True)
    with open(_REPORTS_PATH, "w", encoding="utf-8") as fh:
        json.dump({"reports": reports}, fh, indent=2, ensure_ascii=False)

    return rt.CommandResult(
        True,
        "Scam report saved. Thank you — this helps improve future detection.",
    )


# ---------------------------------------------------------------------------
# Safeonweb.be skills (E++4.1)
# ---------------------------------------------------------------------------


def skill_safeonweb_alerts(args: str, speaker) -> object:
    """Show the latest scam/phishing alerts from Safeonweb.be.

    Displays cached alerts.  If the cache is empty or stale, attempts
    a background refresh (requires network).
    """
    del speaker
    rt = _rt()

    query = (args or "").strip()
    feed = _get_safeonweb_feed()

    # Try a refresh if cache is stale (best-effort, non-blocking).
    if feed.alert_count == 0 or feed.needs_refresh():
        try:
            feed.refresh_if_stale(timeout=8.0)
        except Exception as exc:
            logger.debug("Safeonweb refresh failed: %s", exc)

    if feed.alert_count == 0:
        return rt.CommandResult(
            False,
            "No Safeonweb.be alerts available. "
            "The feed may not have been fetched yet — try again later "
            "when network is available.",
        )

    # If user provided a search query, search alerts.
    if query:
        results = feed.search(query, max_results=5)
        if not results:
            return rt.CommandResult(
                True,
                f"No Safeonweb.be alerts matching '{query}'. "
                f"There are {feed.alert_count} alerts in the cache — "
                "try a broader search or say 'safeonweb alerts' to see the latest.",
            )
        lines = [f"🔔 Safeonweb.be alerts matching '{query}':"]
        for i, alert in enumerate(results, 1):
            lines.append(f"  {i}. {alert.title}")
            if alert.summary:
                lines.append(f"     {alert.summary[:120]}...")
            if alert.link:
                lines.append(f"     🔗 {alert.link}")
        return rt.CommandResult(True, "\n".join(lines))

    # No query — show latest alerts.
    latest = feed.get_latest(count=5)
    lines = ["🔔 Latest Safeonweb.be scam alerts:"]
    for i, alert in enumerate(latest, 1):
        lines.append(f"  {i}. {alert.title}")
        if alert.summary:
            lines.append(f"     {alert.summary[:120]}...")
        if alert.link:
            lines.append(f"     🔗 {alert.link}")
    lines.append(
        f"\n{feed.alert_count} alerts cached. "
        "Say 'safeonweb alerts <topic>' to search."
    )
    return rt.CommandResult(True, "\n".join(lines))


def skill_safeonweb_refresh(args: str, speaker) -> object:
    """Force-refresh the Safeonweb.be alert feed (requires network)."""
    del speaker, args
    rt = _rt()

    feed = _get_safeonweb_feed()
    try:
        new_count = feed.fetch(timeout=12.0)
    except Exception as exc:
        return rt.CommandResult(
            False,
            f"Failed to refresh Safeonweb.be feed: {exc}. "
            "Check your network connection.",
        )

    if new_count > 0:
        return rt.CommandResult(
            True,
            f"✅ Safeonweb.be feed refreshed: {new_count} new alert(s), "
            f"{feed.alert_count} total cached.",
        )
    return rt.CommandResult(
        True,
        f"Safeonweb.be feed is up to date ({feed.alert_count} alerts cached).",
    )


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover_skills() picks this up automatically.
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "is_this_a_scam",
        "fn": skill_is_this_a_scam,
        "aliases": [
            # English
            "is this a scam", "check this message", "scam check",
            "is this phishing", "check for scam",
            # Dutch
            "is dit oplichting", "controleer dit bericht",
            "is dit phishing", "scam controle",
            # French
            "est-ce une arnaque", "vérifier ce message",
            "est-ce du phishing", "vérification arnaque",
        ],
    },
    {
        "name": "report_scam",
        "fn": skill_report_scam,
        "aliases": [
            # English
            "report scam", "report this scam", "log scam",
            # Dutch
            "meld oplichting", "rapporteer oplichting",
            # French
            "signaler arnaque", "rapporter arnaque",
        ],
    },
    {
        "name": "safeonweb_alerts",
        "fn": skill_safeonweb_alerts,
        "aliases": [
            # English
            "safeonweb alerts", "safeonweb", "safeonweb scam alerts",
            "latest scam alerts", "belgian scam alerts",
            "current scam warnings", "scam warnings belgium",
            # Dutch
            "safeonweb waarschuwingen", "safeonweb meldingen",
            "laatste oplichting waarschuwingen",
            "huidige scam waarschuwingen",
            # French
            "alertes safeonweb", "alertes arnaque safeonweb",
            "dernières alertes arnaque",
            "avertissements arnaque actuels",
        ],
    },
    {
        "name": "safeonweb_refresh",
        "fn": skill_safeonweb_refresh,
        "aliases": [
            # English
            "refresh safeonweb", "update safeonweb",
            "refresh scam alerts", "update scam alerts",
            # Dutch
            "vernieuw safeonweb", "update safeonweb",
            "vernieuw scam waarschuwingen",
            # French
            "actualiser safeonweb", "mettre à jour safeonweb",
            "actualiser alertes arnaque",
        ],
    },
]
