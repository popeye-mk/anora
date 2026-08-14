"""Memory scoring helpers extracted from ollama_service.py (2H-A3)."""

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, NamedTuple, Optional, Set

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# FAISS score logging (E5.3)
# ---------------------------------------------------------------------------

_FAISS_SCORE_LOG_PATH = os.path.join("data", "logs", "faiss_scores.log")


def _log_faiss_score(query: str, top_score: float, action: str, cfg: Dict[str, Any]) -> None:
    """Append a FAISS score decision to faiss_scores.log if enabled."""
    if not cfg.get("faiss_score_logging_enabled", True):
        return
    try:
        os.makedirs(os.path.dirname(_FAISS_SCORE_LOG_PATH), exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        safe_query = query.replace("\n", " ").replace("|", "/")[:200]
        line = f"{ts} | {safe_query} | {top_score:.4f} | {action}\n"
        with open(_FAISS_SCORE_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        _log.debug("FAISS score log write failed", exc_info=True)


# ---------------------------------------------------------------------------
# Tiered FAISS results (E5.3)
# ---------------------------------------------------------------------------

class FaissSnippets(NamedTuple):
    """Tiered FAISS memory snippets."""
    firm: List[str]   # score >= inject_score (strong context)
    hints: List[str]  # min_score <= score < inject_score (weak hint)

try:
    from anora_services.memory_semantic import semantic_search_memory_with_persistence as _semantic_search_persistent
    from anora_services.memory_semantic import semantic_search_memory as _semantic_search_memory
    _SEMANTIC_SEARCH_AVAILABLE = True
except ImportError:
    _semantic_search_persistent = None
    _semantic_search_memory = None
    _SEMANTIC_SEARCH_AVAILABLE = False

from anora_services.query_expansion import _normalize_terms, _expand_query_terms


def _coerce_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _to_epoch_seconds(ts_value: Any) -> Optional[float]:
    """Best-effort conversion of timestamps to epoch seconds."""
    if ts_value is None:
        return None

    if isinstance(ts_value, (int, float)):
        return float(ts_value)

    text = str(ts_value).strip()
    if not text:
        return None

    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        try:
            return float(text)
        except Exception:
            return None

    iso_text = text.replace("Z", "+00:00")
    try:
        # Imported lazily to keep module dependencies minimal.
        from datetime import datetime

        dt = datetime.fromisoformat(iso_text)
        return dt.timestamp()
    except Exception:
        return None


def _score_memory_candidate(
    prompt_terms: Set[str],
    lowered_prompt: str,
    candidate: Dict[str, Any],
) -> float:
    text = candidate["text"]
    terms = _normalize_terms(text)
    key_text = str(candidate.get("key", "")).strip().lower()
    value_text = str(candidate.get("value", "")).strip().lower()
    key_terms = _normalize_terms(key_text)
    value_terms = _normalize_terms(value_text)

    overlap_all = len(prompt_terms.intersection(terms)) if prompt_terms else 0
    overlap_key = len(prompt_terms.intersection(key_terms)) if prompt_terms else 0
    overlap_value = len(prompt_terms.intersection(value_terms)) if prompt_terms else 0

    exact_key_mention = 1.0 if key_text and key_text in lowered_prompt else 0.0
    prompt_in_candidate = 1.0 if lowered_prompt and lowered_prompt in text.lower() else 0.0

    value_phrase_match = 0.0
    if value_text and len(value_text) >= 6 and value_text in lowered_prompt:
        value_phrase_match = 1.0

    match_signal = (
        overlap_all
        + overlap_key
        + overlap_value
        + int(exact_key_mention > 0)
        + int(prompt_in_candidate > 0)
        + int(value_phrase_match > 0)
    )
    if match_signal <= 0: return 0.0

    source_bonus = 0.9 if candidate.get("source") == "memory" else 0.4
    recency_bonus = 0.0
    if candidate.get("source") == "knowledge_cache":
        ts_seconds = _to_epoch_seconds(candidate.get("ts"))
        if ts_seconds:
            age_days = max(0.0, (time.time() - ts_seconds) / 86400.0)
            # Recent answers are more likely to remain relevant.
            recency_bonus = max(0.0, 0.8 - min(age_days, 30.0) * 0.02)

    return (
        overlap_all * 1.2
        + overlap_key * 3.0
        + overlap_value * 1.8
        + exact_key_mention * 2.2
        + prompt_in_candidate * 1.1
        + value_phrase_match * 1.2
        + source_bonus
        + recency_bonus
        + float(candidate.get("boost", 0.0))
    )


def _get_semantic_memory_snippets(
    prompt: str,
    memory: Dict[str, Any],
    cfg: Dict[str, Any],
    max_items: int,
) -> "FaissSnippets":
    """Return FAISS semantic search results as tiered FaissSnippets (E5.3).

    Uses ``memory_relevance_threshold`` (Step 1.5) as the primary gate:
    - score >= memory_relevance_threshold → firm context (used in answer)
    - min_score <= score < threshold      → weak hint (may be shown cautiously)
    - score < min_score                   → discarded silently

    Facts below the relevance threshold are **never** injected as firm context,
    preventing low-confidence memories from polluting answers.
    """
    _empty = FaissSnippets(firm=[], hints=[])
    if not _SEMANTIC_SEARCH_AVAILABLE or not isinstance(memory, dict) or not memory:
        return _empty
    try:
        model_name = str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2"))
        index_path = str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss"))
        if _semantic_search_persistent is not None:
            results = _semantic_search_persistent(
                memory, prompt, top_k=max_items,
                model_name=model_name, index_path=index_path, auto_save=False,
            )
        elif _semantic_search_memory is not None:
            results = _semantic_search_memory(memory, prompt, top_k=max_items, model_name=model_name)
        else:
            return _empty
        min_score = float(cfg.get("semantic_memory_min_score", 0.60))
        # Step 1.5: memory_relevance_threshold is the primary gate for firm
        # context injection.  Falls back to semantic_memory_inject_score for
        # backward compatibility.
        relevance_threshold = float(
            cfg.get("memory_relevance_threshold",
                     cfg.get("semantic_memory_inject_score", 0.75))
        )
        firm: List[str] = []
        hints: List[str] = []
        top_score = 0.0
        for hit in results:
            score = float(hit.get("score", 0.0))
            if score > top_score:
                top_score = score
            key = str(hit.get("key", "")).strip()
            value = str(hit.get("value", "")).strip()
            if not key or not value:
                continue
            snippet = f"{key}: {value}"
            if score >= relevance_threshold:
                firm.append(snippet)
            elif score >= min_score:
                hints.append(snippet)
            # else: discard — never hallucinate facts not in memory
        # Determine action for logging
        if firm:
            action = "inject"
        elif hints:
            action = "hint"
        else:
            action = "discard"
        _log_faiss_score(prompt, top_score, action, cfg)
        return FaissSnippets(
            firm=firm[:max(1, max_items)],
            hints=hints[:max(1, max_items)],
        )
    except Exception:
        return _empty


def _get_semantic_memory_top_score(
    prompt: str,
    memory: Dict[str, Any],
    cfg: Dict[str, Any],
    max_items: int = 3,
) -> float:
    """Return the highest FAISS score for *prompt* against semantic memory.

    Returns 0.0 when FAISS is unavailable or no hits are found.
    Used by the confidence gate to decide whether memory context is strong.
    """
    if not _SEMANTIC_SEARCH_AVAILABLE or not isinstance(memory, dict) or not memory:
        return 0.0
    try:
        model_name = str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2"))
        index_path = str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss"))
        if _semantic_search_persistent is not None:
            results = _semantic_search_persistent(
                memory, prompt, top_k=max_items,
                model_name=model_name, index_path=index_path, auto_save=False,
            )
        elif _semantic_search_memory is not None:
            results = _semantic_search_memory(memory, prompt, top_k=max_items, model_name=model_name)
        else:
            return 0.0
        if not results:
            return 0.0
        return max(float(hit.get("score", 0.0)) for hit in results)
    except Exception:
        return 0.0


def _extract_relevant_memory_snippets(
    prompt: str,
    memory: Any,
    knowledge_cache: Any,
    max_items: int,
) -> List[str]:
    prompt_terms = _normalize_terms(prompt)
    candidates: List[Dict[str, Any]] = []

    lowered_prompt = (prompt or "").lower()

    def add_candidate(
        text: str,
        source: str,
        boost: float = 0.0,
        key: str = "",
        value: str = "",
        ts: Any = None,
    ) -> None:
        normalized = (text or "").strip()
        if not normalized:
            return
        candidates.append(
            {
                "text": normalized,
                "source": source,
                "boost": float(boost),
                "key": key,
                "value": value,
                "ts": ts,
            }
        )

    if isinstance(memory, dict):
        for key, value in memory.items():
            value_text = _coerce_text(value)
            text = f"{key}: {value_text}".strip()
            boost = 0.0
            key_text = str(key).lower()
            if key_text in lowered_prompt:
                boost += 2.0
            if key_text in ("name", "city", "location", "interests", "interest"):
                boost += 0.4
            add_candidate(text, "memory", boost, key=str(key), value=value_text)

    if isinstance(knowledge_cache, dict):
        items = knowledge_cache.get("items", {})
        if isinstance(items, dict):
            for cache_key, payload in items.items():
                if isinstance(payload, dict):
                    answer = _coerce_text(payload.get("answer", ""))
                    ts = _coerce_text(payload.get("ts", ""))
                else:
                    answer = _coerce_text(payload)
                    ts = ""
                text = f"{cache_key}: {answer}".strip()
                boost = 0.0
                cache_key_text = str(cache_key).lower()
                if cache_key_text in lowered_prompt:
                    boost += 1.5
                if ts and ("2026" in ts or "2025" in ts):
                    boost += 0.2
                add_candidate(
                    text,
                    "knowledge_cache",
                    boost,
                    key=str(cache_key),
                    value=answer,
                    ts=ts,
                )

    # --- Score all candidates ---
    scored: List[tuple] = []
    expanded_terms = _expand_query_terms(prompt_terms)
    all_terms = prompt_terms | expanded_terms

    for candidate in candidates:
        text = candidate["text"]
        # Score against original terms
        final_score = _score_memory_candidate(prompt_terms, lowered_prompt, candidate)
        # Bonus from expanded/synonym terms (weighted lower)
        if expanded_terms:
            expansion_score = _score_memory_candidate(expanded_terms, lowered_prompt, candidate)
            final_score += expansion_score * 0.4
        if final_score > 0.6:
            scored.append((final_score, text, candidate.get("key", "")))

    scored.sort(key=lambda item: item[0], reverse=True)

    # --- Adaptive threshold: only keep scores within 60% of the best ---
    if scored:
        best_score = scored[0][0]
        min_threshold = max(0.6, best_score * 0.25)
        scored = [(s, t, k) for s, t, k in scored if s >= min_threshold]

    # --- Deduplicate overlapping doc chunks ---
    deduped: List[str] = []
    seen: Set[str] = set()
    seen_doc_parts: Set[str] = set()

    for _, text, key in scored:
        text_lower = text.lower()
        if text_lower in seen:
            continue

        # For doc chunks, avoid near-duplicate parts (e.g. part3 and part4 overlap)
        if key.startswith("doc:") and ":part" in key:
            base, _, part_str = key.rpartition(":part")
            try:
                part_num = int(re.sub(r"[^0-9]", "", part_str))
            except (ValueError, TypeError):
                part_num = -1
            doc_id = f"{base}:{part_num}"
            if doc_id in seen_doc_parts:
                continue
            seen_doc_parts.add(doc_id)
            # Also mark adjacent parts as "covered" to avoid overlap
            seen_doc_parts.add(f"{base}:{part_num - 1}")
            seen_doc_parts.add(f"{base}:{part_num + 1}")

        seen.add(text_lower)
        deduped.append(text)
        if len(deduped) >= max(1, max_items):
            break

    # --- Pull in adjacent doc chunks for top hits (context stitching) ---
    if isinstance(memory, dict) and deduped:
        adjacent_snippets: List[str] = []
        for _, text, key in scored[:3]:  # Only for top-3 hits
            if key.startswith("doc:") and ":part" in key:
                base, _, part_str = key.rpartition(":part")
                try:
                    part_num = int(re.sub(r"[^0-9]", "", part_str))
                except (ValueError, TypeError):
                    continue
                # Try next adjacent chunk for more context
                for adj in (part_num - 1, part_num + 1):
                    adj_key = f"{base}:part{adj}"
                    if adj_key in memory and adj_key.lower() not in seen:
                        adj_text = f"{adj_key}: {_coerce_text(memory[adj_key])}"
                        adjacent_snippets.append(adj_text)
                        seen.add(adj_key.lower())
        # Append adjacent chunks (they fill remaining slots)
        for adj in adjacent_snippets:
            if len(deduped) >= max(1, max_items):
                break
            deduped.append(adj)

    return deduped
