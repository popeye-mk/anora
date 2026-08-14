"""Orchestration facades — thin wrappers injecting CFG and runtime state.

Collects the 'glue' functions that were previously inline in ``anora.py``.
Each function delegates to an already-extracted domain module and injects
the global CFG and other runtime state.  ``anora.py`` re-exports every
public name so the external API surface does not change.

Lazy ``import anora`` inside function bodies avoids circular imports —
by the time any facade function is called, ``anora`` is fully loaded.
"""

from typing import Any, Callable, Dict, List, Optional, Tuple

# ── Direct imports from language modules ───────────────────────────────
from languages.parser import (
    extract_language_switch_request as _parser_extract_switch,
    get_language_profile as _parser_get_profile,
    localized_text as _parser_localized_text,
    resolve_language_name as _parser_resolve_lang,
    stt_language_candidates as _parser_stt_candidates,
)
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES
from languages.session_flow import (
    build_stt_candidates_for_session as _build_stt_session,
    detect_response_language as _session_detect_lang,
    should_enforce_wake_word as _session_enforce_wake,
)
from languages.texts import LOCALIZED_TEXT

# ── Direct imports from anora_core domain modules ─────────────────────
from anora_core.runtime.request_context import RequestContext
from anora_core.utils import (
    load_json as _load_json,
    save_json as _save_json,
    validate_config as _utils_validate_config,
    ensure_safe_folder as _utils_ensure_safe_folder,
    migrate_legacy_data_files as _utils_migrate_legacy,
    request_with_retry as _request_with_retry,
)
from anora_core.knowledge.cache import (
    knowledge_cache_load as _kc_load,
    knowledge_cache_get as _kc_get,
    knowledge_cache_set as _kc_set,
    knowledge_cache_count as _kc_count,
)
from anora_core.knowledge.resolver import (
    belgium_quick_answer as _resolver_belgium,
    should_try_online_fallback_for_unknown as _resolver_should_online,
    online_quick_answer as _resolver_online,
)
from anora_core.knowledge.confidence import (
    score_generated_reply_confidence as _score_confidence_impl,
)
from anora_core.knowledge.llm import try_local_llm as _llm_try_local
from anora_core.knowledge.query import translate_text as _translate_text
from anora_core.workflow.approval import (
    conversation_get as _conversation_get,
    conversation_summary_get as _conversation_summary_get,
)
from anora_core.config.persistence import (
    load_persisted_config as _cfg_load_impl,
    save_config_to_file as _cfg_save_impl,
    get_config_for_gui as _cfg_gui_impl,
)
from anora_core.config.schema import PROTECTED_KEYS as _SCHEMA_PROTECTED_KEYS
from anora_core.security import ip_allowed as _auth_ip_allowed

# ── Constants ──────────────────────────────────────────────────────────
CONFIG_FILE = "data/anora_config.json"
CONFIG_PROTECTED_KEYS = _SCHEMA_PROTECTED_KEYS


# ── Lazy accessor for anora runtime state ──────────────────────────────

def _a():
    """Return the ``anora`` module (cached after first import)."""
    import anora  # noqa: PLC0415
    return anora


# ═══════════════════════════════════════════════════════════════════════
# Request Context
# ═══════════════════════════════════════════════════════════════════════

def _active_ctx() -> RequestContext:
    """Return the RequestContext for the current thread, or a no-op default."""
    ctx = _a()._active_request_context[0]
    return ctx if isinstance(ctx, RequestContext) else RequestContext()


# ═══════════════════════════════════════════════════════════════════════
# Language & Detection Facades
# ═══════════════════════════════════════════════════════════════════════

def resolve_language_name(raw: str) -> Optional[str]:
    return _parser_resolve_lang(raw, SUPPORTED_SPEECH_LANGUAGES)


def get_language_profile(language_name: Optional[str] = None) -> dict:
    return _parser_get_profile(
        SUPPORTED_SPEECH_LANGUAGES,
        language_name,
        str(_a().CFG.get("speech_language", "english")),
    )


