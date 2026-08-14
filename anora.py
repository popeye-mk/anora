import ast
import html
import json
import logging
import logging.handlers
import math
import os
import platform
import random
import re
import shutil
import smtplib
import socket
import sys
import concurrent.futures
import threading
import time
import traceback
import unicodedata
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

import requests
import server as remote_server
from languages.response_translations import localize_response_message

# Import Anora Extensions (Belgium KB, response templates, error recovery, session memory)
try:
    from anora_core.anora_extensions import (
        JarvisCoreEnhanced,
        SessionMemoryStore,
        ResponseTemplate,
        IntegrationService,
        ErrorRecovery,
    )
    EXTENSIONS_AVAILABLE = True
except ImportError:
    EXTENSIONS_AVAILABLE = False

# Import multi-step reasoning (chain-of-thought planning)
try:
    from anora_core.knowledge.reasoning import needs_multistep as _needs_multistep
    from anora_core.knowledge.reasoning import execute_multistep as _execute_multistep
    _REASONING_AVAILABLE = True
except ImportError:
    _REASONING_AVAILABLE = False

# Import Anora shared services (non-breaking — falls back to inline if unavailable)
try:
    from anora_services.ollama_service import generate_local_reply as _svc_generate_local_reply
    from anora_services.ollama_service import generate_local_reply_stream as _svc_generate_local_reply_stream
    from anora_services.ollama_service import classify_intent_with_fallback as _svc_classify_intent
    from anora_services.ollama_service import summarize_conversation_history as _svc_summarize_conversation
    from anora_services.stt_service import listen_voice_once as _svc_listen_voice_once
    from anora_services.tts_service import speak_with_powershell as _svc_speak_with_powershell
    from anora_services.tts_service import get_windows_tts_diagnostics as _svc_get_windows_tts_diagnostics
    from anora_services.voice_io_manager import VoiceIOManager as _SvcVoiceIOManager
    _ANORA_SERVICES_AVAILABLE = True
except ImportError:
    _ANORA_SERVICES_AVAILABLE = False
    _svc_generate_local_reply_stream = None
    _svc_get_windows_tts_diagnostics = None
    _svc_classify_intent = None
    _svc_summarize_conversation = None

# Routing intent constants — canonical source: anora_core.runtime.routing_patterns
from anora_core.runtime.routing_patterns import (
    ROUTING_INTENT_COMMAND as _ROUTING_COMMAND,
    ROUTING_INTENT_QUESTION as _ROUTING_QUESTION,
    ROUTING_INTENT_LEARNING as _ROUTING_LEARNING,
    ROUTING_INTENT_CHITCHAT as _ROUTING_CHITCHAT,
)

# Import Anora config schema — single source of truth for defaults & validation
from anora_core.config.schema import build_defaults as _schema_build_defaults

# Import Anora core modules (extracted utilities)
from anora_core.utils import (
    load_json,
    save_json,
    now_ts,
    data_path,
    request_with_retry,
    _redact_sensitive_audit_data,
    periodic_housekeeping as _utils_periodic_housekeeping,
    defer_json_write,
    flush_deferred_writes as _utils_flush_deferred_writes,
)

from anora_core.resilience import classify_error, ErrorKind, check_ollama_health, ollama_breaker

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_voice_io_manager = None


# Pre-compiled regexes for fast-path routing and chitchat (anora_core.routing_patterns)
from anora_core.runtime.routing_patterns import (
    RE_OPEN_YOUTUBE as _RE_OPEN_YOUTUBE,
    RE_OPEN_PHOTOS as _RE_OPEN_PHOTOS,
    RE_QUERY_DATE as _RE_QUERY_DATE,
    RE_QUERY_TIME as _RE_QUERY_TIME,
    RE_QUERY_MY_NAME as _RE_QUERY_MY_NAME,
    RE_QUERY_YOUR_NAME as _RE_QUERY_YOUR_NAME,
    RE_QUERY_BIRTHDAY as _RE_QUERY_BIRTHDAY,
    RE_QUERY_INTERNET as _RE_QUERY_INTERNET,
    RE_APPROVE_LOCATION as _RE_APPROVE_LOCATION,
    RE_QUERY_WHERE as _RE_QUERY_WHERE,
    FAST_CHITCHAT as _RE_FAST_CHITCHAT,
    CHITCHAT_SHORTCUT as _RE_CHITCHAT_SHORTCUT,
)

