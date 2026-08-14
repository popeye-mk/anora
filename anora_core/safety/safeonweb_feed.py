"""
anora_core/safety/safeonweb_feed — Safeonweb.be Belgian scam alert feed client.

Safeonweb.be is the official Belgian cybersecurity awareness portal run by
the Centre for Cybersecurity Belgium (CCB).  It publishes current scam /
phishing alerts that are highly relevant for Belgian users.

This module:
  1. Fetches the Safeonweb RSS/Atom feed (network required).
  2. Caches alerts locally so they survive restarts and work offline.
  3. Provides helpers to match user-provided text against known alerts.

Public API
----------
- ``SafeonwebFeed``          — main class (fetch, cache, match)
- ``SafeonwebAlert``         — dataclass for a single alert
- ``fetch_safeonweb_alerts`` — convenience function (module-level)
- ``match_text_against_alerts`` — check text against cached alerts
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Safeonweb RSS feed URLs (primary + fallback)
SAFEONWEB_FEED_URL = "https://safeonweb.be/index.php/en/rss.xml"
SAFEONWEB_FEED_URL_NL = "https://safeonweb.be/index.php/nl/rss.xml"
SAFEONWEB_FEED_URL_FR = "https://safeonweb.be/index.php/fr/rss.xml"

# How often to refresh the feed (seconds).  Default: 4 hours.
DEFAULT_REFRESH_INTERVAL = 4 * 60 * 60

# Maximum number of alerts to keep in the local cache.
MAX_CACHED_ALERTS = 200

# Default cache file path (relative to project root).
_DEFAULT_CACHE_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir, os.pardir,
        "data", "runtime", "safeonweb_cache.json",
    )
)

# Minimum word-overlap ratio to consider a match between user text and alert.
_MATCH_THRESHOLD = 0.35


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SafeonwebAlert:
    """A single Safeonweb.be scam/phishing alert."""

    alert_id: str               # Unique ID (hash of title + link)
    title: str
    summary: str                # Short description / body text
    link: str                   # URL to the full alert page
    published: str              # ISO-8601 timestamp
    language: str = "en"        # "en", "nl", or "fr"
    keywords: List[str] = field(default_factory=list)  # extracted keywords

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SafeonwebAlert":
        return cls(
            alert_id=d.get("alert_id", ""),
            title=d.get("title", ""),
            summary=d.get("summary", ""),
            link=d.get("link", ""),
            published=d.get("published", ""),
            language=d.get("language", "en"),
            keywords=d.get("keywords", []),
        )


@dataclass
class MatchResult:
    """Result of matching user text against Safeonweb alerts."""

    matched: bool
    alert: Optional[SafeonwebAlert] = None
    score: float = 0.0          # 0.0–1.0 overlap score
    reason: str = ""


# ---------------------------------------------------------------------------
# Keyword extraction (lightweight, no NLP dependency)
# ---------------------------------------------------------------------------

# Common stop-words (EN + NL + FR) to skip during keyword extraction.
_STOP_WORDS = frozenset({
    # English
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "shall",
    "should", "may", "might", "must", "can", "could", "to", "of", "in",
    "for", "on", "with", "at", "by", "from", "as", "into", "through",
    "during", "before", "after", "above", "below", "between", "out",
    "off", "over", "under", "again", "further", "then", "once", "here",
    "there", "when", "where", "why", "how", "all", "each", "every",
    "both", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "just",
    "don", "now", "and", "but", "or", "if", "this", "that", "these",
    "those", "it", "its", "you", "your", "we", "our", "they", "their",
    "what", "which", "who", "whom",
    # Dutch
    "de", "het", "een", "en", "van", "in", "is", "dat", "die", "op",
    "te", "er", "zijn", "voor", "met", "niet", "ook", "aan", "om",
    "maar", "als", "dan", "nog", "bij", "uit", "naar", "kan", "dit",
    "wel", "geen", "meer", "al", "was", "tot", "over", "worden", "veel",
    "zo", "door", "je", "uw", "we", "ze", "hij", "zij", "hun",
    # French
    "le", "la", "les", "un", "une", "des", "du", "de", "et", "en",
    "est", "que", "qui", "dans", "ce", "il", "ne", "sur", "se", "pas",
    "plus", "par", "son", "sa", "ses", "ou", "avec", "tout", "faire",
    "comme", "pour", "mais", "nous", "vous", "ils", "elle", "au", "aux",
})


def _extract_keywords(text: str) -> List[str]:
    """Extract meaningful keywords from text (lowercase, deduplicated)."""
    words = re.findall(r"[a-zA-ZÀ-ÿ]{3,}", text.lower())
    seen: set = set()
    result: List[str] = []
    for w in words:
        if w not in _STOP_WORDS and w not in seen:
            seen.add(w)
            result.append(w)
    return result


def _make_alert_id(title: str, link: str) -> str:
    """Generate a stable unique ID for an alert."""
    raw = f"{title.strip().lower()}|{link.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# RSS / Atom feed parsing (minimal, no feedparser dependency)
# ---------------------------------------------------------------------------

_ITEM_RE = re.compile(r"<item>(.*?)</item>", re.DOTALL | re.IGNORECASE)
_ENTRY_RE = re.compile(r"<entry>(.*?)</entry>", re.DOTALL | re.IGNORECASE)
_TAG_RE = {
    "title": re.compile(r"<title[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE),
    "link_rss": re.compile(r"<link[^>]*>(.*?)</link>", re.DOTALL | re.IGNORECASE),
    "link_atom": re.compile(r'<link[^>]*href=["\']([^"\']+)["\']', re.IGNORECASE),
    "description": re.compile(
        r"<(?:description|summary|content)[^>]*>(.*?)</(?:description|summary|content)>",
        re.DOTALL | re.IGNORECASE,
    ),
    "pubDate": re.compile(
        r"<(?:pubDate|published|updated)[^>]*>(.*?)</(?:pubDate|published|updated)>",
        re.DOTALL | re.IGNORECASE,
    ),
}


def _strip_html(text: str) -> str:
    """Remove HTML tags and decode entities."""
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"&#?\w+;", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_feed_xml(xml: str, language: str = "en") -> List[SafeonwebAlert]:
    """Parse RSS or Atom XML into a list of SafeonwebAlert objects."""
    alerts: List[SafeonwebAlert] = []

    # Try RSS <item> first, then Atom <entry>
    items = _ITEM_RE.findall(xml)
    if not items:
        items = _ENTRY_RE.findall(xml)

    for item_xml in items:
        title_m = _TAG_RE["title"].search(item_xml)
        title = _strip_html(title_m.group(1)) if title_m else ""

        # Link: try RSS text content first, then Atom href attribute
        link = ""
        link_m = _TAG_RE["link_rss"].search(item_xml)
        if link_m:
            link = _strip_html(link_m.group(1)).strip()
        if not link or not link.startswith("http"):
            link_m2 = _TAG_RE["link_atom"].search(item_xml)
            if link_m2:
                link = link_m2.group(1).strip()

        desc_m = _TAG_RE["description"].search(item_xml)
        summary = _strip_html(desc_m.group(1)) if desc_m else ""

        pub_m = _TAG_RE["pubDate"].search(item_xml)
        published = _strip_html(pub_m.group(1)) if pub_m else ""

        if not title:
            continue

        alert_id = _make_alert_id(title, link)
        keywords = _extract_keywords(f"{title} {summary}")

        alerts.append(SafeonwebAlert(
            alert_id=alert_id,
            title=title,
            summary=summary[:500],  # cap summary length
            link=link,
            published=published,
            language=language,
            keywords=keywords,
        ))

    return alerts


# ---------------------------------------------------------------------------
# SafeonwebFeed class
# ---------------------------------------------------------------------------

class SafeonwebFeed:
    """Client for the Safeonweb.be scam alert feed.

    Parameters
    ----------
    cache_path : str, optional
        Path to the local JSON cache file.
    refresh_interval : int, optional
        Seconds between feed refreshes (default: 4 hours).
    """

    def __init__(
        self,
        cache_path: Optional[str] = None,
        refresh_interval: int = DEFAULT_REFRESH_INTERVAL,
    ) -> None:
        self._cache_path = cache_path or _DEFAULT_CACHE_PATH
        self._refresh_interval = refresh_interval
        self._alerts: List[SafeonwebAlert] = []
        self._last_fetch: float = 0.0
        self._load_cache()

    # ------------------------------------------------------------------
    # Cache persistence
    # ------------------------------------------------------------------

    def _load_cache(self) -> None:
        """Load cached alerts from disk."""
        if not os.path.isfile(self._cache_path):
            return
        try:
            with open(self._cache_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._alerts = [
                SafeonwebAlert.from_dict(a) for a in data.get("alerts", [])
            ]
            self._last_fetch = data.get("last_fetch", 0.0)
            _log.debug(
                "Loaded %d Safeonweb alerts from cache (fetched %.0fs ago)",
                len(self._alerts),
                time.time() - self._last_fetch,
            )
        except (json.JSONDecodeError, OSError, KeyError) as exc:
            _log.warning("Failed to load Safeonweb cache: %s", exc)
            self._alerts = []
            self._last_fetch = 0.0

    def _save_cache(self) -> None:
        """Persist alerts to disk."""
        os.makedirs(os.path.dirname(self._cache_path), exist_ok=True)
        data = {
            "last_fetch": self._last_fetch,
            "alerts": [a.to_dict() for a in self._alerts[:MAX_CACHED_ALERTS]],
        }
        tmp = self._cache_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._cache_path)
        except OSError as exc:
            _log.warning("Failed to save Safeonweb cache: %s", exc)

    # ------------------------------------------------------------------
    # Feed fetching
    # ------------------------------------------------------------------

    def needs_refresh(self) -> bool:
        """Return True when the cache is stale and a refresh is due."""
        return (time.time() - self._last_fetch) > self._refresh_interval

    def fetch(self, timeout: float = 10.0) -> int:
        """Fetch fresh alerts from Safeonweb.be (requires network).

        Returns the number of new alerts added.  On network failure the
        existing cache is preserved and 0 is returned.
        """
        try:
            import httpx
        except ImportError:
            _log.warning("httpx not installed — cannot fetch Safeonweb feed")
            return 0

        new_count = 0
        existing_ids = {a.alert_id for a in self._alerts}

        for url, lang in [
            (SAFEONWEB_FEED_URL, "en"),
            (SAFEONWEB_FEED_URL_NL, "nl"),
            (SAFEONWEB_FEED_URL_FR, "fr"),
        ]:
            try:
                resp = httpx.get(
                    url,
                    timeout=timeout,
                    follow_redirects=True,
                    headers={"User-Agent": "Anora/1.0 (Belgian assistant)"},
                )
                if resp.status_code != 200:
                    _log.info("Safeonweb %s feed returned %d", lang, resp.status_code)
                    continue

                parsed = _parse_feed_xml(resp.text, language=lang)
                for alert in parsed:
                    if alert.alert_id not in existing_ids:
                        self._alerts.append(alert)
                        existing_ids.add(alert.alert_id)
                        new_count += 1

            except Exception as exc:
                _log.info("Failed to fetch Safeonweb %s feed: %s", lang, exc)

        # Trim to max size (keep newest first by published date)
        self._alerts.sort(
            key=lambda a: a.published or "",
            reverse=True,
        )
        self._alerts = self._alerts[:MAX_CACHED_ALERTS]

        self._last_fetch = time.time()
        self._save_cache()

        _log.info(
            "Safeonweb feed refresh: %d new alerts, %d total cached",
            new_count, len(self._alerts),
        )
        return new_count

    def refresh_if_stale(self, timeout: float = 10.0) -> int:
        """Fetch only if the cache is stale.  Returns new alert count."""
        if self.needs_refresh():
            return self.fetch(timeout=timeout)
        return 0

    # ------------------------------------------------------------------
    # Query API
    # ------------------------------------------------------------------

    @property
    def alerts(self) -> List[SafeonwebAlert]:
        """Return all cached alerts (newest first)."""
        return list(self._alerts)

    @property
    def alert_count(self) -> int:
        """Number of cached alerts."""
        return len(self._alerts)

    @property
    def last_fetch_time(self) -> float:
        """Unix timestamp of the last successful fetch."""
        return self._last_fetch

    def get_latest(self, count: int = 5, language: Optional[str] = None) -> List[SafeonwebAlert]:
        """Return the *count* most recent alerts, optionally filtered by language."""
        filtered = self._alerts
        if language:
            filtered = [a for a in filtered if a.language == language]
        return filtered[:count]

    def match_text(self, text: str) -> MatchResult:
        """Check if *text* matches any known Safeonweb alert.

        Uses keyword overlap scoring.  Returns the best match if the
        overlap score exceeds the threshold.
        """
        if not text or not text.strip():
            return MatchResult(matched=False)

        text_keywords = set(_extract_keywords(text))
        if not text_keywords:
            return MatchResult(matched=False)

        best_score = 0.0
        best_alert: Optional[SafeonwebAlert] = None

        for alert in self._alerts:
            if not alert.keywords:
                continue
            alert_kw = set(alert.keywords)
            overlap = text_keywords & alert_kw
            if not overlap:
                continue

            # Score = overlap relative to the smaller set
            min_size = min(len(text_keywords), len(alert_kw))
            if min_size == 0:
                continue
            score = len(overlap) / min_size

            if score > best_score:
                best_score = score
                best_alert = alert

        if best_score >= _MATCH_THRESHOLD and best_alert is not None:
            return MatchResult(
                matched=True,
                alert=best_alert,
                score=round(best_score, 3),
                reason=(
                    f"Matches known Safeonweb.be alert: \"{best_alert.title}\". "
                    f"More info: {best_alert.link}"
                ),
            )

        return MatchResult(matched=False, score=round(best_score, 3))

    def search(self, query: str, max_results: int = 5) -> List[SafeonwebAlert]:
        """Search alerts by keyword query.  Returns up to *max_results*."""
        query_kw = set(_extract_keywords(query))
        if not query_kw:
            return []

        scored: List[Tuple[float, SafeonwebAlert]] = []
        for alert in self._alerts:
            alert_kw = set(alert.keywords)
            overlap = query_kw & alert_kw
            if overlap:
                score = len(overlap) / max(len(query_kw), 1)
                scored.append((score, alert))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [alert for _, alert in scored[:max_results]]


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------

_feed: Optional[SafeonwebFeed] = None


def _get_feed() -> SafeonwebFeed:
    """Return the module-level SafeonwebFeed singleton."""
    global _feed
    if _feed is None:
        _feed = SafeonwebFeed()
    return _feed


def fetch_safeonweb_alerts(timeout: float = 10.0) -> int:
    """Fetch fresh Safeonweb alerts (convenience wrapper).

    Returns the number of new alerts.
    """
    return _get_feed().fetch(timeout=timeout)


def get_latest_alerts(
    count: int = 5,
    language: Optional[str] = None,
) -> List[SafeonwebAlert]:
    """Return the latest cached Safeonweb alerts."""
    return _get_feed().get_latest(count=count, language=language)


def match_text_against_alerts(text: str) -> MatchResult:
    """Check if *text* matches any known Safeonweb alert."""
    return _get_feed().match_text(text)


def search_alerts(query: str, max_results: int = 5) -> List[SafeonwebAlert]:
    """Search cached Safeonweb alerts by keyword."""
    return _get_feed().search(query, max_results=max_results)
