"""Intent classification for Anora — LLM-based and regex fallback.

Extracted from ``ollama_service.py`` (2H-A4).
"""

import json
import logging
import re
import threading as _threading
from typing import Any, Callable, Dict, List, Optional

import requests

from anora_core.resilience import ollama_breaker
from anora_core.prompts import (
    INTENT_CLASSIFIER_SYSTEM as _INTENT_CLASSIFIER_SYSTEM,
    INTENT_CLASSIFIER_SYSTEM_WITH_SKILLS as _INTENT_CLASSIFIER_SYSTEM_WITH_SKILLS,
    INTENT_INSTRUCTIONS as _INTENT_INSTRUCTIONS,
)

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Query intent classification
# ---------------------------------------------------------------------------

_INTENT_PROCEDURAL = "procedural"
_INTENT_DEFINITION = "definition"
_INTENT_COMPARISON = "comparison"
_INTENT_TROUBLESHOOT = "troubleshoot"
_INTENT_SEARCH = "search"
_INTENT_PERSONAL = "personal"
_INTENT_EXPLANATION = "explanation"
_INTENT_GENERAL = "general"

# --- LLM-based intent classification (primary) ----------------------------

# High-level routing intents -- determines *how* the system handles the query.
ROUTING_INTENT_COMMAND = "command"
ROUTING_INTENT_QUESTION = "question"
ROUTING_INTENT_LEARNING = "learning"
ROUTING_INTENT_CHITCHAT = "chitchat"

_VALID_ROUTING_INTENTS = frozenset({
    ROUTING_INTENT_COMMAND,
    ROUTING_INTENT_QUESTION,
    ROUTING_INTENT_LEARNING,
    ROUTING_INTENT_CHITCHAT,
})

# Knowledge sub-intents -- determines *how* the LLM should answer.
_VALID_KNOWLEDGE_INTENTS = frozenset({
    _INTENT_PROCEDURAL,
    _INTENT_DEFINITION,
    _INTENT_COMPARISON,
    _INTENT_TROUBLESHOOT,
    _INTENT_SEARCH,
    _INTENT_PERSONAL,
    _INTENT_EXPLANATION,
    _INTENT_GENERAL,
})

# Thread-safe cache to avoid duplicate LLM calls within the same query lifecycle
_intent_cache_lock = _threading.Lock()
_intent_cache: Dict[str, Dict[str, Any]] = {}
_INTENT_CACHE_MAX = 128


# ---------------------------------------------------------------------------
# JSON helper
# ---------------------------------------------------------------------------

def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None

    # Accept fenced JSON and plain JSON equally.
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"```$", "", text).strip()

    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Legacy regex patterns (kept as fast fallback)
# ---------------------------------------------------------------------------

_INTENT_PATTERNS: List[tuple] = [
    # Procedural / how-to
    (re.compile(r"^(how do|how can|how to|how should|help me|walk me through|steps to|guide me|show me how)", re.I), _INTENT_PROCEDURAL),
    (re.compile(r"\b(configure|install|setup|set up|create|enable|disable|activate|deploy|build|implement)\b", re.I), _INTENT_PROCEDURAL),
    (re.compile(r"^(hoe|hoe kan|hoe moet|stappen|uitleg hoe)\b", re.I), _INTENT_PROCEDURAL),  # Dutch
    (re.compile(r"^(comment|comment faire|comment configurer|etapes pour)\b", re.I), _INTENT_PROCEDURAL),  # French
    # Personal / about user (check BEFORE definition so "what is my name" → personal)
    (re.compile(r"\b(my name|my age|my job|my city|about me|who am i|mijn naam|mijn leeftijd|mon nom)\b", re.I), _INTENT_PERSONAL),
    # Definition / what-is
    (re.compile(r"^(what is|what are|what does|define|meaning of|wat is|wat zijn|wat betekent|qu'est-ce que|c'est quoi)", re.I), _INTENT_DEFINITION),
    # Comparison
    (re.compile(r"\b(compare|comparison|difference between|vs\.?|versus|differ|unlike|verschil tussen|vergelijk)\b", re.I), _INTENT_COMPARISON),
    # Troubleshooting
    (re.compile(r"\b(error|fix|broken|not working|issue|problem|failed|crash|debug|troubleshoot|fout|werkt niet|probleem|kapot)\b", re.I), _INTENT_TROUBLESHOOT),
    # Search / find
    (re.compile(r"^(find|search|locate|where is|look up|zoek|waar is|vind|cherche|trouve)", re.I), _INTENT_SEARCH),
    # Explanation / why
    (re.compile(r"^(why|explain|reason for|what causes|waarom|verklaar|pourquoi|expliquer)", re.I), _INTENT_EXPLANATION),
]

