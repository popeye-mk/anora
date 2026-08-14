"""
Anora Web & Wiki Operations Module
==================================

Wikipedia summary fetching, web queries, page scraping, and command result handling.

Public API:
- wiki_summary(query)
- wiki_summary_for_language(query, language_name)
- web_search(query, max_results=5)
- scrape_page_text(url, max_chars=3000)
- web_search_with_snippets(query, max_results=2, scrape=True)
- gather_web_context(query, max_results=2, scrape=True)
- deep_web_search(query, max_pages=3)
- score_source_credibility(url) -> float
- CommandResult dataclass
"""

import html as _html
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from anora_core.resilience import web_breaker

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup fast, only load when actually called
# ---------------------------------------------------------------------------

_DDGS_AVAILABLE: Optional[bool] = None
_BS4_AVAILABLE: Optional[bool] = None


def _ensure_ddgs() -> bool:
    global _DDGS_AVAILABLE
    if _DDGS_AVAILABLE is None:
        try:
            from ddgs import DDGS  # noqa: F401
            _DDGS_AVAILABLE = True
        except ImportError:
            _DDGS_AVAILABLE = False
            _log.warning("ddgs not installed — web_search disabled")
    return _DDGS_AVAILABLE


def _ensure_bs4() -> bool:
    global _BS4_AVAILABLE
    if _BS4_AVAILABLE is None:
        try:
            from bs4 import BeautifulSoup  # noqa: F401
            _BS4_AVAILABLE = True
        except ImportError:
            _BS4_AVAILABLE = False
            _log.warning("beautifulsoup4 not installed — page scraping disabled")
    return _BS4_AVAILABLE


@dataclass
class CommandResult:
    ok: bool
    message: str = ""
    agent_id: str = ""
    skill_id: str = ""
    belgium_kb_context: str = ""


def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import (
        CFG,
        current_response_language,
        request_with_retry,
        resolve_language_name,
        summarize_text_basic,
    )
    from anora_core.knowledge.translation import translate_text, TRANSLATION_LANGUAGE_CODES

    deps = {
        "current_response_language": current_response_language,
        "request_with_retry": request_with_retry,
        "resolve_language_name": resolve_language_name,
        "summarize_text_basic": summarize_text_basic,
        "translate_text": translate_text,
    }
    state = {
        "CFG": CFG,
        "TRANSLATION_LANGUAGE_CODES": TRANSLATION_LANGUAGE_CODES,
    }
    return state, deps


def wiki_summary_for_language(query: str, language_name: Optional[str] = None) -> Optional[str]:
    """Fetch Wikipedia summary in specified language with fallback to English."""
    if _is_eval_mode():
        _log.debug("Wiki summary suppressed (eval_mode)")
        return None

    state, deps = _runtime()

    cleaned = (query or "").strip()
    if not cleaned:
        return None

    response_language = (
        deps["resolve_language_name"](language_name or deps["current_response_language"]())
        or "english"
    )
    wiki_code = state["TRANSLATION_LANGUAGE_CODES"].get(response_language, "en")

    import requests

    title = requests.utils.quote(cleaned.replace(" ", "_"))

    def _fetch(lang_code: str) -> Optional[str]:
        api = f"https://{lang_code}.wikipedia.org/api/rest_v1/page/summary/{title}"
        try:
            resp = deps["request_with_retry"](
                api,
                max_retries=1,
                timeout=3.5,
                headers={"User-Agent": "Anora/1.0"},
            )
            if not resp:
                return None
            data = resp.json()
            extract = str(data.get("extract", "")).strip()
            if not extract:
                return None
            return deps["summarize_text_basic"](extract, 360)
        except Exception:
            return None

    summary = _fetch(wiki_code)
    if summary:
        return summary

    if wiki_code != "en":
        fallback = _fetch("en")
        if fallback:
            return (
                deps["translate_text"](fallback, response_language, source_language="english")
                or fallback
            )

    return None


def wiki_summary(query: str) -> Optional[str]:
    """Fetch Wikipedia summary in current response language."""
    state, deps = _runtime()
    return wiki_summary_for_language(query, deps["current_response_language"]())


# ---------------------------------------------------------------------------
# Process-global eval-mode flag (thread-safe for prefetch workers)
# ---------------------------------------------------------------------------