# Knowledge resolver: web-context gathering (used by dispatcher via anora._resolver_gather_web_ctx)
from anora_core.knowledge.resolver import (
    gather_question_web_context as _resolver_gather_web_ctx,
)


# Error / diagnostic report logger (extracted to anora_core.reporting)
from anora_core.reporting import report_error, report_warning, _error_logger


# Orchestration facades — thin wrappers injecting CFG and runtime state (Phase 0C.1)
from anora_core.runtime.app_facade import (
    validate_config,
    ensure_safe_folder,
    migrate_legacy_data_files,
    resolve_language_name,
    get_language_profile,
    localized_text,
    current_response_language,
    detect_response_language,
    set_speech_language,
    stt_language_candidates,
    stt_language_candidates_for_session,
    should_enforce_wake_word,
    extract_language_switch_request,
    _maybe_summarize_evicted,
    score_generated_reply_confidence,
    try_local_llm,
    knowledge_cache_load,
    knowledge_cache_get,
    knowledge_cache_set,
    knowledge_cache_count,
    belgium_quick_answer,
    should_try_online_fallback_for_unknown,
    online_quick_answer,
    send_security_alert,
    ip_allowed,
    load_persisted_config,
    save_config_to_file,
    get_config_for_gui,
    CONFIG_FILE,
    CONFIG_PROTECTED_KEYS,
)


# Security bootstrap helpers (extracted to anora_core.security.auth)
from anora_core.security import normalize_pin_value


# ── Build CFG from schema defaults + runtime overlays ─────────────────
# Static defaults come from the schema (single source of truth).
# Dynamic / env-var values are overlaid here at import time.
CFG = _schema_build_defaults()

# Runtime overlays: values that depend on environment variables or functions
from anora_core.config.runtime import apply_runtime_overlays
apply_runtime_overlays(CFG)


DEFAULT_MEMORY_FACTS = {
    "location_access_approved": False,
}




_last_bot_reply: List[Optional[str]] = [None]  # deduplication guard

# Thread-local state containers extracted to anora_core/request_context.py
from anora_core.runtime.request_context import _ThreadLocalSlot, RequestContext


# Single thread-local slot that carries the current RequestContext.
# The old _active_typed_input and _active_response_language slots are gone;
# all per-request state now lives in this one object.
_active_request_context: _ThreadLocalSlot = _ThreadLocalSlot(None)
# Session-level language cache: persists across handle_command calls, only reset on explicit language switch
_session_language_cache = _ThreadLocalSlot(None)


def _active_ctx() -> RequestContext:
    """Return the RequestContext for the current thread, or a no-op default."""
    ctx = _active_request_context[0]
    return ctx if isinstance(ctx, RequestContext) else RequestContext()








from anora_core.memory import (  # Use memory package facade for stable public API imports.
    FACT_PATTERNS,
    SENSITIVE_HINTS,
    add_pending_fact,
    approve_pending,
    clear_pending_facts,
    clean_pending_facts,
    list_pending,
    propose_facts_from_text,
    reject_pending,
)


from anora_core.workflow.approval import (
    approval_risk,
    require_approval,
    conversation_add,
    conversation_get,
    conversation_summary_get,
    conversation_summary_set,
)

import anora_core.security as _security

audit = _security.audit
security_alert_config_status = _security.security_alert_config_status
trim_audit_log = _security.trim_audit_log