def localized_text(key: str, language_name: Optional[str] = None, **kwargs) -> str:
    return _parser_localized_text(
        LOCALIZED_TEXT,
        SUPPORTED_SPEECH_LANGUAGES,
        key,
        language_name or current_response_language(),
        str(_a().CFG.get("speech_language", "english")),
        **kwargs,
    )


def current_response_language() -> str:
    ctx = _active_ctx()
    base_lang = (
        str(_a().CFG.get("typed_language", "english"))
        if ctx.typed_input
        else str(_a().CFG.get("speech_language", "english"))
    )
    return resolve_language_name(ctx.response_language or base_lang) or "english"


def detect_response_language(text: str, typed_input: bool = False) -> str:
    a = _a()
    configured_lang = resolve_language_name(
        str(a.CFG.get("typed_language" if typed_input else "speech_language", "english"))
    ) or "english"
    lang, cache_update = _session_detect_lang(
        text,
        typed_input=typed_input,
        configured_lang=configured_lang,
        session_cached_lang=a._session_language_cache[0],
        active_response_lang=_active_ctx().response_language,
    )
    if cache_update is not None:
        a._session_language_cache[0] = cache_update
    return lang


def set_speech_language(language_name: str) -> dict:
    a = _a()
    profile = get_language_profile(language_name)
    a.CFG["speech_language"] = resolve_language_name(profile["display"]) or "english"
    a.audit({"type": "speech_language_changed", "language": a.CFG["speech_language"]})
    return profile


def stt_language_candidates(language_name: Optional[str] = None) -> List[str]:
    return _parser_stt_candidates(
        SUPPORTED_SPEECH_LANGUAGES,
        language_name,
        str(_a().CFG.get("speech_language", "english")),
    )


def stt_language_candidates_for_session() -> List[str]:
    """Prioritize configured speech language, then try multilingual fallbacks."""
    return _build_stt_session(
        stt_language_candidates(),
        _a().CFG.get("stt_multilingual_fallback_candidates", []),
    )


def should_enforce_wake_word(typed_input: bool, bypass_wake_word: bool) -> bool:
    return _session_enforce_wake(
        bool(_a().CFG.get("wake_word_required", True)),
        typed_input,
        bypass_wake_word,
    )


def extract_language_switch_request(text: str) -> Optional[str]:
    return _parser_extract_switch(text, SUPPORTED_SPEECH_LANGUAGES)


# ═══════════════════════════════════════════════════════════════════════
# Knowledge Facades
# ═══════════════════════════════════════════════════════════════════════

def knowledge_cache_load() -> dict:
    return _kc_load(_a().CFG)


def knowledge_cache_get(query: str, language_name: Optional[str] = None) -> Optional[str]:
    lang = resolve_language_name(language_name or current_response_language()) or "english"
    return _kc_get(query, lang, _a().CFG)


def knowledge_cache_set(query: str, answer: str, language_name: Optional[str] = None) -> None:
    lang = resolve_language_name(language_name or current_response_language()) or "english"
    _kc_set(query, answer, lang, _a().CFG)


def knowledge_cache_count() -> int:
    return _kc_count(_a().CFG)


def belgium_quick_answer(query: str, language_name: Optional[str] = None) -> Optional[str]:
    return _resolver_belgium(
        query, resolve_language_name, current_response_language, _translate_text,
        language_name=language_name,
    )


def should_try_online_fallback_for_unknown(text: str) -> bool:
    return _resolver_should_online(text, _a().CFG)


def online_quick_answer(question: str, language_name: Optional[str] = None) -> Optional[str]:
    return _resolver_online(
        question, _a().CFG, resolve_language_name, current_response_language,
        _translate_text, _request_with_retry, knowledge_cache_get,
        knowledge_cache_set, belgium_quick_answer,
        language_name=language_name,
    )


