"""Download threat-intelligence IP feeds and store a deduplicated list.

Sources:
  - abuse.ch Feodo Tracker (botnet C2 IPs)
  - abuse.ch URLhaus (malware distribution IPs)

Usage (standalone)::

    python scripts/update_threat_ips.py

Usage (library)::

    from scripts.update_threat_ips import update_threat_feed
    count = update_threat_feed("data/runtime/blocklists/threat_ips.txt")
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import urllib.request
from typing import List, Optional, Set

logger = logging.getLogger(__name__)

# Regex that loosely matches an IPv4 address (full line = bare IP).
_IP_RE = re.compile(r"^(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})$")
# Regex that extracts an IPv4 address embedded in a URL or other text.
_IP_IN_URL_RE = re.compile(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})")

_DEFAULT_DEST = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        "data",
        "runtime",
        "blocklists",
        "threat_ips.txt",
    )
)

_DEFAULT_CONFIG = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        "data",
        "anora_config.json",
    )
)

# Hard-coded fallback URLs used when the config file has no entry.
_FALLBACK_FEED_URLS: List[str] = [
    "https://feodotracker.abuse.ch/downloads/ipblocklist.txt",
    "https://urlhaus.abuse.ch/downloads/text/",
]


def _load_feed_urls(config_path: Optional[str] = None) -> List[str]:
    """Return the threat-feed URL list from *anora_config.json*, or fallback."""
    path = config_path or _DEFAULT_CONFIG
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        urls = cfg.get("threat_feed_urls")
        if isinstance(urls, list) and urls:
            return [u for u in urls if isinstance(u, str) and u]
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return list(_FALLBACK_FEED_URLS)


def _download_feed(url: str, timeout: int = 30) -> str:
    """Download a single feed URL and return its text content."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Anora-ThreatFeed/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="replace")


def _extract_ips(text: str) -> Set[str]:
    """Extract valid IPv4 addresses from feed text (one per line)."""
    ips: Set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # Try bare-IP first, then fall back to extracting IP from a URL.
        m = _IP_RE.match(stripped) or _IP_IN_URL_RE.search(stripped)
        if m:
            ip = m.group(1)
            # Basic sanity: each octet 0-255
            parts = ip.split(".")
            if all(0 <= int(p) <= 255 for p in parts):
                ips.add(ip)
    return ips


def update_threat_feed(
    dest_path: Optional[str] = None,
    config_path: Optional[str] = None,
    *,
    _download_fn=None,
) -> int:
    """Download threat feeds, deduplicate IPs, and write to *dest_path*.

    Args:
        dest_path: Output file path.  Defaults to
            ``data/runtime/blocklists/threat_ips.txt``.
        config_path: Path to ``anora_config.json`` for feed URLs.
        _download_fn: Override the HTTP download callable (for testing).

    Returns:
        The number of unique IPs written.
    """
    dest = dest_path or _DEFAULT_DEST
    download = _download_fn or _download_feed
    urls = _load_feed_urls(config_path)

    all_ips: Set[str] = set()
    for url in urls:
        try:
            text = download(url)
            found = _extract_ips(text)
            logger.info("Fetched %d IPs from %s", len(found), url)
            all_ips.update(found)
        except Exception as exc:
            logger.warning("Failed to fetch %s: %s", url, exc)

    # Ensure output directory exists.
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)

    sorted_ips = sorted(all_ips)
    with open(dest, "w", encoding="utf-8") as fh:
        fh.write(f"# Threat IPs — auto-generated, {len(sorted_ips)} entries\n")
        for ip in sorted_ips:
            fh.write(ip + "\n")

    logger.info("Wrote %d unique threat IPs to %s", len(sorted_ips), dest)
    return len(sorted_ips)


# ── CLI entry point ──────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    dest = sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_DEST
    count = update_threat_feed(dest)
    print(f"Done — {count} unique threat IPs written to {dest}")
