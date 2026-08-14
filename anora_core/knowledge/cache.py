"""Knowledge cache with tiered TTL, LRU, and semantic similarity fallback.

Extracted from anora.py to reduce file size.  All state is module-level;
callers pass the runtime ``cfg`` dict so this module never imports ``anora``
directly (avoids circular imports).
"""

import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, Optional

from anora_core.utils import (
    load_json as _load_json,
    save_json as _save_json,
    defer_json_write as _defer_json_write,
)
from anora_core.knowledge.query import normalize_cache_key

# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------
_knowledge_cache_lock = threading.Lock()
_knowledge_cache: Optional[dict] = None
_knowledge_lru: dict = {}          # OrderedDict-style LRU for fast exact lookups
_KNOWLEDGE_LRU_MAX = 256
_knowledge_cache_last_maintain = 0  # monotonic timestamp of last maintenance run

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------------------
# Tiered-TTL regexes (used only by cache maintenance)
# ---------------------------------------------------------------------------
_RE_TIME_SENSITIVE = re.compile(
    r"\b(today|tonight|tomorrow|yesterday|this week|current|latest|now|right now"
    r"|vandaag|morgen|gisteren|deze week|actueel"
    r"|aujourd'?hui|demain|hier|cette semaine|actuel)\b",
    re.IGNORECASE,
)
_RE_VERY_STABLE = re.compile(
    r"\b(tax|taxes|healthcare|health care|hospital|pharmacy|transport"
    r"|municipality|immigration|education|employment|housing|banking"
    r"|belasting|ziekenfonds|mutualite|ziekenhuis|apotheek|vervoer"
    r"|gemeente|onderwijs|werkgelegenheid|woning|bankrekening"
    r"|impot|sante|hopital|pharmacie|transport|commune|education"
    r"|emploi|logement|banque)\b",
    re.IGNORECASE,
)

# Minimum content tokens required to attempt FAISS semantic cache lookup.
# Very short keys (1 token) are too ambiguous for reliable similarity matching.
_CACHE_SEMANTIC_MIN_TOKENS = 2
# Cosine similarity threshold for accepting a semantically-similar cached answer.
# 0.85 on normalized inner-product is demanding enough to avoid false positives.
_CACHE_SEMANTIC_THRESHOLD = 0.85


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _knowledge_lru_put(key: str, value: str) -> None:
    """Insert *key* into the in-memory LRU, evicting oldest if full."""
    global _knowledge_lru
    _knowledge_lru.pop(key, None)
    _knowledge_lru[key] = (value, time.time())
    if len(_knowledge_lru) > _KNOWLEDGE_LRU_MAX:
        _knowledge_lru.pop(next(iter(_knowledge_lru)))


def _knowledge_cache_maintain_locked(cache: dict, cfg: dict) -> bool:
    """Prune expired and overflow cache entries; caller must hold _knowledge_cache_lock."""
    items = cache.get("items")
    if not isinstance(items, dict) or not items:
        return False

    changed = False
    now = int(time.time())
    default_ttl = int(cfg.get("knowledge_cache_ttl_seconds", 86400))
    max_items = int(cfg.get("knowledge_cache_max_items", 500))

    if default_ttl > 0:
        expired_keys = []
        for key, value in items.items():
            if not isinstance(value, dict):
                expired_keys.append(key)
                continue
            ts = int(value.get("ts", 0))
            # Web-sourced entries are capped at 24 h regardless of config.
            entry_ttl = _effective_ttl(value, default_ttl)
            if _RE_TIME_SENSITIVE.search(key) or entry_ttl < 3600:
                pass  # keep entry_ttl as-is (already tight)
            elif _RE_VERY_STABLE.search(key):
                entry_ttl = entry_ttl * 30
            else:
                entry_ttl = entry_ttl * 14
            if now - ts >= entry_ttl:
                expired_keys.append(key)
        if expired_keys:
            for key in expired_keys:
                items.pop(key, None)
            changed = True

    if max_items >= 0 and len(items) > max_items:
        ordered = sorted(
            items.items(),
            key=lambda pair: int(pair[1].get("ts", 0)) if isinstance(pair[1], dict) else 0,
        )
        to_remove = len(items) - max_items
        for idx in range(to_remove):
            items.pop(ordered[idx][0], None)
        changed = True

    return changed


