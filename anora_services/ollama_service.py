import json
import logging
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

import requests

from anora_core.resilience import ollama_breaker, classify_error, ErrorKind
from anora_core.prompts import (
    NATIVE_BEHAVIOUR_PROMPTS as _NATIVE_BEHAVIOUR_PROMPTS,
    QUALITY_GUIDELINES as _QUALITY_GUIDELINES,
    WEB_CONTEXT_INSTRUCTION as _WEB_CONTEXT_INSTRUCTION,
    BELGIUM_KB_CONTEXT_INSTRUCTION as _BELGIUM_KB_CONTEXT_INSTRUCTION,
    PROMPT_BOUNDARY_INSTRUCTION as _PROMPT_BOUNDARY_INSTRUCTION,
    GROUNDING_RULES as _GROUNDING_RULES,
    LANGUAGE_CONSISTENCY_RULE as _LANGUAGE_CONSISTENCY_RULE,
    build_language_lock_rule as _build_language_lock_rule,
    SKILL_PASSTHROUGH_INSTRUCTION as _SKILL_PASSTHROUGH_INSTRUCTION,
    ANSWER_STYLE_GUIDELINE as _ANSWER_STYLE_GUIDELINE,
    format_user_source_attribution as _format_user_source_attribution,
    SUMMARIZER_SYSTEM,
    SUMMARIZER_USER_TEMPLATE,
    structured_system_instruction as _structured_system_instruction,
    build_source_attribution_block as _build_source_attribution_block,
    build_expertise_instruction as _build_expertise_instruction,
    build_tone_instruction as _build_tone_instruction,
    build_uncertainty_ladder_instruction as _build_uncertainty_ladder_instruction,
    sanitize_memory_snippet as _sanitize_memory_snippet,
    wrap_user_message as _wrap_user_message,
    build_confidence_gate_instruction as _build_confidence_gate_instruction,
)

_log = logging.getLogger(__name__)

from anora_services.memory_scorer import (  # noqa: E402  # 2H-A3
    _coerce_text, _to_epoch_seconds, _score_memory_candidate,
    _get_semantic_memory_snippets, _extract_relevant_memory_snippets,
    _get_semantic_memory_top_score,
)
from anora_services.query_expansion import _normalize_terms, _expand_query_terms, _SYNONYM_MAP  # noqa: E402
from anora_services.conversation_tracker import (  # noqa: E402
    _ConversationContext, _conv_ctx, _resolve_followup_query,
    _FOLLOWUP_SIGNALS, _PRONOUN_PATTERNS, _SHORT_QUERY_THRESHOLD,
    _CONTEXTUAL_PREFIX, _CONJUNCTIONS,
)


from anora_core.knowledge.answer_quality import log_answer_quality as _log_answer_quality  # noqa: E402  # E5.8

from anora_services.intent_classifier import (  # noqa: E402  # 2H-A4
    _extract_json_object,
    classify_intent_llm,
    classify_intent_with_fallback,
    classify_query_intent,
    _build_intent_context,
    _intent_cache_lock,
    _intent_cache,
    _INTENT_TEMPERATURE,
    get_temperature_for_intent,
    ROUTING_INTENT_COMMAND,
    ROUTING_INTENT_QUESTION,
    ROUTING_INTENT_LEARNING,
    ROUTING_INTENT_CHITCHAT,
)


# ---------------------------------------------------------------------------
#  TPS (Tokens Per Second) tracking — E5c.4
# ---------------------------------------------------------------------------

_TPS_WINDOW_SIZE = 100
_TPS_LOG_DIR = os.path.join("data", "logs")
_TPS_LOG_FILE = os.path.join(_TPS_LOG_DIR, "tps_log.jsonl")


@dataclass
class TPSStats:
    """Aggregated TPS statistics over a rolling window."""
    avg_tps: float = 0.0
    min_tps: float = 0.0
    max_tps: float = 0.0
    sample_count: int = 0


@dataclass
class _TPSEntry:
    """Single TPS observation."""
    timestamp: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    tps: float
    elapsed_ms: float


_tps_lock = threading.Lock()
_tps_window: deque = deque(maxlen=_TPS_WINDOW_SIZE)