from anora_core.memory import (
    clear_memory_store,
    memory_all,
    ensure_default_memory_facts,
    load_language_preference,
    memory_get,
    initialize_semantic_memory_index,
    memory_set,
    memory_set_many,
    memory_semantic_search,
    is_location_access_enabled,
    set_location_access_enabled,
    get_location_for_personalization,
    memory_forget,
    export_memory_text,
    validate_critical_memory_files,
    episodic_add,
    episodic_all,
    episodic_recent,
    episodic_search,
    procedural_all,
    procedural_get,
    procedural_set,
    procedural_delete,
    procedural_search,
    memory_query_all_stores,
)

from anora_core.workflow.notes import (
    notes_all,
    add_note,
    note_delete,
    note_search,
    summarize_text_basic,
)

from anora_core.workflow.task_management import (
    task_add,
    task_done,
    task_delete,
    task_clear_done,
    task_list,
    parse_natural_reminder,
    reminder_add,
    reminder_add_once,
    reminder_list,
    reminder_delete,
    reminder_poll_loop,
)

from anora_core.knowledge import (
    wiki_summary,
    wiki_summary_for_language,
    web_search,
    scrape_page_text,
    web_search_with_snippets,
    gather_web_context,
    CommandResult,
)

from anora_core.voice import (
    Speaker,
    VoiceResult,
    accepted_wake_words,
    get_tts_diagnostics,
    listen_voice_once,
    strip_wake_word_prefix,
)

from anora_core.knowledge import (
    QUESTION_PREFIXES,
    TECH_TERM_EXPANSIONS,
    TRANSLATION_LANGUAGE_CODES,
    COMMAND_LIKE_PREFIXES,
    looks_like_question,
    normalize_query_text,
    normalize_cache_key,
    normalize_intent_text,
    tokenize_query_text,
    best_belgium_topic_match,
    extract_subject_from_prompt,
    build_query_variants,
    best_belgium_official_link,
    translate_text,
    should_machine_translate_message,
)

from anora_core.knowledge.belgium_scoring import (
    _belgium_scoring_tokens,
    _belgium_topic_score,
)

from anora_core.knowledge.belgium_kb import (
    BELGIUM_CONTEXT_TOKENS,
    BELGIUM_SCORING_STOPWORDS,
    BELGIUM_OFFICIAL_LINKS,
    get_belgium_kb_content,
)



from anora_core.skill_registry import SkillRegistry, auto_discover_skills

SkillFn = Callable[[str, Speaker], CommandResult]

REG = SkillRegistry()

# Session recording extracted to anora_core.session
from anora_core.runtime.session import init_session_store, record_session_turn
init_session_store(EXTENSIONS_AVAILABLE, cfg=CFG, audit_cb=audit)

import atexit as _atexit
_atexit.register(_utils_flush_deferred_writes)


from anora_core.skills_module import (
    make_skill_help,
    make_skill_calc,
    make_skill_convert,
    try_answer_math_text,
)

skill_help = make_skill_help(
    best_belgium_topic_match, online_quick_answer, localized_text, REG, CommandResult,
)
skill_calc = make_skill_calc(CommandResult)
skill_convert = make_skill_convert(CommandResult)

# Auto-discover skill plugins from skills/ directory.
_skills_dir = os.path.join(BASE_DIR, "skills")
_discovered = auto_discover_skills(REG, _skills_dir)
if _discovered:
    print(f"[SKILLS] Auto-discovered {_discovered} skills from plugins.")

if TYPE_CHECKING:
    # Stubs for skills auto-registered via skills/ plugins.
    def skill_location(args: str, speaker: Speaker) -> CommandResult: ...
    def skill_whereami(args: str, speaker: Speaker) -> CommandResult: ...
    def skill_weather(args: str, speaker: Speaker) -> CommandResult: ...
    def skill_belgium(args: str, speaker: Speaker) -> CommandResult: ...
    def skill_belgiumlink(args: str, speaker: Speaker) -> CommandResult: ...

# --- Help ---
REG.register("help", skill_help, aliases=[
    "?", "commands", "what can you do", "help me", "what can i say",
    "what are your commands", "list commands", "show commands",
    "help", "help mij", "toon commandos", "wat kun je doen",
    "aide", "aide moi", "montre les commandes", "que peux tu faire",
])

