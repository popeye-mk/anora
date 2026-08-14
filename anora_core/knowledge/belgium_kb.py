"""Belgium knowledge base — thin SQLite-backed loader.

All topic content, keyword mappings, and official links are stored in
``data/knowledge_base.db`` (tables ``belgium_kb_content``,
``belgium_kb_keywords``, ``belgium_official_links``,
``belgium_official_link_keywords``).

Populate the database with::

    python scripts/migrate_belgium_kb_to_sqlite.py

Public API (unchanged from the previous in-memory version):

* ``BELGIUM_KB_LOCALIZED``  – Dict[str, Dict[str, str]]
* ``BELGIUM_KB``            – Dict[str, str]  (English-only, backward compat)
* ``get_belgium_kb_content(topic, language)``
* ``_belgium_keyword_map``  – Dict[str, List[str]]
* ``BELGIUM_OFFICIAL_LINKS`` – Dict[str, Dict[str, Any]]
* ``BELGIUM_CONTEXT_TOKENS`` – Set[str]
* ``BELGIUM_SCORING_STOPWORDS`` – Set[str]
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any, Dict, List, Optional, Set

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DB_PATH = os.path.join(_PROJECT_ROOT, "data", "knowledge", "knowledge_base.db")
if not os.path.isfile(_DB_PATH):
    _DB_PATH = os.path.join(_PROJECT_ROOT, "data", "knowledge_base.db")

# ---------------------------------------------------------------------------
# Lazy-load cache
# ---------------------------------------------------------------------------
_loaded = False
BELGIUM_KB_LOCALIZED: Dict[str, Dict[str, str]] = {}
BELGIUM_KB: Dict[str, str] = {}
_belgium_keyword_map: Dict[str, List[str]] = {}
BELGIUM_OFFICIAL_LINKS: Dict[str, Dict[str, Any]] = {}


def _load_from_db() -> None:
    """Load Belgium KB data from SQLite into module-level dicts (once)."""
    global _loaded
    if _loaded:
        return

    if not os.path.isfile(_DB_PATH):
        _loaded = True
        return

    conn = sqlite3.connect(_DB_PATH)
    try:
        # --- Localized content ---
        for topic, lang, content in conn.execute(
            "SELECT topic, language, content FROM belgium_kb_content ORDER BY topic, language"
        ):
            BELGIUM_KB_LOCALIZED.setdefault(topic, {})[lang] = content

        # --- Backward-compat English-only dict ---
        for topic, langs in BELGIUM_KB_LOCALIZED.items():
            eng = langs.get("english")
            if eng:
                BELGIUM_KB[topic] = eng

        # --- Keyword map ---
        for topic, keyword in conn.execute(
            "SELECT topic, keyword FROM belgium_kb_keywords ORDER BY topic, keyword"
        ):
            _belgium_keyword_map.setdefault(topic, []).append(keyword)

        # --- Official links ---
        for key, url, label in conn.execute(
            "SELECT key, url, label FROM belgium_official_links"
        ):
            BELGIUM_OFFICIAL_LINKS[key] = {"url": url, "label": label, "keywords": []}

        for link_key, keyword in conn.execute(
            "SELECT link_key, keyword FROM belgium_official_link_keywords"
        ):
            if link_key in BELGIUM_OFFICIAL_LINKS:
                BELGIUM_OFFICIAL_LINKS[link_key]["keywords"].append(keyword)
    finally:
        conn.close()

    _loaded = True


# ---------------------------------------------------------------------------
# Small static sets (kept inline — no benefit from DB)
# ---------------------------------------------------------------------------

BELGIUM_SCORING_STOPWORDS: Set[str] = {
    "a", "an", "the", "to", "for", "of", "in", "on", "at", "and", "or", "my", "me",
    "with", "about", "from", "is", "are", "be", "i", "need", "help", "please",
}

BELGIUM_CONTEXT_TOKENS: Set[str] = {
    "belgium", "belgian", "belgie", "belgique", "brussels", "flanders", "wallonia",
}


# ---------------------------------------------------------------------------
# Public helper
# ---------------------------------------------------------------------------

def get_belgium_kb_content(topic: str, language: str = "english") -> Optional[str]:
    """Get Belgium KB content in the specified language.

    Args:
        topic: The KB topic key (e.g., 'municipality', 'healthcare')
        language: Language code (english, dutch, french). Defaults to 'english'.

    Returns:
        The localized content string, or None if topic not found.
    """
    _load_from_db()
    if topic not in BELGIUM_KB_LOCALIZED:
        return None
    content_dict = BELGIUM_KB_LOCALIZED[topic]
    return content_dict.get(language) or content_dict.get("english")


# ---------------------------------------------------------------------------
# Eager load on import so consumers see populated dicts immediately
# ---------------------------------------------------------------------------
_load_from_db()