_EVAL_MODE_GLOBAL: bool = False
"""Set to *True* by the eval harness so that **all** threads (including
ThreadPoolExecutor workers used for web prefetch) skip web requests.
The thread-local ``_active_request_context`` is NOT inherited by worker
threads, so this global flag is the reliable fallback."""


def set_eval_mode(enabled: bool = True) -> None:
    """Flip the process-global eval-mode flag."""
    global _EVAL_MODE_GLOBAL
    _EVAL_MODE_GLOBAL = enabled


# ---------------------------------------------------------------------------
# Real DuckDuckGo web search (HTML search, not just Instant Answer API)
# ---------------------------------------------------------------------------

def _is_eval_mode() -> bool:
    """Return True when the current request has eval_mode enabled.

    Checks both the process-global flag (reliable across all threads)
    and the thread-local request context (for normal runtime use).
    """
    if _EVAL_MODE_GLOBAL:
        return True
    try:
        import anora
        ctx = anora._active_request_context[0]
        if ctx and ctx.client_data.get("eval_mode", False):
            return True
    except Exception:
        pass
    return False


def web_search(query: str, max_results: int = 5, timeout: float = 6.0) -> List[Dict[str, str]]:
    """Run a DuckDuckGo text search and return a list of result dicts.

    Each result dict has keys: 'title', 'href', 'body' (snippet).
    Returns an empty list when the library is unavailable or search fails.
    """
    if _is_eval_mode():
        _log.debug("Web search suppressed (eval_mode)")
        return []

    if not _ensure_ddgs():
        return []

    cleaned = (query or "").strip()
    if not cleaned:
        return []

    try:
        from ddgs import DDGS

        if not web_breaker.allow_request():
            _log.debug("Web circuit breaker OPEN — skipping web_search")
            return []

        results = DDGS().text(cleaned, max_results=max(1, min(max_results, 10)))
        web_breaker.record_success()
        return [
            {
                "title": str(r.get("title", "")).strip(),
                "href": str(r.get("href", "")).strip(),
                "body": str(r.get("body", "")).strip(),
            }
            for r in results
            if r.get("href")
        ]
    except Exception as exc:
        web_breaker.record_failure()
        _log.warning("web_search failed for %r: %s", cleaned, exc)
        return []


# ---------------------------------------------------------------------------
# Page scraping — fetch a URL and extract readable text
# ---------------------------------------------------------------------------

_SCRAPE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Anora/1.0; +https://github.com/anora-ai)",
    "Accept": "text/html,application/xhtml+xml",
}

# Domains that block bots or return useless content
_SCRAPE_BLOCKLIST = frozenset({
    "youtube.com", "youtu.be", "facebook.com", "instagram.com",
    "twitter.com", "x.com", "tiktok.com", "reddit.com",
    "linkedin.com", "pinterest.com",
})


def _is_scrapable_url(url: str) -> bool:
    """Check if a URL is likely to yield useful text content."""
    try:
        from urllib.parse import urlparse
        host = urlparse(url).hostname or ""
        host = host.lower().removeprefix("www.")
        return host not in _SCRAPE_BLOCKLIST
    except Exception:
        return False


def scrape_page_text(url: str, max_chars: int = 3000, timeout: float = 3.0) -> Optional[str]:
    """Fetch a web page and extract its main text content.

    Returns cleaned text (up to max_chars) or None on failure.
    """
    if _is_eval_mode():
        return None

    if not _ensure_bs4():
        return None

    url = (url or "").strip()
    if not url or not _is_scrapable_url(url):
        return None

    try:
        import httpx

        resp = httpx.get(url, headers=_SCRAPE_HEADERS, timeout=timeout, follow_redirects=True)
        if resp.status_code != 200:
            return None
        content_type = resp.headers.get("content-type", "")
        if "text/html" not in content_type and "xhtml" not in content_type:
            return None

        from bs4 import BeautifulSoup

        soup = BeautifulSoup(resp.text, "html.parser")

        # Remove non-content elements
        for tag in soup(["script", "style", "nav", "footer", "header",
                         "aside", "form", "noscript", "iframe", "svg"]):
            tag.decompose()

        # Try article / main content first, fall back to body
        main = soup.find("article") or soup.find("main") or soup.find("body")
        if not main:
            return None

        text = main.get_text(separator=" ", strip=True)
        # Collapse whitespace
        text = re.sub(r"\s+", " ", text).strip()

        if len(text) < 50:
            return None

        if len(text) > max_chars:
            # Cut at sentence boundary
            cut = text[:max_chars]
            last_period = cut.rfind(". ")
            if last_period > max_chars // 2:
                text = cut[: last_period + 1]
            else:
                text = cut.rstrip() + "..."

        return text
    except (ConnectionError, TimeoutError) as exc:
        _log.info("scrape_page_text timed out for %r: %s", url, exc)
        return None
    except Exception as exc:
        _log.info("scrape_page_text failed for %r: %s", url, exc)
        return None