# --- Entertainment: joke, quote, story, dice, flip registered via skills/entertainment.py ---

# --- Web and search: open, search, wiki registered via skills/web_navigation.py ---
# --- Info: ask, calculator, ollama, define, news registered via skills/info.py ---

# --- Music and video: youtube, photos, spotify, playspotify, playmusic registered via skills/web_navigation.py ---

# --- Memory and learning: remember, learn, autolearn, correct, recall, forget,
# memory, exportmemory, learned, whois, clearmemory registered via skills/memory_skills.py ---
# --- Approval: pending, approve, reject, cleanpending registered via skills/approval.py ---
# --- Notes: note, notes, summarize, searchnotes, deletenote registered via skills/notes.py ---
# --- Tasks and reminders: taskadd, tasks, taskdone, taskdelete, clearcompleted,
# remind, reminders, reminderdelete registered via skills/tasks.py ---
# --- Conversation: history, repeat, language registered via skills/conversation.py ---
# --- System diagnostics: status, doctor, voicediag, securitytest registered via skills/system_diag.py ---
# Expose skill_securitytest for backward-compatible test patching.
try:
    from skills.system_diag import skill_securitytest
except Exception:
    pass

# --- Voice and sound ---
# --- Voice: mute, unmute registered via skills/voice_sound.py ---
# --- Language: registered via skills/conversation.py ---
# --- Voice: mute, unmute, volumeup, volumedown, volumemute registered via skills/voice_sound.py ---
# --- Time/date: time, date, timer, stopwatch registered via skills/time_date.py ---

# --- Math: calc, convert (loaded from anora_core/skills_module.py) ---
REG.register("calc", skill_calc, aliases=[
    "calculate", "math", "solve", "how much is", "what is", "work out",
])
REG.register("convert", skill_convert, aliases=[
    "conversion", "convert units", "how much is in",
])

# --- Location, weather: auto-registered via skills/location_weather.py ---

# --- System and network ---
# --- Download knowledge ingestion: auto-registered via skills/ingest.py ---

# --- System: sysinfo, ping, ip, speedtest registered via skills/system_network.py ---
# --- System diagnostics: doctor, status, voicediag, securitytest registered via skills/system_diag.py ---


# --- Belgium: auto-registered via skills/belgian_life.py ---


# Command dispatch logic extracted to anora_core/dispatcher.py (Phase G4)
from anora_core.runtime.dispatcher import handle_command  # noqa: E402


# Wake-word listener extracted to anora_core/voice/wake_listener.py
from anora_core.voice.wake_listener import wake_word_listener_loop as _wake_listener_impl


def wake_word_listener_loop(speaker: Speaker, stop_event: threading.Event) -> None:
    _wake_listener_impl(
        speaker, stop_event, CFG, accepted_wake_words, listen_voice_once,
        _voice_io_manager, handle_command, localized_text, propose_facts_from_text,
        looks_like_question, audit,
    )


REMOTE_HTML = open(
    os.path.join(BASE_DIR, "data", "console.html"), encoding="utf-8"
).read()



# Server auth classes extracted to anora_core/security/auth.py
from anora_core.security import (
    RateLimiter,
    SessionApprovalCache,
    TokenManager,
    start_remote_server as _server_auth_start_remote,
)

RATE = RateLimiter()
SESSION_APPROVALS = SessionApprovalCache()
TOKENS = TokenManager()


def start_remote_server(speaker: Speaker) -> None:
    _server_auth_start_remote(
        speaker, CFG, REMOTE_HTML, normalize_pin_value, ip_allowed,
        RATE, TOKENS, SESSION_APPROVALS, audit, require_approval,
        handle_command, localized_text, send_security_alert,
        get_config_for_gui, save_config_to_file,
    )





# Entry point extracted to anora_core/startup.py
from anora_core.runtime.startup import run_main as main


if __name__ == "__main__":
    main()