# ═══════════════════════════════════════════════════════════════════════
# LLM & Confidence Facades
# ═══════════════════════════════════════════════════════════════════════

def score_generated_reply_confidence(
    question: str,
    answer: str,
    response_language: Optional[str] = None,
    had_web_context: bool = False,
) -> float:
    """Have the local model self-rate answer confidence on a 0.0-1.0 scale."""
    return _score_confidence_impl(
        question, answer, _a().CFG, resolve_language_name, current_response_language,
        response_language=response_language, had_web_context=had_web_context,
    )


def try_local_llm(
    prompt: str,
    response_language: Optional[str] = None,
    fast_mode: bool = False,
    on_chunk: Optional[Callable[[str], None]] = None,
    web_context: Optional[str] = None,
    llm_sub_intent: Optional[str] = None,
    belgium_kb_context: Optional[str] = None,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> Optional[str]:
    """Send a prompt to a locally running Ollama instance and return its reply."""
    a = _a()
    return _llm_try_local(
        prompt, a.CFG, _conversation_get, _conversation_summary_get, _load_json, a.audit,
        resolve_language_name, current_response_language,
        svc_generate_local_reply=a._svc_generate_local_reply if a._ANORA_SERVICES_AVAILABLE else None,
        svc_generate_local_reply_stream=a._svc_generate_local_reply_stream,
        services_available=a._ANORA_SERVICES_AVAILABLE,
        response_language=response_language, fast_mode=fast_mode, on_chunk=on_chunk,
        web_context=web_context, llm_sub_intent=llm_sub_intent,
        belgium_kb_context=belgium_kb_context,
        expertise_level=expertise_level,
        tone_level=tone_level,
    )


# ═══════════════════════════════════════════════════════════════════════
# Configuration Facades
# ═══════════════════════════════════════════════════════════════════════

def validate_config() -> Tuple[bool, str]:
    return _utils_validate_config(_a().CFG)


def ensure_safe_folder() -> None:
    return _utils_ensure_safe_folder(_a().CFG)


def migrate_legacy_data_files() -> None:
    return _utils_migrate_legacy(_a().CFG)


def load_persisted_config() -> None:
    a = _a()
    _cfg_load_impl(a.CFG, CONFIG_FILE, CONFIG_PROTECTED_KEYS, a.audit)


def save_config_to_file(updates: Dict[str, Any]) -> Tuple[bool, str]:
    a = _a()
    return _cfg_save_impl(updates, a.CFG, CONFIG_FILE, CONFIG_PROTECTED_KEYS, _save_json, a.audit)


def get_config_for_gui() -> Dict[str, Any]:
    return _cfg_gui_impl(_a().CFG, CONFIG_PROTECTED_KEYS)


# ═══════════════════════════════════════════════════════════════════════
# Approval / Conversation Facades
# ═══════════════════════════════════════════════════════════════════════

def _maybe_summarize_evicted(evicted: List[dict]) -> None:
    """Summarize evicted conversation entries (delegates to anora_core.approval)."""
    from anora_core.workflow.approval import maybe_summarize_evicted as _impl
    a = _a()
    _impl(evicted, a.CFG, a._svc_summarize_conversation)


# ═══════════════════════════════════════════════════════════════════════
# Security Facades
# ═══════════════════════════════════════════════════════════════════════

def send_security_alert(event: dict) -> None:
    """Route security alerts through the anora namespace audit binding.

    This keeps runtime/test patch points stable when anora.audit is mocked.
    """
    import sys
    _audit_mod = sys.modules["anora_core.security.audit"]
    original_audit = _audit_mod.audit
    try:
        _audit_mod.audit = _a().audit
        _audit_mod.send_security_alert(event)
    finally:
        _audit_mod.audit = original_audit


# ═══════════════════════════════════════════════════════════════════════
# Server Facades
# ═══════════════════════════════════════════════════════════════════════

def ip_allowed(ip: str) -> bool:
    return _auth_ip_allowed(ip, _a().CFG)