def _semantic_cache_lookup(
    normalized_query: str,
    language: str,
    items: dict,
    threshold: float = _CACHE_SEMANTIC_THRESHOLD,
    cfg: Optional[dict] = None,
) -> Optional[str]:
    """Return a cached answer via semantic similarity when exact key lookup fails."""
    if not items or len(normalized_query.split()) < _CACHE_SEMANTIC_MIN_TOKENS:
        return None

    try:
        from anora_services.memory_semantic import (
            semantic_search_memory as _sem_search,
            _model_cache,
            DEFAULT_EMBEDDING_MODEL as _DEFAULT_MODEL,
        )
    except ImportError:
        return None

    if _DEFAULT_MODEL not in _model_cache or _model_cache[_DEFAULT_MODEL] is None:
        return None

    lang_prefix = f"{language}:"
    search_dict: Dict[str, str] = {}
    key_map: Dict[str, str] = {}

    now = time.time()
    sem_ttl = int((cfg or {}).get("knowledge_cache_ttl_seconds", 0))

    for full_key, payload in items.items():
        if not isinstance(payload, dict):
            continue
        if not full_key.startswith(lang_prefix):
            continue
        # Skip expired entries so the semantic fallback never resurrects them.
        if sem_ttl > 0:
            ts = int(payload.get("ts", 0))
            if ts and (now - ts) >= sem_ttl:
                continue
        stripped = full_key[len(lang_prefix):]
        if not stripped:
            continue
        answer = payload.get("answer", "")
        if not answer:
            continue
        search_dict[stripped] = ""
        key_map[stripped] = full_key

    if not search_dict:
        return None

    results = _sem_search(search_dict, normalized_query, top_k=1)
    if not results:
        return None

    top = results[0]
    if float(top.get("score", 0.0)) < threshold:
        return None

    matched_stripped = top.get("key", "")
    full_key = key_map.get(matched_stripped)
    if not full_key:
        return None

    payload = items.get(full_key)
    if not isinstance(payload, dict):
        return None
    answer = payload.get("answer", "")
    return str(answer) if answer else None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def knowledge_cache_load(cfg: dict) -> dict:
    """Load or return the singleton knowledge cache dict."""
    global _knowledge_cache
    with _knowledge_cache_lock:
        if _knowledge_cache is None:
            loaded = _load_json(cfg.get("knowledge_cache_file", "knowledge_cache.json"), {"items": {}})
            if not isinstance(loaded, dict):
                loaded = {"items": {}}
            if not isinstance(loaded.get("items"), dict):
                loaded["items"] = {}
            _knowledge_cache = loaded
        return _knowledge_cache


def knowledge_cache_get(query: str, language: str, cfg: dict) -> Optional[str]:
    """Look up a cached answer by exact key, then semantic similarity fallback."""
    global _knowledge_cache_last_maintain
    normalized = normalize_cache_key(query)
    if not normalized:
        return None

    cache_key = f"{language}:{normalized}"

    # Fast path: check in-memory LRU without lock or maintenance
    lru_entry = _knowledge_lru.get(cache_key)
    if lru_entry is not None:
        answer, ts = lru_entry
        ttl = int(cfg.get("knowledge_cache_ttl_seconds", 86400))
        if ttl <= 0 or (time.time() - ts) < ttl:
            return answer
        _knowledge_lru.pop(cache_key, None)

    cache = knowledge_cache_load(cfg)

    with _knowledge_cache_lock:
        now_mono = time.monotonic()
        if now_mono - _knowledge_cache_last_maintain > 60:
            changed = _knowledge_cache_maintain_locked(cache, cfg)
            _knowledge_cache_last_maintain = now_mono
            if changed:
                _knowledge_lru.clear()
                _save_json(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)

        items = cache.get("items", {})
        item = items.get(cache_key)
        if isinstance(item, dict):
            answer = item.get("answer")
            if answer:
                item_ts = int(item.get("ts", 0))
                item_ttl = int(cfg.get("knowledge_cache_ttl_seconds", 86400))
                if item_ttl > 0 and item_ts and (time.time() - item_ts) >= item_ttl:
                    pass  # expired — skip to semantic fallback
                else:
                    result = str(answer)
                    _knowledge_lru_put(cache_key, result)
                    return result

        sem_result = _semantic_cache_lookup(normalized, language, items, cfg=cfg)
        if sem_result:
            _knowledge_lru_put(cache_key, sem_result)
        return sem_result


def knowledge_cache_set(query: str, answer: str, language: str, cfg: dict,
                        *, source_type: str = "unknown") -> None:
    """Store a query/answer pair in the knowledge cache.

    Parameters
    ----------
    source_type:
        Origin of the answer — ``"web"``, ``"memory"``, ``"kb"``, or
        ``"unknown"`` (default).  Web-sourced entries get a hard 24 h TTL
        regardless of the configured ``knowledge_cache_ttl_seconds``.
    """
    normalized = normalize_cache_key(query)
    cleaned_answer = (answer or "").strip()
    if not normalized or not cleaned_answer:
        return

    cache_key = f"{language}:{normalized}"
    _knowledge_lru_put(cache_key, cleaned_answer)

    cache = knowledge_cache_load(cfg)

    with _knowledge_cache_lock:
        cache.setdefault("items", {})
        cache["items"][cache_key] = {
            "answer": cleaned_answer,
            "ts": int(time.time()),
            "source_type": source_type,
        }

        if _knowledge_cache_maintain_locked(cache, cfg):
            _knowledge_lru.clear()
            _knowledge_lru_put(cache_key, cleaned_answer)

        _defer_json_write(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)


