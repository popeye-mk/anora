"""
Memory Relevance Scoring (Step 1.5)
====================================

Filters memory facts retrieved via FAISS semantic search by cosine similarity.

Behaviour controlled by ``memory_relevance_threshold`` in anora_config.json:

* score >= threshold  → fact is **relevant** and used to enrich the answer
* score <  threshold  → fact is **irrelevant** and silently ignored
* no match at all     → answer proceeds without memory context (no hallucination)
* multiple matches    → only facts at or above threshold are kept, sorted by score

The relevance score is **internal** — never shown to the user.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

# Default threshold when config key is missing.
_DEFAULT_RELEVANCE_THRESHOLD = 0.7


def get_relevance_threshold(cfg: Dict[str, Any]) -> float:
    """Return the memory relevance threshold from config, with safe fallback."""
    try:
        val = float(cfg.get("memory_relevance_threshold", _DEFAULT_RELEVANCE_THRESHOLD))
        return max(0.0, min(1.0, val))
    except (TypeError, ValueError):
        return _DEFAULT_RELEVANCE_THRESHOLD


def filter_by_relevance(
    results: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    *,
    threshold_override: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Filter and sort memory search results by relevance score.

    Parameters
    ----------
    results : list[dict]
        Raw results from ``memory_semantic_search`` — each dict must have
        at least ``"key"``, ``"value"``, and ``"score"`` fields.
    cfg : dict
        Anora configuration dict (must contain ``memory_relevance_threshold``).
    threshold_override : float | None
        If provided, overrides the config threshold (useful for testing).

    Returns
    -------
    list[dict]
        Only results with ``score >= threshold``, sorted descending by score.
        Empty list when no result meets the threshold.
    """
    threshold = threshold_override if threshold_override is not None else get_relevance_threshold(cfg)

    relevant: List[Dict[str, Any]] = []
    for item in results:
        score = float(item.get("score", 0.0))
        if score >= threshold:
            relevant.append(item)
        else:
            _log.debug(
                "Memory fact ignored (score %.3f < threshold %.3f): %s",
                score, threshold, item.get("key", "?"),
            )

    # Sort by score descending — highest relevance first.
    relevant.sort(key=lambda r: float(r.get("score", 0.0)), reverse=True)
    return relevant


def extract_relevant_facts(
    results: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    *,
    max_facts: int = 5,
    threshold_override: Optional[float] = None,
) -> List[str]:
    """Return formatted fact strings for only the relevant memory results.

    This is the primary entry point used by the answer enrichment pipeline.
    Returns at most *max_facts* formatted as ``"key: value"`` strings.

    If no results meet the threshold, returns an empty list — the caller
    must **not** hallucinate or invent facts.
    """
    filtered = filter_by_relevance(
        results, cfg, threshold_override=threshold_override,
    )
    facts: List[str] = []
    for item in filtered[:max(1, max_facts)]:
        key = str(item.get("key", "")).strip()
        value = str(item.get("value", "")).strip()
        if key and value:
            facts.append(f"{key}: {value}")
    return facts


def score_and_decide(
    results: List[Dict[str, Any]],
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """Analyse memory results and return a decision summary.

    Returns a dict with:
    - ``"relevant_facts"``  : list of fact strings above threshold
    - ``"ignored_count"``   : number of facts below threshold
    - ``"top_score"``       : highest score among all results (0.0 if empty)
    - ``"has_context"``     : bool — True if at least one relevant fact exists
    - ``"threshold"``       : the threshold value used
    """
    threshold = get_relevance_threshold(cfg)
    filtered = filter_by_relevance(results, cfg)
    facts = extract_relevant_facts(results, cfg)

    top_score = 0.0
    if results:
        top_score = max(float(r.get("score", 0.0)) for r in results)

    return {
        "relevant_facts": facts,
        "ignored_count": len(results) - len(filtered),
        "top_score": top_score,
        "has_context": len(facts) > 0,
        "threshold": threshold,
    }