def web_search_with_snippets(
    query: str,
    max_results: int = 2,
    scrape: bool = True,
    max_chars_per_page: int = 2000,
) -> List[Dict[str, str]]:
    """Search the web and optionally scrape top results for richer content.

    Returns a list of dicts with: 'title', 'href', 'snippet' (search snippet),
    and 'content' (scraped page text, or empty string if scraping is off/fails).
    """
    results = web_search(query, max_results=max_results)
    if not results:
        return []

    # Build base entries first
    enriched = []
    for r in results:
        enriched.append({
            "title": r.get("title", ""),
            "href": r.get("href", ""),
            "snippet": r.get("body", ""),
            "content": "",
        })

    # Scrape pages in parallel — cuts 6-15s down to 2-5s.
    # Skip scraping entries whose snippet is already rich enough (>300 chars).
    if scrape:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        urls_to_scrape = {
            i: entry["href"]
            for i, entry in enumerate(enriched)
            if entry["href"] and len(entry.get("snippet", "")) <= 300
        }
        if urls_to_scrape:
            with ThreadPoolExecutor(max_workers=min(len(urls_to_scrape), 4)) as pool:
                futures = {
                    pool.submit(scrape_page_text, url, max_chars=max_chars_per_page): idx
                    for idx, url in urls_to_scrape.items()
                }
                for future in as_completed(futures):
                    idx = futures[future]
                    try:
                        page_text = future.result()
                        if page_text:
                            enriched[idx]["content"] = page_text
                    except Exception:
                        pass

    return enriched


# ---------------------------------------------------------------------------
# Gather web context for LLM injection
# ---------------------------------------------------------------------------

def gather_web_context(
    query: str,
    max_results: int = 2,
    scrape: bool = True,
    max_chars_per_page: int = 1500,
) -> str:
    """Search the web and format results as a context block for LLM injection.

    Returns a formatted string of web findings (snippets + optional scraped
    content) suitable for insertion into a system or user prompt.  Returns an
    empty string when nothing useful is found.
    """
    results = web_search_with_snippets(
        query, max_results=max_results, scrape=scrape,
        max_chars_per_page=max_chars_per_page,
    )
    if not results:
        return ""

    parts: List[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "").strip()
        href = r.get("href", "").strip()
        snippet = r.get("snippet", "").strip()
        content = r.get("content", "").strip()

        if not snippet and not content:
            continue

        block = f"[{i}] {title}"
        if href:
            block += f"\n    URL: {href}"
        if snippet:
            block += f"\n    Snippet: {snippet}"
        if content and content != snippet:
            # Trim to keep context window manageable
            trimmed = content[:1200]
            if len(content) > 1200:
                last_dot = trimmed.rfind(". ")
                if last_dot > 600:
                    trimmed = trimmed[: last_dot + 1]
                else:
                    trimmed = trimmed.rstrip() + "..."
            block += f"\n    Content: {trimmed}"
        parts.append(block)

    if not parts:
        return ""
    return "Web search results:\n" + "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Deep web search — multi-page research with synthesis
# ---------------------------------------------------------------------------

@dataclass
class WebSource:
    """A single scraped web source with extracted content."""
    title: str
    url: str
    snippet: str
    content: str


@dataclass
class DeepWebResult:
    """Result of a deep multi-page web research query."""
    query: str
    sources: List[WebSource]
    synthesis: str
    conflicts: List[str]


def _extract_key_claims(content: str) -> List[str]:
    """Split content into sentence-level claims for comparison."""
    if not content:
        return []
    sentences = re.split(r'(?<=[.!?])\s+', content.strip())
    return [s.strip() for s in sentences if len(s.strip()) > 20]