def _extract_tps_from_response(data: dict) -> Optional[_TPSEntry]:
    """Parse Ollama response metadata and compute TPS.

    Returns a *_TPSEntry* or ``None`` when the required fields are missing
    or evaluation duration is zero.
    """
    eval_count = data.get("eval_count")
    eval_duration = data.get("eval_duration")  # nanoseconds
    if eval_count is None or eval_duration is None:
        return None
    try:
        eval_count = int(eval_count)
        eval_duration = int(eval_duration)
    except (ValueError, TypeError):
        return None
    if eval_duration <= 0:
        return None

    tps = eval_count / (eval_duration / 1e9)
    prompt_tokens = int(data.get("prompt_eval_count", 0) or 0)
    total_duration = int(data.get("total_duration", 0) or 0)
    elapsed_ms = total_duration / 1e6 if total_duration > 0 else 0.0

    return _TPSEntry(
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        model=str(data.get("model", "")),
        prompt_tokens=prompt_tokens,
        completion_tokens=eval_count,
        tps=round(tps, 2),
        elapsed_ms=round(elapsed_ms, 2),
    )


def _record_tps(entry: _TPSEntry, cfg: dict) -> None:
    """Store *entry* in the rolling window and optionally log to JSONL."""
    with _tps_lock:
        _tps_window.append(entry)

    if cfg.get("tps_logging_enabled", True):
        try:
            os.makedirs(_TPS_LOG_DIR, exist_ok=True)
            line = json.dumps({
                "timestamp": entry.timestamp,
                "model": entry.model,
                "prompt_tokens": entry.prompt_tokens,
                "completion_tokens": entry.completion_tokens,
                "tps": entry.tps,
                "elapsed_ms": entry.elapsed_ms,
            })
            with open(_TPS_LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception as exc:  # pragma: no cover — best-effort logging
            _log.debug("TPS log write failed: %s", exc)


def get_tps_stats() -> TPSStats:
    """Return aggregated TPS statistics from the rolling window."""
    with _tps_lock:
        entries = list(_tps_window)
    if not entries:
        return TPSStats()
    tps_values = [e.tps for e in entries]
    return TPSStats(
        avg_tps=round(sum(tps_values) / len(tps_values), 2),
        min_tps=round(min(tps_values), 2),
        max_tps=round(max(tps_values), 2),
        sample_count=len(tps_values),
    )


# ---------------------------------------------------------------------------
#  Conversation summarization — compress old exchanges into a running summary
# ---------------------------------------------------------------------------

def summarize_conversation_history(
    entries: List[Dict[str, Any]],
    existing_summary: str,
    cfg: Dict[str, Any],
) -> str:
    """Compress conversation *entries* into a running summary using the fast LLM.

    *entries* are the oldest exchanges that just fell out of the ring buffer.
    *existing_summary* is the summary accumulated from previous evictions
    (may be empty on the first call).

    Returns the updated summary string, or the unchanged *existing_summary*
    if the LLM call fails.
    """
    if not entries:
        return existing_summary

    # Format the exchanges for the summarizer
    lines: list[str] = []
    for e in entries:
        role = e.get("role", "?")
        text = (e.get("text") or e.get("content", ""))[:600]
        lines.append(f"{role}: {text}")
    exchange_block = "\n".join(lines)

    prompt_parts = [SUMMARIZER_USER_TEMPLATE]
    if existing_summary:
        prompt_parts.append(f"\nPrevious summary:\n{existing_summary}")
    prompt_parts.append(f"\nNew exchanges to incorporate:\n{exchange_block}")
    summarize_prompt = "\n".join(prompt_parts)

    # Use the fast/small model with a tight context window
    model = str(cfg.get("ollama_fast_model", "")).strip() or str(cfg.get("ollama_model", "llama3.2:3b")).strip()
    url = cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat")

    if not ollama_breaker.allow_request():
        _log.debug("Circuit breaker OPEN — skipping conversation summary")
        return existing_summary

    try:
        import requests as _requests

        resp = _requests.post(
            url,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": SUMMARIZER_SYSTEM},
                    {"role": "user", "content": summarize_prompt},
                ],
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "num_ctx": 2048,
                    "num_predict": 256,
                },
            },
            timeout=int(cfg.get("ollama_timeout_seconds", 120)),
        )
        if resp.status_code == 200:
            ollama_breaker.record_success()
            summary = resp.json().get("message", {}).get("content", "").strip()
            if summary:
                return summary
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
        ollama_breaker.record_failure()
        _log.debug("Summarize LLM call failed (%s): %s", type(exc).__name__, exc)
    except Exception as exc:
        _log.debug("Summarize LLM call error: %s", exc)

    return existing_summary