# How many snippets to pull per intent (some need more context)
_INTENT_SNIPPET_MULTIPLIER: Dict[str, float] = {
    _INTENT_PROCEDURAL: 1.5,    # step-by-step needs more context
    _INTENT_DEFINITION: 0.75,   # definitions need less
    _INTENT_COMPARISON: 1.5,    # comparisons need both sides
    _INTENT_TROUBLESHOOT: 1.25, # troubleshooting needs decent context
    _INTENT_SEARCH: 0.75,       # search = direct hit
    _INTENT_PERSONAL: 0.5,      # personal = very few snippets
    _INTENT_EXPLANATION: 1.5,   # explanations need depth
    _INTENT_GENERAL: 1.0,
}

# Intent-aware temperature: factual intents stay low, conversational/general get warmer
_INTENT_TEMPERATURE: Dict[str, float] = {
    _INTENT_PROCEDURAL: 0.3,
    _INTENT_DEFINITION: 0.3,
    _INTENT_COMPARISON: 0.4,
    _INTENT_TROUBLESHOOT: 0.3,
    _INTENT_SEARCH: 0.3,
    _INTENT_PERSONAL: 0.6,
    _INTENT_EXPLANATION: 0.5,
    _INTENT_GENERAL: 0.6,
}

# ---------------------------------------------------------------------------
# Temperature routing by query type (E5.2)
# ---------------------------------------------------------------------------
# Three tiers: factual (low), conversational (default), creative (high).
# Config keys: llm_temperature_factual, llm_temperature_conversational,
#              llm_temperature_creative

_FACTUAL_INTENTS: frozenset = frozenset({
    _INTENT_PROCEDURAL,
    _INTENT_DEFINITION,
    _INTENT_TROUBLESHOOT,
    _INTENT_SEARCH,
})

_CREATIVE_INTENTS: frozenset = frozenset({
    "creative",
})

# Routing-level intents that map to a tier
_FACTUAL_ROUTING: frozenset = frozenset({
    ROUTING_INTENT_QUESTION,
    ROUTING_INTENT_LEARNING,
})

_CREATIVE_ROUTING: frozenset = frozenset()  # no routing intents are inherently creative