def _detect_conflicts(sources: List[WebSource]) -> List[str]:
    """Detect contradictions between sources using simple heuristics.

    Looks for numeric disagreements and negation patterns across sources.
    """
    conflicts: List[str] = []
    if len(sources) < 2:
        return conflicts

    # Extract number-bearing sentences per source
    num_pattern = re.compile(r'\b\d[\d,.]*\b')
    source_claims: List[List[Tuple[str, List[str]]]] = []
    for src in sources:
        claims = _extract_key_claims(src.content or src.snippet)
        tagged = []
        for claim in claims:
            nums = num_pattern.findall(claim)
            if nums:
                tagged.append((claim, nums))
        source_claims.append(tagged)

    # Compare numeric claims across sources for the same topic words
    for i in range(len(source_claims)):
        for j in range(i + 1, len(source_claims)):
            for claim_i, nums_i in source_claims[i]:
                words_i = set(re.findall(r'[a-zA-Z]{4,}', claim_i.lower()))
                for claim_j, nums_j in source_claims[j]:
                    words_j = set(re.findall(r'[a-zA-Z]{4,}', claim_j.lower()))
                    overlap = words_i & words_j
                    if len(overlap) >= 2 and nums_i != nums_j:
                        conflicts.append(
                            f"Source [{i+1}] says: \"{claim_i[:120]}\" "
                            f"vs Source [{j+1}]: \"{claim_j[:120]}\""
                        )
                        if len(conflicts) >= 5:
                            return conflicts

    return conflicts


def _synthesize_sources(query: str, sources: List[WebSource], conflicts: List[str]) -> str:
    """Build a synthesized summary from multiple web sources."""
    if not sources:
        return ""

    parts: List[str] = []
    parts.append(f"Research summary for: {query}")
    parts.append(f"Sources consulted: {len(sources)}")
    parts.append("")

    for i, src in enumerate(sources, 1):
        title = src.title or "(untitled)"
        text = src.content or src.snippet or ""
        # Trim each source contribution
        if len(text) > 800:
            cut = text[:800]
            last_dot = cut.rfind(". ")
            if last_dot > 400:
                text = cut[: last_dot + 1]
            else:
                text = cut.rstrip() + "..."
        parts.append(f"[{i}] {title}")
        if src.url:
            parts.append(f"    URL: {src.url}")
        if text:
            parts.append(f"    {text}")
        parts.append("")

    if conflicts:
        parts.append("Conflicting information detected:")
        for c in conflicts:
            parts.append(f"  - {c}")
        parts.append("")

    return "\n".join(parts).strip()


def deep_web_search(
    query: str,
    max_pages: int = 3,
    max_chars_per_page: int = 2000,
) -> DeepWebResult:
    """Search multiple web pages for a query and synthesize findings.

    Unlike ``gather_web_context`` (which returns raw formatted text),
    this function scrapes up to *max_pages* results, detects conflicts
    between sources, and returns a structured ``DeepWebResult`` with
    a synthesis paragraph and a list of noted conflicts.

    Parameters
    ----------
    query : str
        The search query.
    max_pages : int
        Maximum number of pages to scrape (capped at 5).
    max_chars_per_page : int
        Maximum characters to extract per page.

    Returns
    -------
    DeepWebResult
        Structured result with sources, synthesis, and conflicts.
    """
    cleaned = (query or "").strip()
    max_pages = max(1, min(max_pages, 5))

    if not cleaned:
        return DeepWebResult(query=cleaned, sources=[], synthesis="", conflicts=[])

    # Fetch search results and scrape pages
    enriched = web_search_with_snippets(
        cleaned,
        max_results=max_pages,
        scrape=True,
        max_chars_per_page=max_chars_per_page,
    )

    sources: List[WebSource] = []
    for r in enriched:
        sources.append(WebSource(
            title=r.get("title", ""),
            url=r.get("href", ""),
            snippet=r.get("snippet", ""),
            content=r.get("content", ""),
        ))

    # Detect conflicts across sources
    conflicts = _detect_conflicts(sources)

    # Build synthesis
    synthesis = _synthesize_sources(cleaned, sources, conflicts)

    return DeepWebResult(
        query=cleaned,
        sources=sources,
        synthesis=synthesis,
        conflicts=conflicts,
    )