def knowledge_cache_count(cfg: dict) -> int:
    """Return the number of non-expired items in the cache."""
    cache = knowledge_cache_load(cfg)
    with _knowledge_cache_lock:
        changed = _knowledge_cache_maintain_locked(cache, cfg)
        if changed:
            _defer_json_write(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)
        return len(cache.get("items", {}))


def query_knowledge_db(query: str, limit: int = 1) -> Optional[str]:
    """Fallback lookup in knowledge_base.db when BELGIUM_KB has no match."""
    db_path = os.path.join(_BASE_DIR, "data", "knowledge", "knowledge_base.db")
    if not os.path.isfile(db_path):
        db_path = os.path.join(_BASE_DIR, "data", "knowledge_base.db")  # legacy fallback
    if not os.path.isfile(db_path):
        return None
    terms = [t.strip().lower() for t in query.split() if len(t.strip()) > 2]
    if not terms:
        return None
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        placeholders = ",".join("?" for _ in terms)
        row = conn.execute(
            f"""
            SELECT t.content, COUNT(*) AS score
            FROM topic_keywords k
            JOIN topics t ON t.topic_id = k.topic_id
            WHERE k.keyword IN ({placeholders})
            GROUP BY t.topic_id
            ORDER BY score DESC
            LIMIT ?
            """,
            [*terms, limit],
        ).fetchone()
        conn.close()
        return str(row["content"]) if row else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# TTL-aware invalidation  (Milestone 3B.3)
# ---------------------------------------------------------------------------

# Hard cap for web-sourced cache entries (seconds).
_WEB_SOURCE_TTL = 86400  # 24 hours


def _effective_ttl(entry: dict, default_ttl: int) -> int:
    """Return the effective TTL for a cache *entry*.

    Web-sourced entries are capped at 24 h regardless of the configured TTL.
    """
    source = entry.get("source_type", "unknown")
    if source == "web":
        return min(default_ttl, _WEB_SOURCE_TTL) if default_ttl > 0 else _WEB_SOURCE_TTL
    return default_ttl


def invalidate_cache_on_memory_change(cfg: dict) -> int:
    """Drop cache entries sourced from memory after a new memory is stored.

    Returns the number of entries removed.
    """
    cache = knowledge_cache_load(cfg)
    removed = 0
    with _knowledge_cache_lock:
        items = cache.get("items")
        if not isinstance(items, dict):
            return 0
        keys_to_drop = [
            k for k, v in items.items()
            if isinstance(v, dict) and v.get("source_type") == "memory"
        ]
        for k in keys_to_drop:
            items.pop(k, None)
            removed += 1
        if removed:
            _knowledge_lru.clear()
            _defer_json_write(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)
    return removed


def invalidate_cache_on_kb_update(cfg: dict) -> int:
    """Drop cache entries sourced from the knowledge base after a KB update.

    Returns the number of entries removed.
    """
    cache = knowledge_cache_load(cfg)
    removed = 0
    with _knowledge_cache_lock:
        items = cache.get("items")
        if not isinstance(items, dict):
            return 0
        keys_to_drop = [
            k for k, v in items.items()
            if isinstance(v, dict) and v.get("source_type") == "kb"
        ]
        for k in keys_to_drop:
            items.pop(k, None)
            removed += 1
        if removed:
            _knowledge_lru.clear()
            _defer_json_write(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)
    return removed


def invalidate_expired_web_entries(cfg: dict) -> int:
    """Eagerly prune web-sourced entries older than 24 h.

    Returns the number of entries removed.
    """
    cache = knowledge_cache_load(cfg)
    removed = 0
    now = time.time()
    with _knowledge_cache_lock:
        items = cache.get("items")
        if not isinstance(items, dict):
            return 0
        keys_to_drop = []
        for k, v in items.items():
            if not isinstance(v, dict):
                continue
            if v.get("source_type") != "web":
                continue
            ts = int(v.get("ts", 0))
            if ts and (now - ts) >= _WEB_SOURCE_TTL:
                keys_to_drop.append(k)
        for k in keys_to_drop:
            items.pop(k, None)
            removed += 1
        if removed:
            _knowledge_lru.clear()
            _defer_json_write(cfg.get("knowledge_cache_file", "knowledge_cache.json"), cache)
    return removed
