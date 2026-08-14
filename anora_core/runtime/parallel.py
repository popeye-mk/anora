"""
Parallel Intent Classification & Web Prefetch
==============================================

Extracted from dispatcher.py (G5.5).

Runs LLM intent classification and speculative web prefetch concurrently
when the query looks like a question, falling back to sequential
classification otherwise.
"""

import concurrent.futures
from typing import Any, Callable, Dict, Optional, Tuple


def classify_and_prefetch(
    text: str,
    CFG: Any,
    classify_fn: Callable[..., Optional[Dict[str, Any]]],
    web_fn: Callable[[str, str], Tuple[Optional[str], Optional[str]]],
    response_language: str,
    is_likely_question: bool,
    audit_fn: Optional[Callable] = None,
    skill_catalog: Optional[Any] = None,
) -> Tuple[Dict[str, Any], Optional[Tuple[Optional[str], Optional[str]]]]:
    """Run LLM intent classification (and optionally web prefetch) in parallel.

    Parameters
    ----------
    text : str
        Raw user input (after pronoun/follow-up resolution).
    CFG : Any
        Configuration dict/object forwarded to the classifier.
    classify_fn : callable
        ``(text, CFG, audit_fn, *, skill_catalog) -> dict | None``
    web_fn : callable
        ``(text, response_language) -> (snippet, url) | None``
    response_language : str
        ISO language code for the web search.
    is_likely_question : bool
        When *True*, web prefetch runs in parallel with classification.
        When *False*, only classification runs (no web prefetch).
    audit_fn : callable, optional
        Audit callback forwarded to the classifier.
    skill_catalog : optional
        Skill catalog forwarded to the classifier.

    Returns
    -------
    (llm_intent, prefetched_web)
        *llm_intent*: classification dict (never ``None``; empty dict on error).
        *prefetched_web*: ``(snippet, url)`` tuple when prefetch ran, else ``None``.
    """
    llm_intent: Dict[str, Any] = {}
    prefetch_web: Optional[Tuple[Optional[str], Optional[str]]] = None

    if is_likely_question and classify_fn is not None:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="anora-par",
        ) as executor:
            intent_fut = executor.submit(
                classify_fn, text, CFG, audit_fn, skill_catalog=skill_catalog,
            )
            web_fut = executor.submit(web_fn, text, response_language)
            try:
                llm_intent = intent_fut.result() or {}
            except Exception:
                llm_intent = {}
            try:
                prefetch_web = web_fut.result()
            except Exception:
                prefetch_web = None
    elif classify_fn is not None:
        try:
            llm_intent = classify_fn(text, CFG, audit_fn, skill_catalog=skill_catalog) or {}
        except Exception:
            llm_intent = {}

    return llm_intent, prefetch_web