def generate_local_reply(
    prompt: str,
    cfg: Dict[str, Any],
    conversation: List[Dict[str, Any]],
    load_json_cb: Callable[[str, Any], Any],
    audit_cb: Callable[[dict], None],
    response_language: Optional[str] = None,
    web_context: Optional[str] = None,
    llm_sub_intent: Optional[str] = None,
    conversation_summary: Optional[str] = None,
    belgium_kb_context: Optional[str] = None,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> Optional[str]:
    """Return a local Ollama reply or None when unavailable/error."""
    if not ollama_breaker.allow_request():
        audit_cb({"type": "ollama_circuit_open"})
        return None

    if not cfg.get("local_llm_enabled", False):
        return None

    try:
        memory = load_json_cb(cfg.get("memory_file", "data/memory/memory.json"), {})
        knowledge_cache = load_json_cb(cfg.get("knowledge_cache_file", "data/knowledge/knowledge_cache.json"), {})
        user_name = memory.get("user_name", "Boss")
        # Only inject location when the user has explicitly opted in via location consent
        _location_approved = memory.get("location_access_approved", False)
        _location_ok = _location_approved is True or str(_location_approved).lower() in ("true", "1", "yes", "on", "enabled")
        location = (memory.get("city") or memory.get("location", "")) if _location_ok else ""
        interests = memory.get("interest") or memory.get("interests", "")

        # --- Follow-up / pronoun resolution (Upgrade 3) ---
        resolved_prompt = _resolve_followup_query(prompt, conversation)

        max_snippets_base = int(cfg.get("ollama_memory_snippets_max", 12))
        _is_chitchat = (llm_sub_intent == "chitchat")

        intent, intent_instruction, adjusted_snippets = _build_intent_context(
            resolved_prompt,
            max_snippets_base,
            llm_sub_intent=llm_sub_intent,
        )

        # Skip heavy memory/FAISS search for pure chitchat — no useful
        # context to retrieve for greetings and casual banter.
        _faiss_hint_snippets: list = []
        if _is_chitchat:
            snippets: list = []
        else:
            snippets = _extract_relevant_memory_snippets(
                resolved_prompt, memory, knowledge_cache, adjusted_snippets,
            )
            # Enrich with FAISS semantic results — tiered (E5.3)
            if cfg.get("semantic_memory_enabled", True):
                _faiss_tiered = _get_semantic_memory_snippets(resolved_prompt, memory, cfg, adjusted_snippets)
                seen_lower = {s.lower() for s in snippets}
                for sh in _faiss_tiered.firm:
                    if sh.lower() not in seen_lower:
                        snippets.append(sh)
                        seen_lower.add(sh.lower())
                        if len(snippets) >= adjusted_snippets * 2:
                            break
                _faiss_hint_snippets = _faiss_tiered.hints

        # --- Confidence gate: compute top FAISS score (E5.1) ---
        _faiss_top_score = 0.0
        if not _is_chitchat and cfg.get("semantic_memory_enabled", True):
            _faiss_top_score = _get_semantic_memory_top_score(
                resolved_prompt, memory, cfg, adjusted_snippets,
            )

        strict_json_mode = bool(cfg.get("ollama_strict_json_mode", True))
        default_language = str(cfg.get("speech_language", "english")).lower()
        # response_language (per-command) takes priority over cfg default
        effective_language = (response_language or default_language).lower()
        language_code = "en"
        if "dutch" in effective_language or "nl" in effective_language:
            language_code = "nl"
        elif "french" in effective_language or "fr" in effective_language:
            language_code = "fr"

        lang_label = {"en": "English", "nl": "Dutch (Nederlands)", "fr": "French (FranÃ§ais)"}.get(language_code, "English")

        assistant_name = cfg.get('assistant_name', 'Anora')
        system_content = (
            f"You are {assistant_name}, a knowledgeable local AI assistant "
            f"running privately on {user_name}'s hardware.\n"
            f"You are talking to {user_name}. Today: {time.strftime('%A, %d %B %Y')}.\n"
            f"Answer directly and concisely. For complex questions, reason step by step. "
            f"Use numbered steps for procedures, bullets for lists, plain prose otherwise.\n"
        )
        if location:
            system_content += f"User location: {location}.\n"
        if interests:
            system_content += f"User interests: {interests}.\n"

        # --- Intent-aware instruction ---
        if intent_instruction:
            system_content += f"\n{intent_instruction}\n"

        # --- Expertise-level depth instruction (D3) ---
        if expertise_level:
            system_content += _build_expertise_instruction(expertise_level)

        # --- Tone adaptation instruction (D4) ---
        if tone_level:
            system_content += _build_tone_instruction(tone_level)

        # --- Language-specific behavioural prompt ---
        if language_code in _NATIVE_BEHAVIOUR_PROMPTS:
            system_content += _NATIVE_BEHAVIOUR_PROMPTS[language_code] + "\n"
        else:
            system_content += (
                "Be practical, clear, and helpful. Keep answers concise unless asked for detail. "
            )
        if language_code in _QUALITY_GUIDELINES:
            system_content += _QUALITY_GUIDELINES[language_code] + "\n"

        # --- Consolidated grounding rules (E5.7) ---
        system_content += _GROUNDING_RULES

        # --- Prompt-injection boundary instruction (1A.3) ---
        system_content += _PROMPT_BOUNDARY_INSTRUCTION

        if belgium_kb_context:
            system_content += _BELGIUM_KB_CONTEXT_INSTRUCTION
            system_content += belgium_kb_context + "\n"

        if web_context:
            system_content += _WEB_CONTEXT_INSTRUCTION
            system_content += web_context + "\n"

        if snippets:
            mem_label = (
                "\nSupplementary things I know about you (use only if web results do not contain the answer):\n"
                if web_context else "\nThings I know about you:\n"
            )
            system_content += mem_label
            for item in snippets:
                system_content += f"- {_sanitize_memory_snippet(item)[:400]}\n"

        # --- Weak FAISS hints (E5.3) ---
        if _faiss_hint_snippets:
            system_content += "\nI may have seen something about this (uncertain, use only if no better source):\n"
            for item in _faiss_hint_snippets:
                system_content += f"- {_sanitize_memory_snippet(item)[:400]}\n"

        # --- Source attribution (B3) ---
        if cfg.get("source_attribution_enabled", True):
            system_content += _build_source_attribution_block(
                has_memory=bool(snippets),
                has_belgium_kb=bool(belgium_kb_context),
                has_web=bool(web_context),
            )

        # --- Confidence gate (E5.1 + E5.3) ---
        if cfg.get("confidence_gate_enabled", True) and not _is_chitchat:
            _inject_threshold = float(cfg.get("semantic_memory_inject_score", 0.75))
            _has_strong_memory = _faiss_top_score >= _inject_threshold
            _no_answer = cfg.get(
                "no_answer_phrase",
                "I don't have reliable information on that.",
            )
            system_content += _build_confidence_gate_instruction(
                no_answer_phrase=_no_answer,
                has_web=bool(web_context),
                has_strong_memory=_has_strong_memory,
                has_belgium_kb=bool(belgium_kb_context),
            )

        # --- Uncertainty ladder (E5.7) ---
        if not _is_chitchat:
            _no_answer_ul = cfg.get(
                "no_answer_phrase",
                "I don't have reliable information on that.",
            )
            system_content += _build_uncertainty_ladder_instruction(_no_answer_ul)

        # --- Language consistency rule (E5.7) ---
        system_content += _build_language_lock_rule(language_code)

        # --- Skill passthrough instruction (E+3.1) ---
        system_content += _SKILL_PASSTHROUGH_INSTRUCTION

        # Inject conversation summary (compressed old history) if available
        if conversation_summary:
            system_content += (
                "\n\n=== Earlier conversation context (summarized) ===\n"
                + conversation_summary
                + "\n=== End of summary ===\n"
            )

        messages = [{"role": "system", "content": system_content}]

        # --- Inference speed optimisations (Phase 4) -------------------
        # Determine whether this query is "simple" (fast path) or "complex".
        # Simple = factual/personal/search/chitchat - benefits from a smaller
        # model, reduced context window, and capped output tokens.
        # Complex = procedural/comparison/troubleshoot/explanation - needs the
        # primary model with full context and uncapped output.
        _fast_intents: set = set(cfg.get(
            "ollama_fast_model_intents",
            ["definition", "personal", "search", "general"],
        ))
        _is_fast_query = _is_chitchat or (intent in _fast_intents)

        # 3) Context window: halve for simple queries (halves prompt-processing time)
        if _is_fast_query:
            effective_num_ctx = int(cfg.get("ollama_num_ctx_short", 4096))
        else:
            effective_num_ctx = int(cfg.get("ollama_num_ctx", 8192))

        # Token-budget-aware conversation trimming
        token_budget = int(effective_num_ctx * 0.45)  # reserve ~55% for system prompt + reply
        window = int(cfg.get("ollama_memory_window", 12))
        history_entries = []
        for entry in conversation[-window:]:
            role = entry.get("role", "")
            content = entry.get("text") or entry.get("content", "")
            if role in ("user", "assistant") and content:
                history_entries.append({"role": role, "content": content})
        # Approximate tokens as chars/4; drop oldest entries first
        total_tokens = sum(len(e["content"]) // 4 for e in history_entries)
        while history_entries and total_tokens > token_budget:
            removed = history_entries.pop(0)
            total_tokens -= len(removed["content"]) // 4
        messages.extend(history_entries)

        # 1) Model selection: route simple queries to the smaller/faster model
        model_chain: List[str] = []
        primary = str(cfg.get("ollama_model", "llama3.1:8b")).strip()
        fast_model = str(cfg.get("ollama_fast_model", "llama3.2:3b")).strip()

        if _is_fast_query and fast_model and fast_model != primary:
            # Fast path: try small model first, fall back to primary
            model_chain.append(fast_model)
            if primary:
                model_chain.append(primary)
        else:
            # Complex path: primary first, then fallbacks
            if primary:
                model_chain.append(primary)
            for fallback in cfg.get("ollama_fallback_models", []):
                m = str(fallback).strip()
                if m and m not in model_chain:
                    model_chain.append(m)

        if not model_chain:
            model_chain = ["llama3.2:3b"]

        # Sampling options: intent-aware temperature for better conversational quality
        base_temp = float(cfg.get("ollama_temperature", 0.4))
        intent_temp = get_temperature_for_intent(intent, llm_sub_intent, cfg)
        ollama_options: dict = {
            "temperature": intent_temp,
            "top_p": float(cfg.get("ollama_top_p", 0.9)),
            "repeat_penalty": float(cfg.get("ollama_repeat_penalty", 1.1)),
            "num_ctx": effective_num_ctx,
        }

        # 4) Output token cap: limit response length for factual queries
        if _is_fast_query:
            num_predict_short = int(cfg.get("ollama_num_predict_short", 256))
            ollama_options["num_predict"] = num_predict_short
        else:
            num_predict_full = cfg.get("ollama_num_predict", -1)
            if num_predict_full is not None and int(num_predict_full) != -1:
                ollama_options["num_predict"] = int(num_predict_full)

        # 2) GPU offloading: dramatically reduces latency when any GPU is available
        num_gpu = cfg.get("ollama_num_gpu", None)
        if num_gpu is not None:
            ollama_options["num_gpu"] = int(num_gpu)

        # --- Determine source_used for answer quality logging (E5.8) ---
        _inject_thresh_aq = float(cfg.get("semantic_memory_inject_score", 0.75))
        _min_thresh_aq = float(cfg.get("semantic_memory_min_score", 0.60))
        if web_context:
            _source_used = "web"
        elif _faiss_top_score >= _min_thresh_aq and snippets:
            _source_used = "faiss"
        elif belgium_kb_context:
            _source_used = "kb"
        else:
            _source_used = "none"

        for model_name in model_chain:
            model_messages = list(messages)
            if strict_json_mode:
                model_messages.append(
                    {
                        "role": "system",
                        "content": _structured_system_instruction(language_code),
                    }
                )
            model_messages.append({"role": "user", "content": _wrap_user_message(prompt)})

            response = requests.post(
                cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat"),
                json={
                    "model": model_name,
                    "messages": model_messages,
                    "stream": False,
                    "keep_alive": cfg.get("ollama_keep_alive", "5m"),
                    "options": ollama_options,
                },
                timeout=int(cfg.get("ollama_timeout_seconds", 120)),
            )

            if response.status_code != 200:
                audit_cb({
                    "type": "ollama_error",
                    "status": response.status_code,
                    "model": model_name,
                })
                continue

            data = response.json()

            # --- TPS tracking (E5c.4) ---
            _tps_entry = _extract_tps_from_response(data)
            if _tps_entry:
                if not _tps_entry.model:
                    _tps_entry.model = model_name
                _record_tps(_tps_entry, cfg)

            raw_reply = (data.get("message", {}).get("content", "") or "").strip()
            if not raw_reply:
                audit_cb({"type": "ollama_empty_reply", "model": model_name})
                continue

            if strict_json_mode:
                parsed = _extract_json_object(raw_reply)
                if not parsed:
                    audit_cb({"type": "ollama_json_parse_failed", "model": model_name})
                    continue

                reply = str(parsed.get("reply", "")).strip()
                if not reply:
                    audit_cb({"type": "ollama_json_missing_reply", "model": model_name})
                    continue

                audit_cb(
                    {
                        "type": "ollama_structured_reply",
                        "model": model_name,
                        "intent": str(parsed.get("intent", "unknown")),
                        "language": str(parsed.get("language", language_code)),
                    }
                )
                ollama_breaker.record_success()
                _log_answer_quality(
                    query=prompt, source_used=_source_used,
                    faiss_score=_faiss_top_score, temperature_used=intent_temp,
                    response_length_chars=len(reply),
                    language_detected=language_code, cfg=cfg,
                )
                # --- User-facing source attribution (E+3.1b) ---
                if cfg.get("show_answer_source", False):
                    _attr = _format_user_source_attribution(_source_used, language_code)
                    if _attr:
                        reply = f"{reply}\n{_attr}"
                return reply

            audit_cb({"type": "ollama_reply", "model": model_name})
            ollama_breaker.record_success()
            _log_answer_quality(
                query=prompt, source_used=_source_used,
                faiss_score=_faiss_top_score, temperature_used=intent_temp,
                response_length_chars=len(raw_reply),
                language_detected=language_code, cfg=cfg,
            )
            # --- User-facing source attribution (E+3.1b) ---
            if cfg.get("show_answer_source", False):
                _attr = _format_user_source_attribution(_source_used, language_code)
                if _attr:
                    raw_reply = f"{raw_reply}\n{_attr}"
            return raw_reply

        audit_cb({"type": "ollama_all_models_failed", "models": model_chain})
        return None
    except requests.exceptions.ConnectionError:
        ollama_breaker.record_failure()
        audit_cb({"type": "ollama_unavailable"})
        return None
    except requests.exceptions.Timeout as exc:
        ollama_breaker.record_failure()
        audit_cb({"type": "ollama_timeout", "error": str(exc)})
        return None
    except Exception as exc:
        audit_cb({"type": "ollama_exception", "error": str(exc)})
        return None


def generate_local_reply_stream(
    prompt: str,
    cfg: Dict[str, Any],
    conversation: List[Dict[str, Any]],
    load_json_cb: Callable[[str, Any], Any],
    audit_cb: Callable[[dict], None],
    response_language: Optional[str] = None,
    web_context: Optional[str] = None,
    llm_sub_intent: Optional[str] = None,
    conversation_summary: Optional[str] = None,
    belgium_kb_context: Optional[str] = None,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> Iterable[str]:
    """Yield local Ollama reply chunks when streaming is available."""
    if not ollama_breaker.allow_request():
        audit_cb({"type": "ollama_circuit_open"})
        return

    if not cfg.get("local_llm_enabled", False):
        return

    try:
        memory = load_json_cb(cfg.get("memory_file", "data/memory/memory.json"), {})
        knowledge_cache = load_json_cb(cfg.get("knowledge_cache_file", "data/knowledge/knowledge_cache.json"), {})
        user_name = memory.get("user_name", "Boss")
        _location_approved = memory.get("location_access_approved", False)
        _location_ok = _location_approved is True or str(_location_approved).lower() in ("true", "1", "yes", "on", "enabled")
        location = (memory.get("city") or memory.get("location", "")) if _location_ok else ""
        interests = memory.get("interest") or memory.get("interests", "")

        # --- Follow-up / pronoun resolution (Upgrade 3) ---
        resolved_prompt = _resolve_followup_query(prompt, conversation)

        max_snippets_base = int(cfg.get("ollama_memory_snippets_max", 12))
        _is_chitchat = (llm_sub_intent == "chitchat")

        intent, intent_instruction, adjusted_snippets = _build_intent_context(
            resolved_prompt,
            max_snippets_base,
            llm_sub_intent=llm_sub_intent,
        )

        # Skip heavy memory/FAISS search for pure chitchat — no useful
        # context to retrieve for greetings and casual banter.
        _faiss_hint_snippets: list = []
        if _is_chitchat:
            snippets: list = []
        else:
            snippets = _extract_relevant_memory_snippets(
                resolved_prompt, memory, knowledge_cache, adjusted_snippets,
            )
            # Enrich with FAISS semantic results — tiered (E5.3)
            if cfg.get("semantic_memory_enabled", True):
                _faiss_tiered = _get_semantic_memory_snippets(resolved_prompt, memory, cfg, adjusted_snippets)
                seen_lower = {s.lower() for s in snippets}
                for sh in _faiss_tiered.firm:
                    if sh.lower() not in seen_lower:
                        snippets.append(sh)
                        seen_lower.add(sh.lower())
                        if len(snippets) >= adjusted_snippets * 2:
                            break
                _faiss_hint_snippets = _faiss_tiered.hints

        # --- Confidence gate: compute top FAISS score (E5.1) ---
        _faiss_top_score = 0.0
        if not _is_chitchat and cfg.get("semantic_memory_enabled", True):
            _faiss_top_score = _get_semantic_memory_top_score(
                resolved_prompt, memory, cfg, adjusted_snippets,
            )

        default_language = str(cfg.get("speech_language", "english")).lower()
        effective_language = (response_language or default_language).lower()
        language_code = "en"
        if "dutch" in effective_language or "nl" in effective_language:
            language_code = "nl"
        elif "french" in effective_language or "fr" in effective_language:
            language_code = "fr"

        lang_label = {"en": "English", "nl": "Dutch (Nederlands)", "fr": "French (FranÃ§ais)"}.get(language_code, "English")

        assistant_name = cfg.get('assistant_name', 'Anora')
        system_content = (
            f"You are {assistant_name}, a knowledgeable local AI assistant "
            f"running privately on {user_name}'s hardware.\n"
            f"You are talking to {user_name}. Today: {time.strftime('%A, %d %B %Y')}.\n"
            f"Answer directly and concisely. For complex questions, reason step by step. "
            f"Use numbered steps for procedures, bullets for lists, plain prose otherwise.\n"
        )
        if location:
            system_content += f"User location: {location}.\n"
        if interests:
            system_content += f"User interests: {interests}.\n"

        # --- Intent-aware instruction ---
        if intent_instruction:
            system_content += f"\n{intent_instruction}\n"

        # --- Expertise-level depth instruction (D3) ---
        if expertise_level:
            system_content += _build_expertise_instruction(expertise_level)

        # --- Tone adaptation instruction (D4) ---
        if tone_level:
            system_content += _build_tone_instruction(tone_level)

        # --- Language-specific behavioural prompt ---
        if language_code in _NATIVE_BEHAVIOUR_PROMPTS:
            system_content += _NATIVE_BEHAVIOUR_PROMPTS[language_code] + "\n"
        else:
            system_content += (
                "Be practical, clear, and helpful. Keep answers concise unless asked for detail. "
            )
        if language_code in _QUALITY_GUIDELINES:
            system_content += _QUALITY_GUIDELINES[language_code] + "\n"

        # --- Consolidated grounding rules (E5.7) ---
        system_content += _GROUNDING_RULES

        # --- Prompt-injection boundary instruction (1A.3) ---
        system_content += _PROMPT_BOUNDARY_INSTRUCTION

        if belgium_kb_context:
            system_content += _BELGIUM_KB_CONTEXT_INSTRUCTION
            system_content += belgium_kb_context + "\n"

        if web_context:
            system_content += _WEB_CONTEXT_INSTRUCTION
            system_content += web_context + "\n"

        if snippets:
            mem_label = (
                "\nSupplementary things I know about you (use only if web results do not contain the answer):\n"
                if web_context else "\nThings I know about you:\n"
            )
            system_content += mem_label
            for item in snippets:
                system_content += f"- {_sanitize_memory_snippet(item)[:400]}\n"

        # --- Weak FAISS hints (E5.3) ---
        if _faiss_hint_snippets:
            system_content += "\nI may have seen something about this (uncertain, use only if no better source):\n"
            for item in _faiss_hint_snippets:
                system_content += f"- {_sanitize_memory_snippet(item)[:400]}\n"

        # --- Source attribution (B3) ---
        if cfg.get("source_attribution_enabled", True):
            system_content += _build_source_attribution_block(
                has_memory=bool(snippets),
                has_belgium_kb=bool(belgium_kb_context),
                has_web=bool(web_context),
            )

        # --- Confidence gate (E5.1 + E5.3) ---
        if cfg.get("confidence_gate_enabled", True) and not _is_chitchat:
            _inject_threshold = float(cfg.get("semantic_memory_inject_score", 0.75))
            _has_strong_memory = _faiss_top_score >= _inject_threshold
            _no_answer = cfg.get(
                "no_answer_phrase",
                "I don't have reliable information on that.",
            )
            system_content += _build_confidence_gate_instruction(
                no_answer_phrase=_no_answer,
                has_web=bool(web_context),
                has_strong_memory=_has_strong_memory,
                has_belgium_kb=bool(belgium_kb_context),
            )

        # --- Uncertainty ladder (E5.7) ---
        if not _is_chitchat:
            _no_answer_ul = cfg.get(
                "no_answer_phrase",
                "I don't have reliable information on that.",
            )
            system_content += _build_uncertainty_ladder_instruction(_no_answer_ul)

        # --- Language consistency rule (E5.7) ---
        system_content += _build_language_lock_rule(language_code)

        # --- Skill passthrough instruction (E+3.1) ---
        system_content += _SKILL_PASSTHROUGH_INSTRUCTION
        # --- Answer style harmonization (E+3.1b) ---
        system_content += _ANSWER_STYLE_GUIDELINE
        # Inject conversation summary (compressed old history) if available
        if conversation_summary:
            system_content += (
                "\n\n=== Earlier conversation context (summarized) ===\n"
                + conversation_summary
                + "\n=== End of summary ===\n"
            )

        messages = [{"role": "system", "content": system_content}]

        # Token-budget-aware conversation trimming
        num_ctx = int(cfg.get("ollama_num_ctx", 8192))
        token_budget = int(num_ctx * 0.45)  # reserve ~55% for system prompt + reply
        window = int(cfg.get("ollama_memory_window", 12))
        history_entries = []
        for entry in conversation[-window:]:
            role = entry.get("role", "")
            content = entry.get("text") or entry.get("content", "")
            if role in ("user", "assistant") and content:
                history_entries.append({"role": role, "content": content})
        # Approximate tokens as chars/4; drop oldest entries first
        total_tokens = sum(len(e["content"]) // 4 for e in history_entries)
        while history_entries and total_tokens > token_budget:
            removed = history_entries.pop(0)
            total_tokens -= len(removed["content"]) // 4
        messages.extend(history_entries)
        messages.append({"role": "user", "content": _wrap_user_message(prompt)})

        model_chain: List[str] = []
        primary = str(cfg.get("ollama_model", "llama3.2:3b")).strip()
        if primary:
            model_chain.append(primary)
        for fallback in cfg.get("ollama_fallback_models", []):
            model = str(fallback).strip()
            if model and model not in model_chain:
                model_chain.append(model)

        if not model_chain:
            model_chain = ["llama3.2:3b"]

        # Sampling options -- intent-aware temperature for better conversational quality
        base_temp = float(cfg.get("ollama_temperature", 0.4))
        intent_temp = get_temperature_for_intent(intent, llm_sub_intent, cfg)
        ollama_options = {
            "temperature": intent_temp,
            "top_p": float(cfg.get("ollama_top_p", 0.9)),
            "repeat_penalty": float(cfg.get("ollama_repeat_penalty", 1.1)),
        }
        num_ctx = cfg.get("ollama_num_ctx", 8192)
        if num_ctx is not None:
            ollama_options["num_ctx"] = int(num_ctx)

        for model_name in model_chain:
            response = requests.post(
                cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat"),
                json={
                    "model": model_name,
                    "messages": messages,
                    "stream": True,
                    "keep_alive": cfg.get("ollama_keep_alive", "5m"),
                    "options": ollama_options,
                },
                timeout=int(cfg.get("ollama_timeout_seconds", 120)),
                stream=True,
            )

            if response.status_code != 200:
                audit_cb({
                    "type": "ollama_error",
                    "status": response.status_code,
                    "model": model_name,
                })
                continue

            saw_content = False
            _stream_final_payload: Optional[dict] = None
            for line in response.iter_lines(decode_unicode=True):
                if not line:
                    continue
                raw_line = line.strip()
                if not raw_line:
                    continue
                try:
                    payload = json.loads(raw_line)
                except Exception:
                    continue

                token = str(payload.get("message", {}).get("content", "") or "")
                if token:
                    saw_content = True
                    yield token

                if payload.get("done") is True:
                    _stream_final_payload = payload
                    break

            if saw_content:
                # --- TPS tracking (E5c.4) ---
                if _stream_final_payload is not None:
                    _tps_entry = _extract_tps_from_response(_stream_final_payload)
                    if _tps_entry:
                        if not _tps_entry.model:
                            _tps_entry.model = model_name
                        _record_tps(_tps_entry, cfg)

                # --- User-facing source attribution (E+3.1b) ---
                if cfg.get("show_answer_source", False):
                    _attr = _format_user_source_attribution(_source_used, language_code)
                    if _attr:
                        yield f"\n{_attr}"

                ollama_breaker.record_success()
                audit_cb({"type": "ollama_stream_reply", "model": model_name})
                return

            audit_cb({"type": "ollama_stream_empty_reply", "model": model_name})

        audit_cb({"type": "ollama_all_models_failed", "models": model_chain})
        return
    except requests.exceptions.ConnectionError:
        ollama_breaker.record_failure()
        audit_cb({"type": "ollama_unavailable"})
        return
    except requests.exceptions.Timeout as exc:
        ollama_breaker.record_failure()
        audit_cb({"type": "ollama_timeout", "error": str(exc)})
        return
    except Exception as exc:
        audit_cb({"type": "ollama_exception", "error": str(exc)})
        return
