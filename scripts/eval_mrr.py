"""E5c.3 — Mean Reciprocal Rank (MRR) for FAISS retrieval evaluation.

Computes MRR overall and per-language, logging per-query rank details
to ``data/eval/mrr_detail.json``.
"""
from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

import numpy as np

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Embedding helpers (shared patterns with eval_ragas.py)
# ---------------------------------------------------------------------------
_DEFAULT_EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
_COSINE_THRESHOLD = 0.8

try:
    from sentence_transformers import SentenceTransformer as _SentenceTransformer
    _ST_AVAILABLE = True
except Exception:  # pragma: no cover
    _SentenceTransformer = None
    _ST_AVAILABLE = False

_embed_cache: Dict[str, Any] = {}


def _get_embed_model(model_name: str = _DEFAULT_EMBED_MODEL):
    """Return a cached SentenceTransformer instance, or *None*."""
    if not _ST_AVAILABLE or _SentenceTransformer is None:
        return None
    if model_name not in _embed_cache:
        try:
            _embed_cache[model_name] = _SentenceTransformer(model_name)
        except Exception:  # pragma: no cover
            _embed_cache[model_name] = None
    return _embed_cache.get(model_name)


def _embed_text(text: str, model_name: str = _DEFAULT_EMBED_MODEL) -> Optional[np.ndarray]:
    """Encode *text* to a unit-normalised embedding vector."""
    model = _get_embed_model(model_name)
    if model is None:
        return None
    vec = model.encode(text, convert_to_numpy=True).astype("float32")
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


def _cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two unit-normalised vectors."""
    return float(np.dot(a, b))


# ---------------------------------------------------------------------------
#  Core MRR computation
# ---------------------------------------------------------------------------

def _find_rank(
    ground_truth_context: str,
    results: List[Dict[str, Any]],
    *,
    cosine_threshold: float = _COSINE_THRESHOLD,
) -> int:
    """Return 1-based rank of *ground_truth_context* in *results*, or 0.

    Each result dict is expected to have a ``"value"`` key (the text of the
    retrieved document).  A match is found when cosine similarity between
    the ground-truth embedding and the result embedding exceeds
    *cosine_threshold*.
    """
    gt_vec = _embed_text(ground_truth_context)
    if gt_vec is None:
        # Fallback: exact substring match
        for rank, res in enumerate(results, start=1):
            val = res.get("value", "")
            if ground_truth_context in val or val in ground_truth_context:
                return rank
        return 0

    for rank, res in enumerate(results, start=1):
        val = res.get("value", "")
        if not val:
            continue
        res_vec = _embed_text(val)
        if res_vec is None:
            continue
        if _cosine_sim(gt_vec, res_vec) > cosine_threshold:
            return rank
    return 0


def compute_mrr(
    eval_cases: List[Dict[str, Any]],
    search_fn: Callable[[str], List[Dict[str, Any]]],
    *,
    cosine_threshold: float = _COSINE_THRESHOLD,
    detail_path: Optional[str] = None,
) -> float:
    """Compute Mean Reciprocal Rank across *eval_cases*.

    Parameters
    ----------
    eval_cases:
        List of dicts with at least ``query`` and ``ground_truth_context``.
        Cases without ``ground_truth_context`` are skipped.
    search_fn:
        ``search_fn(query)`` → ranked list of result dicts (each with
        a ``"value"`` key).
    cosine_threshold:
        Minimum cosine similarity to consider a result a match.
    detail_path:
        If given, per-query rank detail is written here as JSON.

    Returns
    -------
    float
        MRR score (0.0–1.0).  Returns 0.0 if no eval cases qualify.
    """
    details: List[Dict[str, Any]] = []
    reciprocal_ranks: List[float] = []

    for case in eval_cases:
        gt_ctx = case.get("ground_truth_context", "")
        if not gt_ctx:
            continue

        query = case.get("query", "")
        results = search_fn(query)
        rank = _find_rank(gt_ctx, results, cosine_threshold=cosine_threshold)
        rr = (1.0 / rank) if rank > 0 else 0.0
        reciprocal_ranks.append(rr)
        details.append({
            "id": case.get("id", ""),
            "query": query,
            "language": case.get("language", ""),
            "rank": rank,
            "reciprocal_rank": rr,
        })

    if detail_path:
        _write_detail(detail_path, details)

    if not reciprocal_ranks:
        return 0.0
    return float(np.mean(reciprocal_ranks))


def compute_mrr_by_language(
    eval_cases: List[Dict[str, Any]],
    search_fn: Callable[[str], List[Dict[str, Any]]],
    *,
    cosine_threshold: float = _COSINE_THRESHOLD,
    detail_path: Optional[str] = None,
) -> Dict[str, float]:
    """Compute MRR grouped by language.

    Returns a dict like ``{"en": 0.85, "nl": 0.78, "fr": 0.80}``.
    Languages with no qualifying cases are omitted.
    """
    by_lang: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for case in eval_cases:
        lang = case.get("language", "unknown")
        by_lang[lang].append(case)

    all_details: List[Dict[str, Any]] = []
    result: Dict[str, float] = {}

    for lang, cases in sorted(by_lang.items()):
        lang_details: List[Dict[str, Any]] = []
        rrs: List[float] = []
        for case in cases:
            gt_ctx = case.get("ground_truth_context", "")
            if not gt_ctx:
                continue
            query = case.get("query", "")
            results = search_fn(query)
            rank = _find_rank(gt_ctx, results, cosine_threshold=cosine_threshold)
            rr = (1.0 / rank) if rank > 0 else 0.0
            rrs.append(rr)
            lang_details.append({
                "id": case.get("id", ""),
                "query": query,
                "language": lang,
                "rank": rank,
                "reciprocal_rank": rr,
            })
        all_details.extend(lang_details)
        if rrs:
            result[lang] = float(np.mean(rrs))

    if detail_path:
        _write_detail(detail_path, all_details)

    return result


# ---------------------------------------------------------------------------
#  Detail logging
# ---------------------------------------------------------------------------

def _write_detail(path: str, details: List[Dict[str, Any]]) -> None:
    """Write per-query rank details to *path* as JSON."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(details, fh, indent=2, ensure_ascii=False)
    _log.info("MRR detail written to %s (%d entries)", path, len(details))
