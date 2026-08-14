"""
Anora News Awareness Module
============================

Fetch headlines from RSS feeds and store them as episodic memories
tagged ``"news"`` so Anora can reference current events.

Public API:
- DEFAULT_RSS_FEEDS  — fallback Belgian news feed URLs
- fetch_news_headlines(feeds, max_per_feed=5)
- store_news_as_episodes(headlines)
- refresh_news(max_per_feed=5)
"""

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

import httpx

from anora_core.resilience import web_breaker

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults — Belgian news RSS feeds
# ---------------------------------------------------------------------------

DEFAULT_RSS_FEEDS: List[str] = [
    "https://www.vrt.be/vrtnws/nl.rss.articles.xml",
    "https://www.rtbf.be/article/rss",
    "https://www.brusselstimes.com/feed",
]

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class NewsHeadline:
    """A single news headline parsed from an RSS feed."""
    title: str
    url: str = ""
    summary: str = ""
    source: str = ""
    published: str = ""
    tags: List[str] = field(default_factory=lambda: ["news"])


# ---------------------------------------------------------------------------
# RSS fetching
# ---------------------------------------------------------------------------

_RSS_TIMEOUT = 4.0
_RSS_HEADERS = {
    "User-Agent": "Anora/1.0 (news-reader)",
    "Accept": "application/rss+xml, application/xml, text/xml",
}


def _parse_rss(xml_text: str, source_label: str) -> List[NewsHeadline]:
    """Parse RSS/Atom XML text into NewsHeadline objects."""
    headlines: List[NewsHeadline] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        _log.debug("RSS parse error for %s: %s", source_label, exc)
        return []

    # RSS 2.0 items
    items = root.findall(".//item")
    # Atom entries
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        items = root.findall(".//atom:entry", ns)

    for item in items:
        title = _xml_text(item, "title") or _xml_text(
            item, "{http://www.w3.org/2005/Atom}title"
        )
        if not title:
            continue

        link = _xml_text(item, "link") or ""
        if not link:
            link_el = item.find("{http://www.w3.org/2005/Atom}link")
            if link_el is not None:
                link = link_el.get("href", "")

        description = (
            _xml_text(item, "description")
            or _xml_text(item, "{http://www.w3.org/2005/Atom}summary")
            or ""
        )
        # Strip HTML tags from description
        description = re.sub(r"<[^>]+>", " ", description)
        description = re.sub(r"\s+", " ", description).strip()
        if len(description) > 300:
            description = description[:300].rstrip() + "..."

        pub_date = (
            _xml_text(item, "pubDate")
            or _xml_text(item, "{http://www.w3.org/2005/Atom}updated")
            or ""
        )

        headlines.append(NewsHeadline(
            title=title.strip(),
            url=link.strip(),
            summary=description,
            source=source_label,
            published=pub_date.strip(),
        ))

    return headlines


def _xml_text(el: ET.Element, tag: str) -> Optional[str]:
    """Safely get text content of a child element."""
    child = el.find(tag)
    if child is not None and child.text:
        return child.text.strip()
    return None


def fetch_news_headlines(
    feeds: Optional[List[str]] = None,
    max_per_feed: int = 5,
) -> List[NewsHeadline]:
    """Fetch headlines from a list of RSS feed URLs.

    Parameters
    ----------
    feeds : list[str] | None
        RSS URLs.  Falls back to config ``news_rss_feeds`` or DEFAULT_RSS_FEEDS.
    max_per_feed : int
        Cap headlines per feed (1-20).

    Returns
    -------
    list[NewsHeadline]
    """
    if feeds is None:
        try:
            from anora import CFG
            feeds = CFG.get("news_rss_feeds", DEFAULT_RSS_FEEDS)
        except Exception:
            feeds = DEFAULT_RSS_FEEDS

    max_per_feed = max(1, min(max_per_feed, 20))

    if not web_breaker.allow_request():
        _log.debug("Web circuit breaker OPEN — skipping news fetch")
        return []

    # Suppress outbound HTTP during eval runs
    try:
        from anora_core.knowledge.web import _is_eval_mode
        if _is_eval_mode():
            _log.debug("News fetch suppressed (eval_mode)")
            return []
    except Exception:
        pass

    all_headlines: List[NewsHeadline] = []

    for feed_url in feeds:
        try:
            resp = httpx.get(
                feed_url,
                headers=_RSS_HEADERS,
                timeout=_RSS_TIMEOUT,
                follow_redirects=True,
            )
            if resp.status_code != 200:
                _log.info("RSS feed %s returned %d", feed_url, resp.status_code)
                continue

            source_label = _source_label(feed_url)
            parsed = _parse_rss(resp.text, source_label)
            all_headlines.extend(parsed[:max_per_feed])
            web_breaker.record_success()
        except Exception as exc:
            web_breaker.record_failure()
            _log.warning("Failed to fetch RSS feed %s: %s", feed_url, exc)

    return all_headlines


def _source_label(url: str) -> str:
    """Derive a short human-readable label from a feed URL."""
    try:
        from urllib.parse import urlparse
        host = urlparse(url).hostname or url
        return host.lower().removeprefix("www.")
    except Exception:
        return url


# ---------------------------------------------------------------------------
# Store headlines as episodic memories
# ---------------------------------------------------------------------------

def store_news_as_episodes(headlines: List[NewsHeadline]) -> int:
    """Save headlines into episodic memory with a ``news`` tag.

    Returns the number of episodes successfully stored.
    """
    if not headlines:
        return 0

    from anora_core.memory.episodic_store import episodic_add

    stored = 0
    for h in headlines:
        try:
            episodic_add(
                event_type="news",
                summary=f"News: {h.title}",
                details={
                    "headline": h.title,
                    "source": h.source,
                    "url": h.url,
                    "summary": h.summary,
                    "published": h.published,
                },
                tags=h.tags,
                triggered_by="news_module",
            )
            stored += 1
        except Exception as exc:
            _log.warning("Failed to store news headline: %s", exc)

    _log.info("Stored %d/%d news headlines as episodes", stored, len(headlines))
    return stored


# ---------------------------------------------------------------------------
# Convenience: one-call refresh
# ---------------------------------------------------------------------------

def refresh_news(
    feeds: Optional[List[str]] = None,
    max_per_feed: int = 5,
) -> int:
    """Fetch headlines and store as episodic memories.  Returns count stored."""
    headlines = fetch_news_headlines(feeds=feeds, max_per_feed=max_per_feed)
    return store_news_as_episodes(headlines)
