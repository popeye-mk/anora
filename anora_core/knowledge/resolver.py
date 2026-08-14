"""
Anora Knowledge Query Module
=============================

Knowledge cache wrappers, Belgium KB quick answers, online fallback,
query variant building, web-context gathering, and multi-source fusion.

Public API:
- build_query_variants(question)
- knowledge_cache_load(cfg)
- knowledge_cache_get(query, language, cfg, ...)
- knowledge_cache_set(query, answer, language, cfg, ...)
- knowledge_cache_count(cfg)
- belgium_quick_answer(query, cfg, ...)
- should_try_online_fallback_for_unknown(text, cfg)
- best_belgium_official_link(query)
- online_quick_answer(question, cfg, ...)
- gather_question_web_context(text, response_language, cfg, ...)
- fuse_sources(web_ctx, memory_ctx, kb_ctx, query) -> FusedContext
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from anora_core.knowledge.cache import (
    knowledge_cache_load as _kc_load,
    knowledge_cache_get as _kc_get,
    knowledge_cache_set as _kc_set,
    knowledge_cache_count as _kc_count,
    query_knowledge_db as _query_knowledge_db,
)
from anora_core.knowledge.belgium_scoring import _belgium_scoring_tokens
from anora_core.knowledge.query import (
    TECH_TERM_EXPANSIONS,
    looks_like_question,
    normalize_query_text,
    tokenize_query_text,
    extract_subject_from_prompt,
)
from anora_core.knowledge.belgium_kb import (
    BELGIUM_CONTEXT_TOKENS,
    BELGIUM_OFFICIAL_LINKS,
    get_belgium_kb_content,
)
from anora_core.workflow.notes import summarize_text_basic
from anora_core.knowledge.web import (
    _is_eval_mode,
    wiki_summary_for_language,
    web_search,
    scrape_page_text,
    gather_web_context,
)
from languages.response_translations import localize_response_message


COMMAND_LIKE_PREFIXES = (
    "open ", "launch ", "start ", "run ", "play ", "set ", "change ", "switch ", "turn ",
    "stop ", "enable ", "disable ", "create ", "delete ", "remove ", "remember ", "forget ",
    "note ", "task ", "remind ", "timer ",
)


def build_query_variants(question: str) -> List[str]:
    base = normalize_query_text(question)
    if not base:
        return []

    variants: List[str] = [base]
    subject = extract_subject_from_prompt(base)
    if subject and subject != base:
        variants.append(subject)
        variants.append(f"what is {subject}")

    if subject in TECH_TERM_EXPANSIONS:
        expanded = TECH_TERM_EXPANSIONS[subject]
        variants.append(expanded)
        variants.append(f"what is {expanded}")

    # Common STT miss for short acronyms: "dn" -> "dns".
    if subject.isalpha() and len(subject) == 2:
        plural_guess = subject + "s"
        variants.append(plural_guess)
        variants.append(f"what is {plural_guess}")

    if subject.isalpha() and 2 <= len(subject) <= 6:
        variants.append(f"{subject} acronym")

    deduped: List[str] = []
    seen = set()
    for item in variants:
        key = normalize_query_text(item)
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(item.strip())
    return deduped


def knowledge_cache_load(cfg: dict) -> dict:
    return _kc_load(cfg)


def knowledge_cache_get(
    query: str,
    resolve_language_name_fn: Callable,
    current_response_language_fn: Callable,
    cfg: dict,
    language_name: Optional[str] = None,
) -> Optional[str]:
    lang = resolve_language_name_fn(language_name or current_response_language_fn()) or "english"
    return _kc_get(query, lang, cfg)


def knowledge_cache_set(
    query: str,
    answer: str,
    resolve_language_name_fn: Callable,
    current_response_language_fn: Callable,
    cfg: dict,
    language_name: Optional[str] = None,
) -> None:
    lang = resolve_language_name_fn(language_name or current_response_language_fn()) or "english"
    _kc_set(query, answer, lang, cfg)


def knowledge_cache_count(cfg: dict) -> int:
    return _kc_count(cfg)


def belgium_quick_answer(
    query: str,
    resolve_language_name_fn: Callable,
    current_response_language_fn: Callable,
    translate_text_fn: Callable,
    language_name: Optional[str] = None,
) -> Optional[str]:
    """Return a localized answer from BELGIUM_KB or knowledge_base.db if the query matches a Belgian topic."""
    from anora_core.knowledge.belgium_scoring import best_belgium_topic_match

    response_language = resolve_language_name_fn(language_name or current_response_language_fn()) or "english"
    topic, score = best_belgium_topic_match(query)
    q_tokens = set(_belgium_scoring_tokens(query or ""))
    has_belgium_context = bool(q_tokens.intersection(BELGIUM_CONTEXT_TOKENS))
    if topic and (score >= 10 or (has_belgium_context and score >= 8)):
        answer = get_belgium_kb_content(topic, response_language)
        if answer:
            return answer
    # Fallback: query the SQLite knowledge DB for richer / additional topics.
    db_answer = _query_knowledge_db(query)
    if db_answer:
        if response_language == "english":
            return db_answer
        return translate_text_fn(db_answer, response_language, source_language="english") or db_answer
    return None


def should_try_online_fallback_for_unknown(text: str, cfg: dict) -> bool:
    if not cfg.get("internet_fallback_enabled", True):
        return False

    cleaned = normalize_query_text(text)
    if not cleaned:
        return False

    if looks_like_question(cleaned):
        return True

    if any(cleaned.startswith(prefix) for prefix in COMMAND_LIKE_PREFIXES):
        return False

    token_count = len(tokenize_query_text(cleaned))
    min_tokens = int(cfg.get("internet_fallback_min_tokens_unknown", 2))
    return token_count >= max(2, min_tokens)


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


def online_quick_answer(
    question: str,
    cfg: dict,
    resolve_language_name_fn: Callable,
    current_response_language_fn: Callable,
    translate_text_fn: Callable,
    request_with_retry_fn: Callable,
    knowledge_cache_get_fn: Callable,
    knowledge_cache_set_fn: Callable,
    belgium_quick_answer_fn: Callable,
    language_name: Optional[str] = None,
) -> Optional[str]:
    if _is_eval_mode():
        return None

    q = (question or "").strip()
    if not q:
        return None

    response_language = resolve_language_name_fn(language_name or current_response_language_fn()) or "english"

    cached = knowledge_cache_get_fn(q, response_language)
    if cached:
        return cached

    # Only check Belgium KB if query mentions Belgium context
    q_tokens = set(_belgium_scoring_tokens(q or ""))
    if q_tokens.intersection(BELGIUM_CONTEXT_TOKENS):
        belgium_ans = belgium_quick_answer_fn(q, response_language)
    else:
        belgium_ans = None

    if belgium_ans:
        knowledge_cache_set_fn(q, belgium_ans, response_language)
        return belgium_ans

    variants = build_query_variants(q)
    if not variants:
        return None

    max_variants = int(cfg.get("online_variant_limit", 4))
    variants = variants[: max(1, max_variants)]

    for variant in variants:
        try:
            api = (
                "https://api.duckduckgo.com/?q="
                + requests.utils.quote(variant)
                + "&format=json&no_html=1&no_redirect=1"
            )
            timeout_s = float(cfg.get("online_lookup_timeout_seconds", 2.5))
            resp = request_with_retry_fn(api, max_retries=1, timeout=timeout_s, headers={"User-Agent": "Anora/1.0"})
            if resp:
                data = resp.json()
                for key in ("Answer", "AbstractText", "Definition"):
                    value = (data.get(key) or "").strip()
                    if value:
                        final = summarize_text_basic(value, 360)
                        final = localize_response_message(final, response_language)
                        knowledge_cache_set_fn(q, final, response_language)
                        return final

                related = data.get("RelatedTopics") or []
                for item in related:
                    if isinstance(item, dict) and item.get("Text"):
                        final = summarize_text_basic(str(item["Text"]), 360)
                        final = localize_response_message(final, response_language)
                        knowledge_cache_set_fn(q, final, response_language)
                        return final
                    if isinstance(item, dict) and isinstance(item.get("Topics"), list):
                        for sub_item in item["Topics"]:
                            if isinstance(sub_item, dict) and sub_item.get("Text"):
                                final = summarize_text_basic(str(sub_item["Text"]), 360)
                                final = localize_response_message(final, response_language)
                                knowledge_cache_set_fn(q, final, response_language)
                                return final
        except Exception:
            continue

    for variant in variants:
        summary = wiki_summary_for_language(variant, response_language)
        if summary:
            knowledge_cache_set_fn(q, summary, response_language)
            return summary

    # --- Real web search fallback (richer than Instant Answer API) ---
    try:
        search_results = web_search(q, max_results=3)
        for result in search_results:
            snippet = (result.get("body") or "").strip()
            if snippet and len(snippet) >= 40:
                final = summarize_text_basic(snippet, 360)
                final = localize_response_message(final, response_language)
                knowledge_cache_set_fn(q, final, response_language)
                return final

        for result in search_results[:2]:
            href = (result.get("href") or "").strip()
            if href:
                page_text = scrape_page_text(href, max_chars=2000)
                if page_text and len(page_text) >= 80:
                    final = summarize_text_basic(page_text, 500)
                    final = localize_response_message(final, response_language)
                    knowledge_cache_set_fn(q, final, response_language)
                    return final
    except Exception:
        pass

    return None


def gather_question_web_context(
    text: str,
    response_language: str,
    cfg: dict,
    online_quick_answer_fn: Callable,
    memory_semantic_search_fn: Callable,
) -> Tuple[Optional[str], Optional[str]]:
    """Run online_quick_answer + gather_web_context for a question query.

    Designed to be submitted to a thread pool and run concurrently with
    intent classification.  Returns ``(online_answer, web_ctx)``.
    """
    online_answer: Optional[str] = None
    web_ctx: Optional[str] = None
    try:
        online_answer = online_quick_answer_fn(text, response_language)
    except Exception:
        pass
    if cfg.get("local_llm_enabled", False):
        _ddg_long_enough = bool(online_answer and len(online_answer) >= 100)
        _mem_confident = False
        if not _ddg_long_enough:
            try:
                _mem_hits = memory_semantic_search_fn(text, top_k=1)
                _mem_confident = bool(
                    _mem_hits and float(_mem_hits[0].get("score", 0.0)) >= 0.80
                )
            except Exception:
                pass
        if not (_ddg_long_enough or _mem_confident):
            try:
                web_ctx = gather_web_context(text, max_results=2, scrape=True)
            except Exception:
                pass
    elif not online_answer:
        try:
            web_ctx = gather_web_context(text, max_results=2, scrape=True)
        except Exception:
            pass
    return online_answer, web_ctx


# ---------------------------------------------------------------------------
# Multi-source fusion  (Milestone 3B.2)
# ---------------------------------------------------------------------------

@dataclass
class FusedContext:
    """Result of fusing web, memory, and KB sources for a single query."""

    merged_text: str
    """Unified context string ready to inject into an LLM prompt."""

    ranked_snippets: List[Dict[str, Any]] = field(default_factory=list)
    """Individual snippets ranked by relevance, each with *source*, *text*, *score*."""

    source_count: int = 0
    """Number of non-empty sources that contributed."""

    conflict_notes: List[str] = field(default_factory=list)
    """Human-readable notes about contradictions detected between sources."""


# ---- internal helpers ----------------------------------------------------

_FILLER_RE = re.compile(
    r"^(no results?|no match|none|n/a|not found|nothing|unknown|"
    r"i don't know|sorry|i couldn't find|no information)\.?$",
    re.IGNORECASE,
)


def _is_useful(text: Optional[str], *, min_len: int = 10) -> bool:
    """Return *True* if *text* carries meaningful content."""
    if not text or not text.strip():
        return False
    stripped = text.strip()
    if len(stripped) < min_len:
        return False
    return not _FILLER_RE.match(stripped)


def _text_to_tokens(text: str) -> set:
    """Very cheap lowercase word-set for overlap / conflict detection."""
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _relevance_score(text: str, query_tokens: set) -> float:
    """Simple term-overlap relevance in [0.0, 1.0]."""
    if not text or not query_tokens:
        return 0.0
    text_tokens = _text_to_tokens(text)
    if not text_tokens:
        return 0.0
    overlap = query_tokens & text_tokens
    return len(overlap) / len(query_tokens)


def _detect_conflicts(snippets: List[Dict[str, Any]]) -> List[str]:
    """Detect surface-level contradictions between snippets.

    Uses simple negation-pattern heuristics (not a full NLI model).
    """
    notes: List[str] = []
    texts = [s["text"] for s in snippets if s.get("text")]
    if len(texts) < 2:
        return notes

    negation_re = re.compile(
        r"\b(not|no|never|cannot|isn't|aren't|wasn't|weren't|doesn't|don't|didn't"
        r"|won't|wouldn't|shouldn't|couldn't|hasn't|haven't|hadn't|nor|neither)\b",
        re.IGNORECASE,
    )

    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            tokens_i = _text_to_tokens(texts[i])
            tokens_j = _text_to_tokens(texts[j])
            overlap = tokens_i & tokens_j
            if len(overlap) < 3:
                continue  # not about the same topic — skip
            neg_i = bool(negation_re.search(texts[i]))
            neg_j = bool(negation_re.search(texts[j]))
            if neg_i != neg_j:
                src_i = snippets[i].get("source", "?")
                src_j = snippets[j].get("source", "?")
                notes.append(
                    f"Possible conflict between {src_i} and {src_j}: "
                    f"one affirms while the other negates (shared terms: "
                    f"{', '.join(sorted(overlap)[:5])})"
                )
    return notes


# Source trust weights — KB is curated, memory is user-verified, web is noisy.


# ---------------------------------------------------------------------------
# Document Q&A — re-exported from dedicated module for convenience
# ---------------------------------------------------------------------------
from anora_core.knowledge.document_qa import answer_from_document  # noqa: E402,F401
_SOURCE_WEIGHTS: Dict[str, float] = {
    "kb": 1.0,
    "memory": 0.85,
    "web": 0.6,
}


def fuse_sources(
    web_ctx: Optional[str],
    memory_ctx: Optional[str],
    kb_ctx: Optional[str],
    query: str,
) -> FusedContext:
    """Rank, de-duplicate, and merge partial answers from multiple sources.

    Parameters
    ----------
    web_ctx:
        Raw web-search context (may be ``None``).
    memory_ctx:
        Relevant memory snippets (may be ``None``).
    kb_ctx:
        Knowledge-base (Belgium KB / SQLite) snippets (may be ``None``).
    query:
        The original user question (used for relevance ranking).

    Returns
    -------
    FusedContext
        Ranked, conflict-annotated, unified context block.
    """
    raw_sources: List[Tuple[str, str]] = []  # (source_label, text)
    if _is_useful(kb_ctx):
        raw_sources.append(("kb", kb_ctx.strip()))  # type: ignore[union-attr]
    if _is_useful(memory_ctx):
        raw_sources.append(("memory", memory_ctx.strip()))  # type: ignore[union-attr]
    if _is_useful(web_ctx):
        raw_sources.append(("web", web_ctx.strip()))  # type: ignore[union-attr]

    if not raw_sources:
        return FusedContext(merged_text="", source_count=0)

    query_tokens = _text_to_tokens(query)

    # Build scored snippets
    snippets: List[Dict[str, Any]] = []
    seen_tokens: set = set()
    for label, text in raw_sources:
        # Split multi-paragraph contexts into individual paragraphs
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        if not paragraphs:
            paragraphs = [text]
        for para in paragraphs:
            if not _is_useful(para, min_len=8):
                continue
            para_tokens = frozenset(_text_to_tokens(para))
            # De-duplicate near-identical paragraphs
            if any(len(para_tokens & existing) / max(len(para_tokens), 1) > 0.85
                   for existing in seen_tokens):
                continue
            seen_tokens.add(para_tokens)
            rel = _relevance_score(para, query_tokens)
            weight = _SOURCE_WEIGHTS.get(label, 0.5)
            snippets.append({
                "source": label,
                "text": para,
                "score": round(rel * weight, 4),
            })

    # Rank by composite score descending
    snippets.sort(key=lambda s: s["score"], reverse=True)

    # Detect contradictions
    conflict_notes = _detect_conflicts(snippets)

    # Build merged text — most-relevant first, labelled by source
    parts: List[str] = []
    for snip in snippets:
        parts.append(f"[{snip['source'].upper()}] {snip['text']}")
    merged = "\n\n".join(parts)

    return FusedContext(
        merged_text=merged,
        ranked_snippets=snippets,
        source_count=len({s["source"] for s in snippets}),
        conflict_notes=conflict_notes,
    )
