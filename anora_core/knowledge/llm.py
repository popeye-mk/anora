"""
Anora LLM Integration — Thin Facade
====================================

Delegates all inference to ``anora_services.ollama_service`` which is the
canonical Ollama integration point (prompt construction, intent-aware context,
memory scoring, circuit breaker, multi-model fallback, streaming).

This module exists so the rest of ``anora_core.knowledge`` can import a
single ``try_local_llm`` without depending on ``anora_services`` directly.

Public API:
- try_local_llm(prompt, cfg, ...) → Optional[str]
"""

from typing import Callable, List, Optional

from anora_core.reporting import report_error


def try_local_llm(
    prompt: str,
    cfg: dict,
    conversation_get_fn: Callable,
    conversation_summary_get_fn: Callable,
    load_json_fn: Callable,
    audit_fn: Callable,
    resolve_language_name_fn: Callable,
    current_response_language_fn: Callable,
    *,
    svc_generate_local_reply=None,
    svc_generate_local_reply_stream=None,
    services_available: bool = False,
    response_language: Optional[str] = None,
    fast_mode: bool = False,
    on_chunk: Optional[Callable[[str], None]] = None,
    web_context: Optional[str] = None,
    llm_sub_intent: Optional[str] = None,
    belgium_kb_context: Optional[str] = None,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> Optional[str]:
    """Send a prompt to a locally running Ollama instance and return its reply.

    All heavy lifting (prompt construction, memory scoring, intent routing,
    circuit breakers, model-chain fallback) is handled by
    ``anora_services.ollama_service``.  This facade resolves fast-mode
    overrides and delegates.  Returns *None* when the service layer is
    unavailable or Ollama is unreachable.
    """
    if not cfg.get("local_llm_enabled", False):
        return None

    if not services_available or not svc_generate_local_reply:
        return None

    active_lang = resolve_language_name_fn(response_language or current_response_language_fn()) or "english"

    runtime_cfg = cfg
    max_chars = 0
    if fast_mode:
        runtime_cfg = dict(cfg)
        fast_timeout = int(runtime_cfg.get("gui_fast_ollama_timeout_seconds", 30))
        runtime_cfg["ollama_timeout_seconds"] = max(5, min(int(runtime_cfg.get("ollama_timeout_seconds", 120)), fast_timeout))
        preferred_fast_model = str(runtime_cfg.get("gui_fast_ollama_model", "")).strip()
        if preferred_fast_model:
            runtime_cfg["ollama_model"] = preferred_fast_model
        max_chars = int(runtime_cfg.get("gui_fast_reply_max_chars", 280))

    try:
        if on_chunk and svc_generate_local_reply_stream:
            streamed_parts: List[str] = []
            for part in svc_generate_local_reply_stream(
                prompt,
                runtime_cfg,
                conversation_get_fn(),
                load_json_fn,
                audit_fn,
                response_language=active_lang,
                web_context=web_context,
                llm_sub_intent=llm_sub_intent,
                conversation_summary=conversation_summary_get_fn() or None,
                belgium_kb_context=belgium_kb_context,
                expertise_level=expertise_level,
                tone_level=tone_level,
            ):
                if not part:
                    continue
                streamed_parts.append(part)
                on_chunk(part)
            streamed_reply = "".join(streamed_parts).strip()
            if streamed_reply:
                if max_chars > 0 and len(streamed_reply) > max_chars:
                    return streamed_reply[: max_chars - 1].rstrip() + "..."
                return streamed_reply
        reply = svc_generate_local_reply(
            prompt, runtime_cfg, conversation_get_fn(), load_json_fn, audit_fn,
            response_language=active_lang,
            web_context=web_context,
            llm_sub_intent=llm_sub_intent,
            conversation_summary=conversation_summary_get_fn() or None,
            belgium_kb_context=belgium_kb_context,
            expertise_level=expertise_level,
            tone_level=tone_level,
        )
        if reply and max_chars > 0 and len(reply) > max_chars:
            return reply[: max_chars - 1].rstrip() + "..."
        return reply
    except Exception as _llm_exc:
        report_error("LLM", "local LLM reply generation failed", exc=_llm_exc)
        return None