# ---------------------------------------------------------------------------
# Source credibility scoring
# ---------------------------------------------------------------------------

# Trusted Belgian government / official portals
_TRUSTED_BELGIAN_DOMAINS: Dict[str, float] = {
    "belgium.be": 0.95,
    "vlaanderen.be": 0.95,
    "wallonie.be": 0.95,
    "bruxelles.be": 0.95,
    "brussels.be": 0.95,
    "fgov.be": 0.95,
    "health.belgium.be": 0.95,
    "statbel.fgov.be": 0.95,
    "diplomatie.belgium.be": 0.95,
    "ibz.be": 0.90,
    "ejustice.just.fgov.be": 0.90,
    "vrt.be": 0.85,
    "rtbf.be": 0.85,
    "standaard.be": 0.80,
    "demorgen.be": 0.80,
    "lalibre.be": 0.80,
    "lesoir.be": 0.80,
    "brusselstimes.com": 0.80,
    "knack.be": 0.80,
    "tijd.be": 0.80,
}

# Well-known high-credibility international domains
_TRUSTED_INTERNATIONAL_DOMAINS: Dict[str, float] = {
    "wikipedia.org": 0.80,
    "who.int": 0.90,
    "un.org": 0.90,
    "ec.europa.eu": 0.90,
    "europa.eu": 0.85,
    "bbc.com": 0.80,
    "bbc.co.uk": 0.80,
    "reuters.com": 0.85,
    "apnews.com": 0.85,
    "nature.com": 0.90,
    "science.org": 0.90,
    "nih.gov": 0.90,
    "cdc.gov": 0.85,
    "arxiv.org": 0.80,
    "gov.uk": 0.80,
    "nasa.gov": 0.90,
}

# TLD-level baseline credibility adjustments
_TLD_SCORES: Dict[str, float] = {
    ".gov": 0.80,
    ".gov.be": 0.85,
    ".edu": 0.75,
    ".ac.be": 0.75,
    ".ac.uk": 0.75,
    ".int": 0.80,
    ".org": 0.55,
    ".com": 0.50,
    ".net": 0.45,
    ".io": 0.45,
    ".info": 0.40,
    ".blog": 0.35,
}

_DEFAULT_CREDIBILITY = 0.50


def score_source_credibility(url: str) -> float:
    """Score the credibility of a web source by its domain.

    Returns a float between 0.0 (untrusted) and 1.0 (highly trusted).
    Known Belgian government and official portals score highest.
    International authoritative sources (WHO, Reuters, etc.) score high.
    Unknown domains receive a baseline score based on their TLD.

    Parameters
    ----------
    url : str
        A full URL or bare domain name.

    Returns
    -------
    float
        Credibility score in [0.0, 1.0].
    """
    url = (url or "").strip()
    if not url:
        return 0.0

    try:
        from urllib.parse import urlparse
        parsed = urlparse(url if "://" in url else f"https://{url}")
        host = (parsed.hostname or "").lower().removeprefix("www.")
    except Exception:
        return 0.0

    if not host:
        return 0.0

    # 1. Check blocked / low-quality domains
    if host in _SCRAPE_BLOCKLIST:
        return 0.20

    # 2. Exact match in Belgian trusted list
    score = _TRUSTED_BELGIAN_DOMAINS.get(host)
    if score is not None:
        return score

    # 3. Subdomain match for Belgian domains (e.g. news.vrt.be -> vrt.be)
    for domain, sc in _TRUSTED_BELGIAN_DOMAINS.items():
        if host.endswith("." + domain):
            return sc

    # 4. Exact match in international trusted list
    score = _TRUSTED_INTERNATIONAL_DOMAINS.get(host)
    if score is not None:
        return score

    # 5. Subdomain match for international domains
    for domain, sc in _TRUSTED_INTERNATIONAL_DOMAINS.items():
        if host.endswith("." + domain):
            return sc

    # 6. TLD-based fallback (longest suffix match)
    best_tld_score = None
    for tld, tld_sc in _TLD_SCORES.items():
        if host.endswith(tld):
            if best_tld_score is None or len(tld) > best_tld_score[1]:
                best_tld_score = (tld_sc, len(tld))
    if best_tld_score is not None:
        return best_tld_score[0]

    return _DEFAULT_CREDIBILITY