def get_temperature_for_intent(
    sub_intent: Optional[str],
    routing_intent: Optional[str],
    cfg: Dict[str, Any],
) -> float:
    """Return the appropriate LLM temperature for a query.

    Uses three config-driven tiers:
    - ``llm_temperature_factual``        (default 0.1)
    - ``llm_temperature_conversational`` (default 0.4)
    - ``llm_temperature_creative``       (default 0.7)

    Mapping logic (sub_intent takes priority):
    - factual: knowledge, info, weather, time, status queries
      → procedural, definition, troubleshoot, search sub-intents
    - creative: jokes, stories, poems, roleplay
      → "creative" sub-intent
    - conversational: everything else (default)
    """
    temp_factual = float(cfg.get("llm_temperature_factual", 0.1))
    temp_conversational = float(cfg.get("llm_temperature_conversational", 0.4))
    temp_creative = float(cfg.get("llm_temperature_creative", 0.7))

    si = (sub_intent or "").strip().lower()

    # Sub-intent tier check (most specific)
    if si in _FACTUAL_INTENTS:
        return temp_factual
    if si in _CREATIVE_INTENTS:
        return temp_creative

    # Comparison and explanation are balanced — use conversational
    # Personal and general are conversational
    # chitchat → conversational
    return temp_conversational


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def classify_intent_llm(
    text: str,
    cfg: Dict[str, Any],
    audit_cb: Optional[Callable[[dict], None]] = None,
    skill_catalog: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Classify *text* using a single fast LLM call.

    Returns a dict ``{"intent": str, "sub_intent": str, "confidence": float,
    "suggested_skill": str | None}`` or *None* when the LLM is unreachable /
    returns garbage.

    When *skill_catalog* is provided (a compact list of available skills),
    the enhanced prompt tells the LLM to suggest the best matching skill
    name for COMMAND intents, improving routing accuracy.
    """
    if audit_cb is None:
        audit_cb = lambda _: None  # noqa: E731

    cleaned = (text or "").strip()
    if not cleaned:
        return None
    if not cfg.get("local_llm_enabled", False):
        return None
    if not cfg.get("intent_classifier_enabled", True):
        return None

    # --- cache check ---
    cache_key = cleaned.lower()[:200]
    with _intent_cache_lock:
        cached = _intent_cache.get(cache_key)
        if cached is not None:
            return cached

    # Pick the fastest model available
    model = str(cfg.get("intent_classifier_model", "")).strip()
    if not model:
        fallbacks = cfg.get("ollama_fallback_models", [])
        if fallbacks:
            model = str(fallbacks[0]).strip()
    if not model:
        model = str(cfg.get("ollama_model", "llama3.2:3b")).strip()

    timeout = int(cfg.get("intent_classifier_timeout_seconds", 6))
    url = cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat")

    # Use skill-aware prompt when catalog is available.
    if skill_catalog:
        system_content = _INTENT_CLASSIFIER_SYSTEM_WITH_SKILLS.format(
            skill_catalog=skill_catalog
        )
        num_ctx = 1024  # slightly larger for skill catalog
    else:
        system_content = _INTENT_CLASSIFIER_SYSTEM
        num_ctx = 512

    try:
        response = requests.post(
            url,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_content},
                    {"role": "user", "content": cleaned[:500]},
                ],
                "stream": False,
                "keep_alive": cfg.get("ollama_keep_alive", "5m"),
                "options": {
                    "temperature": 0.0,
                    "num_ctx": num_ctx,
                    "num_predict": 80,
                },
            },
            timeout=timeout,
        )
        if response.status_code != 200:
            audit_cb({"type": "intent_llm_error", "status": response.status_code, "model": model})
            return None

        raw_reply = (response.json().get("message", {}).get("content", "") or "").strip()
        parsed = _extract_json_object(raw_reply)
        if not parsed:
            audit_cb({"type": "intent_llm_parse_failed", "model": model, "raw": raw_reply[:200]})
            return None

        routing = str(parsed.get("intent", "")).lower().strip()
        sub = str(parsed.get("sub_intent", "general")).lower().strip()
        suggested_skill = str(parsed.get("suggested_skill", "none")).lower().strip()
        try:
            confidence = float(parsed.get("confidence", 0.0))
        except (ValueError, TypeError):
            confidence = 0.0

        if routing not in _VALID_ROUTING_INTENTS:
            audit_cb({"type": "intent_llm_invalid_routing", "raw": routing, "corrected": ROUTING_INTENT_QUESTION})
            routing = ROUTING_INTENT_QUESTION  # safe default
        if sub not in _VALID_KNOWLEDGE_INTENTS:
            sub = _INTENT_GENERAL

        result: Dict[str, Any] = {
            "intent": routing,
            "sub_intent": sub,
            "confidence": max(0.0, min(1.0, confidence)),
            "model": model,
        }
        # Include suggested_skill when classifier provides one.
        if suggested_skill and suggested_skill != "none":
            result["suggested_skill"] = suggested_skill

        # --- cache store ---
        with _intent_cache_lock:
            if len(_intent_cache) >= _INTENT_CACHE_MAX:
                # Evict oldest quarter
                keys = list(_intent_cache.keys())
                for k in keys[:_INTENT_CACHE_MAX // 4]:
                    _intent_cache.pop(k, None)
            _intent_cache[cache_key] = result

        audit_cb({"type": "intent_llm_ok", "model": model, **result})
        return result

    except requests.exceptions.ConnectionError:
        ollama_breaker.record_failure()
        audit_cb({"type": "intent_llm_unavailable"})
        return None
    except requests.exceptions.Timeout:
        ollama_breaker.record_failure()
        audit_cb({"type": "intent_llm_timeout", "model": model})
        return None
    except Exception as exc:
        audit_cb({"type": "intent_llm_exception", "error": str(exc)})
        return None


def classify_intent_with_fallback(
    text: str,
    cfg: Dict[str, Any],
    audit_cb: Optional[Callable[[dict], None]] = None,
    skill_catalog: Optional[str] = None,
) -> Dict[str, Any]:
    """Classify intent using LLM first, falling back to regex patterns.

    Always returns a dict with at least ``intent``, ``sub_intent`` and
    ``source`` (either ``"llm"`` or ``"regex"``).
    """
    llm_result = classify_intent_llm(text, cfg, audit_cb, skill_catalog=skill_catalog)
    if llm_result is not None and llm_result.get("confidence", 0) >= 0.4:
        llm_result["source"] = "llm"
        return llm_result

    # --- regex fallback ---
    regex_sub = classify_query_intent(text)
    # Infer a routing intent from the knowledge sub-intent
    if regex_sub == _INTENT_PERSONAL:
        routing = ROUTING_INTENT_QUESTION
    elif regex_sub in (_INTENT_PROCEDURAL, _INTENT_DEFINITION, _INTENT_COMPARISON,
                       _INTENT_TROUBLESHOOT, _INTENT_EXPLANATION):
        routing = ROUTING_INTENT_QUESTION
    elif regex_sub == _INTENT_SEARCH:
        routing = ROUTING_INTENT_QUESTION  # search for information is a question, not a command
    else:
        routing = ROUTING_INTENT_QUESTION

    return {
        "intent": routing,
        "sub_intent": regex_sub,
        "confidence": 0.5,
        "source": "regex",
    }


def classify_query_intent(text: str) -> str:
    """Classify user query into a *knowledge* sub-intent using regex (fast fallback)."""
    if not text:
        return _INTENT_GENERAL
    cleaned = text.strip()
    for pattern, intent in _INTENT_PATTERNS:
        if pattern.search(cleaned):
            return intent
    return _INTENT_GENERAL


def _build_intent_context(
    prompt: str,
    max_snippets_base: int,
    llm_sub_intent: Optional[str] = None,
) -> tuple:
    """Return (intent, instruction_hint, adjusted_snippet_count).

    When *llm_sub_intent* is provided (from the LLM intent classifier) it
    takes priority over the regex fallback, giving the reply generator a
    more accurate intent signal.
    """
    if llm_sub_intent and llm_sub_intent in _VALID_KNOWLEDGE_INTENTS:
        intent = llm_sub_intent
    else:
        intent = classify_query_intent(prompt)
    instruction = _INTENT_INSTRUCTIONS.get(intent, "")
    multiplier = _INTENT_SNIPPET_MULTIPLIER.get(intent, 1.0)
    adjusted = max(3, int(max_snippets_base * multiplier))
    return intent, instruction, adjusted
