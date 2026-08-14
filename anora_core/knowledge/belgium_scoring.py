"""
Belgium topic scoring helpers
==============================

Extracted from ``query.py`` (task 2H-D1).

Public API:
- best_belgium_topic_match(query)
- best_belgium_official_link(query)

Internal helpers (re-exported for downstream callers):
- _belgium_scoring_tokens(text)
- _belgium_topic_score(query, keyword)
"""

from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from anora_core.knowledge.belgium_kb import (
    _belgium_keyword_map,
    _load_from_db as _load_belgium_db,
    BELGIUM_CONTEXT_TOKENS,
    BELGIUM_OFFICIAL_LINKS,
    BELGIUM_SCORING_STOPWORDS,
)
from anora_core.knowledge.query import normalize_query_text, tokenize_query_text

# ---------------------------------------------------------------------------
# Belgium topic scoring
# ---------------------------------------------------------------------------


def _belgium_scoring_tokens(text: str) -> List[str]:
    tokens = tokenize_query_text(text)
    return [tok for tok in tokens if tok not in BELGIUM_SCORING_STOPWORDS and len(tok) > 1]


def _belgium_topic_score(query: str, keyword: str) -> int:
    q = normalize_query_text(query)
    kw = normalize_query_text(keyword)
    if not q or not kw:
        return 0

    # Exact phrase hits are strongest.
    if kw == q:
        return 14
    if kw in q:
        q_tokens_ctx = set(_belgium_scoring_tokens(q))
        context_bonus = 2 if q_tokens_ctx.intersection(BELGIUM_CONTEXT_TOKENS) else 0
        return 10 + context_bonus

    q_tokens = set(_belgium_scoring_tokens(q))
    kw_tokens = set(_belgium_scoring_tokens(kw))
    if not q_tokens or not kw_tokens:
        return 0

    overlap = len(q_tokens.intersection(kw_tokens))
    if overlap == 0:
        return 0

    coverage = overlap / max(1, len(kw_tokens))
    context_bonus = 2 if q_tokens.intersection(BELGIUM_CONTEXT_TOKENS) else 0

    # Reward paraphrases based on overlap and keyword coverage.
    if overlap >= 3 or (overlap >= 2 and coverage >= 0.8):
        return 9 + context_bonus
    if overlap >= 2 and coverage >= 0.5:
        return 7 + context_bonus
    # Single overlapping token is a weak signal — only meaningful when
    # an explicit Belgium context word is also present in the query.
    if len(kw_tokens) == 1:
        return 2 + context_bonus
    return 1 + context_bonus


def best_belgium_topic_match(query: str) -> Tuple[Optional[str], int]:
    _load_belgium_db()
    q = normalize_query_text(query or "")
    if not q:
        return None, 0
    return _best_belgium_topic_match_cached(q)


@lru_cache(maxsize=256)
def _best_belgium_topic_match_cached(q: str) -> Tuple[Optional[str], int]:
    best_topic: Optional[str] = None
    best_score = 0
    best_keyword_hits = 0

    for topic, keywords in _belgium_keyword_map.items():
        topic_score = 0
        keyword_hits = 0
        for keyword in keywords:
            kw_score = _belgium_topic_score(q, keyword)
            if kw_score > 0:
                keyword_hits += 1
            topic_score = max(topic_score, kw_score)

        # Topic name itself can also be a useful signal.
        topic_score = max(topic_score, _belgium_topic_score(q, topic))

        # Tiebreaker: when the user literally names the topic (e.g. "utilities"),
        # boost by 1 so it wins over other topics that happen to share a keyword.
        topic_text = topic.replace("_", " ")
        if topic_score > 0 and topic_text in q:
            topic_score += 1

        if topic_score > best_score or (
            topic_score == best_score and keyword_hits > best_keyword_hits
        ):
            best_topic = topic
            best_score = topic_score
            best_keyword_hits = keyword_hits

    return best_topic, best_score


# ---------------------------------------------------------------------------
# Belgium official links
# ---------------------------------------------------------------------------


def best_belgium_official_link(query: str) -> Optional[Dict[str, str]]:
    q = normalize_query_text(query or "")
    if not q:
        return None

    best_key = None
    best_score = 0
    for key, item in BELGIUM_OFFICIAL_LINKS.items():
        score = 0
        for keyword in item.get("keywords", []):
            if normalize_query_text(keyword) in q:
                score += 1
        if score > best_score:
            best_key = key
            best_score = score

    if best_key and best_score > 0:
        selected = BELGIUM_OFFICIAL_LINKS[best_key]
        return {
            "key": best_key,
            "url": str(selected.get("url", "")),
            "label": str(selected.get("label", best_key)),
        }
    return None
