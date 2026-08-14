"""
Anora Command Dispatcher
========================

Main command dispatch loop extracted from anora.py (Phase G4).

Routes user input through:
1. Wake-word validation
2. Language switch detection
3. Deterministic regex fast-paths (date, time, open, location, etc.)
4. Fast chitchat matching (instant template responses)
5. Lightweight chitchat shortcut (skip LLM classification)
6. LLM intent classification + parallel web prefetch
7. Intent branches: COMMAND, LEARNING, CHITCHAT, QUESTION
8. Multi-step reasoning, web-grounded LLM, confidence scoring

Dependencies (lazy-imported from anora at call time to avoid circular imports):
- CFG, REG, audit, handle_command helpers, various wrappers
"""

import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from anora_core.conversation.chaining import detect_multi_action, execute_skill_chain
from anora_core.conversation.context_stitching import stitch_context, StitchResult
from anora_core.conversation.disambiguation import (
    needs_disambiguation,
    build_disambiguation_prompt,
)
from anora_core.conversation.references import resolve_references
from anora_core.runtime.coordinator_orchestration import try_coordinator_route as _try_coordinator_route
from anora_core.workflow.approval import conversation_add, conversation_get
from anora_core.knowledge.answer_scoring import (
    is_clarification as _is_clarification,
    score_and_refine_answer as _score_and_refine_answer,
    unwrap_clarification as _unwrap_clarification,
)
from anora_core.knowledge.question_classifier import classify_question as _classify_question
from anora_core.knowledge.belgium_kb import BELGIUM_CONTEXT_TOKENS
from anora_core.knowledge.belgium_scoring import _belgium_scoring_tokens
from anora_core.knowledge.query import (
    looks_like_question,
    normalize_intent_text,
)
from anora_core.knowledge.web import CommandResult
from anora_core.reporting import report_error
from anora_core.resilience import classify_error
from anora_core.runtime.fast_paths import try_fast_path as _try_fast_path
from anora_core.runtime.parallel import classify_and_prefetch as _classify_and_prefetch
from anora_core.runtime.routing_patterns import (
    ROUTING_INTENT_COMMAND as _ROUTING_COMMAND,
    ROUTING_INTENT_QUESTION as _ROUTING_QUESTION,
    ROUTING_INTENT_LEARNING as _ROUTING_LEARNING,
    ROUTING_INTENT_CHITCHAT as _ROUTING_CHITCHAT,
)
from anora_core.profile.query_adaptation import QueryAdaptation, adapt_for_query
from anora_core.profile.store import UserProfileStore
from anora_core.runtime.post_dispatch import finalize_response as _finalize_response
from anora_core.voice.operations import Speaker, strip_wake_word_prefix
from languages.response_translations import localize_response_message


# ---------------------------------------------------------------------------
# Runtime dependency accessors (avoid circular import at module load time)
# ---------------------------------------------------------------------------

def _anora():
    """Lazy import of anora module — cached after first call per thread."""
    import anora
    return anora


_profile_store_instance: list = [None]


def _get_profile_store() -> UserProfileStore:
    """Lazy-init a single UserProfileStore for language tracking."""
    if _profile_store_instance[0] is None:
        _profile_store_instance[0] = UserProfileStore()
    return _profile_store_instance[0]


def _cfg():
    return _anora().CFG


def _reg():
    return _anora().REG


def _audit(event: dict) -> None:
    _anora().audit(event)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Static mapping from skill name → agent domain.  Used by the eval
# harness to measure routing accuracy.  Keeps the mapping in one place
# so dispatcher and eval stay in sync.
_SKILL_TO_AGENT: Dict[str, str] = {}

def _build_skill_agent_map() -> Dict[str, str]:
    """Lazily build a skill-name → agent-id mapping from skill modules."""
    if _SKILL_TO_AGENT:
        return _SKILL_TO_AGENT

    _FILE_TO_AGENT: Dict[str, str] = {
        "memory_skills": "memory",
        "tasks": "workflow",
        "notes": "workflow",
        "routines": "workflow",
        "approval": "workflow",
        "emergency": "safety",
        "scam_check": "safety",
        "care": "care",
        "family": "care",
        "health": "health",
        "smart_home": "smart_home",
        "network_admin": "network",
        "system_network": "network",
        "privacy": "privacy",
        "conversation": "conversation",
        "info": "knowledge",
        "belgian_life": "knowledge",
        "location_weather": "knowledge",
        "entertainment": "knowledge",
        "time_date": "knowledge",
        "web_navigation": "knowledge",
        "documents": "knowledge",
        "file_search": "knowledge",
        "ingest": "knowledge",
        "user_admin": "profile",
        "system_diag": "knowledge",
        "voice_sound": "knowledge",
        "clipboard": "knowledge",
        "macros": "workflow",
        "guardian": "safety",
        "self_evolving": "knowledge",
    }

    # Per-skill overrides: skills whose *file* placement doesn't match their
    # semantic agent, plus skills that don't live in skills/ at all.
    _SKILL_OVERRIDES: Dict[str, str] = {
        # personalization skills live in conversation.py but belong to profile
        "set_tone": "profile",
        "set_expertise": "profile",
        "language": "profile",
        # defined in skills_module.py (exec'd into anora globals, not skills/)
        "calc": "knowledge",
        "convert": "knowledge",
        "help": "knowledge",
    }

    import os, importlib.util, sys, re
    skills_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "skills")
    if not os.path.isdir(skills_dir):
        return _SKILL_TO_AGENT
    for filename in os.listdir(skills_dir):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        module_key = filename[:-3]
        agent = _FILE_TO_AGENT.get(module_key, "")
        if not agent:
            continue
        module_name = f"skills.{module_key}"
        mod = sys.modules.get(module_name)
        if mod is None:
            continue  # only map skills already loaded at runtime
        for entry in getattr(mod, "SKILLS", []):
            name = (entry.get("name") or "").strip().lower()
            if name:
                _SKILL_TO_AGENT[name] = agent
    # Apply per-skill overrides last so they win over file-level mapping and
    # also cover skills that aren't defined under skills/ at all.
    _SKILL_TO_AGENT.update(_SKILL_OVERRIDES)
    return _SKILL_TO_AGENT


def _infer_agent_from_skill(skill_name: str) -> str:
    """Return the agent domain for *skill_name*, or empty string."""
    m = _build_skill_agent_map()
    return m.get((skill_name or "").strip().lower(), "")

def _gather_question_web_context(
    text: str, response_language: str,
) -> Tuple[Optional[str], Optional[str]]:
    # E+7.0b: hard-block web search at the source during eval runs
    from anora_core.knowledge.web import _is_eval_mode
    if _is_eval_mode():
        return None, None
    a = _anora()
    return a._resolver_gather_web_ctx(
        text, response_language, a.CFG, a.online_quick_answer, a.memory_semantic_search,
    )


def _wrap_result(result: CommandResult, response_language: str) -> CommandResult:
    """Localize a CommandResult and record it in conversation history."""
    if result.message:
        localized = localize_response_message(result.message, response_language)
        conversation_add("assistant", localized)
        return CommandResult(result.ok, localized, agent_id=result.agent_id, skill_id=result.skill_id)
    return result


def _run_skill_safe(skills: Dict, skill_name: str, args: str, speaker: Speaker) -> CommandResult:
    """Execute a registered skill with error handling and RBAC check."""
    # ── Role-based access control (Phase 7A.3) ────────────────────────
    try:
        from anora_core.users.access_guard import check_skill_access
        allowed, reason = check_skill_access(skill_name)
        if not allowed:
            _audit({"type": "skill_blocked", "skill": skill_name, "reason": reason})
            return CommandResult(False, reason)
    except Exception as _guard_exc:
        # Fail-open: a broken access guard must never block skills — but surface
        # it, since silently bypassing access control is a real security signal.
        report_error("ACCESS_GUARD",
                     f"skill access check failed (failing open) for '{skill_name}'",
                     exc=_guard_exc)
    # ──────────────────────────────────────────────────────────────────
    try:
        result = skills[skill_name](args, speaker)
        result.skill_id = result.skill_id or skill_name
        result.agent_id = result.agent_id or _infer_agent_from_skill(skill_name)
        return result
    except Exception as exc:
        err_kind = classify_error(exc)
        report_error("SKILL", f"skill '{skill_name}' crashed ({err_kind.value}) on input: {args!r}", exc=exc)
        _audit({"type": "skill_error", "skill": skill_name, "error": str(exc), "kind": err_kind.value})
        return CommandResult(
            False,
            "Something went wrong running that command. The error has been logged.",
            skill_id=skill_name,
            agent_id=_infer_agent_from_skill(skill_name),
        )


# ---------------------------------------------------------------------------
# Intent branch handlers
# ---------------------------------------------------------------------------

def _handle_command_intent(
    a: Any,
    text: str,
    speaker: Speaker,
    llm_intent: Dict[str, Any],
    gui_fast: bool,
    on_chunk: Optional[Callable[[str], None]],
    sub_intent: str,
    response_language: str,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> Tuple[CommandResult, str]:
    """Handle COMMAND-routed requests: LLM-suggested skill → polite-strip → LLM fallback.

    Returns (result, intent_name).
    """
    REG = a.REG
    intent = "command"

    # Use LLM-suggested skill if the classifier provided one.
    suggested = llm_intent.get("suggested_skill", "")
    if suggested and suggested in REG.skills:
        return _run_skill_safe(REG.skills, suggested, text, speaker), suggested

    # Second-pass command resolution for polite phrasing.
    relaxed = re.sub(
        r"^(?:please\s+)?(?:can|could|would|will)\s+you\s+",
        "",
        text,
        flags=re.I,
    ).strip()
    relaxed = re.sub(
        r"^(?:please\s+)?(?:i\s+(?:want|need)\s+you\s+to|help\s+me\s+to)\s+",
        "",
        relaxed,
        flags=re.I,
    ).strip()
    relaxed = re.sub(
        r"\s+(?:please|for me|right now|now|asap)$",
        "",
        relaxed,
        flags=re.I,
    ).strip()

    fallback_skill, fallback_args = REG.resolve(relaxed)
    if fallback_skill:
        return _run_skill_safe(REG.skills, fallback_skill, fallback_args, speaker), fallback_skill

    # No skill matched — ask the LLM to handle it conversationally.
    cmd_reply = a.try_local_llm(
        text,
        response_language=response_language,
        fast_mode=bool(gui_fast),
        on_chunk=on_chunk,
        web_context=None,
        llm_sub_intent=sub_intent,
        expertise_level=expertise_level,
        tone_level=tone_level,
    )
    if cmd_reply:
        return CommandResult(True, cmd_reply, agent_id="conversation"), intent

    return CommandResult(
        True,
        "I understood this as a command, but I couldn't map it to a known action yet. "
        "Try rephrasing with a direct verb like open, search, remind, or play.",
        agent_id="conversation",
    ), intent


def _handle_question_intent(
    a: Any,
    text: str,
    CFG: Dict[str, Any],
    llm_intent: Dict[str, Any],
    sub_intent: str,
    prefetch_web: Optional[Tuple[Optional[str], Optional[str]]],
    response_language: str,
    gui_fast: bool,
    on_chunk: Optional[Callable[[str], None]],
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
) -> CommandResult:
    """Handle QUESTION-routed requests: Belgium KB → math → multistep → web-grounded LLM.

    Encapsulates the entire knowledge-retrieval pipeline so the main
    dispatcher stays flat and this block can later be replaced by a
    knowledge agent.
    """
    # --- Question sub-classification (fine-grained answer strategy) ---
    q_category = _classify_question(text, sub_intent=sub_intent)

    # --- Belgium KB context (injected into LLM prompt, not returned directly) ---
    q_tokens = set(_belgium_scoring_tokens(text or ""))
    should_check_belgium = bool(
        q_tokens.intersection(BELGIUM_CONTEXT_TOKENS)
        or q_category.category == "location"
    )

    belgium_kb_ctx: Optional[str] = None
    if should_check_belgium:
        belgium_kb_ctx = a.belgium_quick_answer(text, response_language)

    # --- Simple math (prioritised for calculation category) ---
    if q_category.category == "calculation":
        math_answer = a.try_answer_math_text(text)
        if math_answer:
            return CommandResult(True, math_answer, agent_id="knowledge")

    # --- Personal questions: try memory-first shortcut ---
    if q_category.category == "personal":
        mem_snippets = a.memory_semantic_search(text, top_k=3) if hasattr(a, "memory_semantic_search") else []
        if mem_snippets:
            mem_ctx = "; ".join(str(s) for s in mem_snippets[:3])
            personal_answer = a.try_local_llm(
                text,
                response_language=response_language,
                fast_mode=bool(gui_fast),
                on_chunk=on_chunk,
                web_context=None,
                llm_sub_intent=sub_intent,
                belgium_kb_context=belgium_kb_ctx,
                expertise_level=expertise_level,
                tone_level=tone_level,
            )
            if personal_answer:
                a.knowledge_cache_set(text, personal_answer, response_language)
                return CommandResult(True, personal_answer, agent_id="knowledge")

    # --- Simple math (non-calculation questions) ---
    if q_category.category != "calculation":
        math_answer = a.try_answer_math_text(text)
        if math_answer:
            return CommandResult(True, math_answer, agent_id="knowledge")

    # --- Multi-step reasoning for complex queries ---
    _multistep_answer = None
    if (
        a._REASONING_AVAILABLE
        and a._ANORA_SERVICES_AVAILABLE
        and a._needs_multistep(text, CFG, sub_intent=sub_intent, intent_confidence=float(llm_intent.get("confidence", 0)))
    ):
        active_lang = a.resolve_language_name(
            response_language or a.current_response_language()
        ) or "english"
        try:
            _multistep_answer = a._execute_multistep(
                text,
                CFG,
                a.conversation_get(),
                a.load_json,
                a.audit,
                response_language=active_lang,
                generate_reply_fn=a._svc_generate_local_reply,
                on_chunk=on_chunk,
            )
        except Exception as _ms_exc:
            report_error("MULTISTEP", f"reasoning failed for: {text[:120]!r}", exc=_ms_exc)

    if _multistep_answer:
        a.knowledge_cache_set(text, _multistep_answer, response_language)
        return CommandResult(True, _multistep_answer, agent_id="knowledge")

    # --- Web-grounded LLM flow (standard single-shot) ---
    # For factual/location questions, eagerly fetch web context when the
    # online-fallback gate allows it (web-first is the preferred strategy).
    if prefetch_web is not None:
        online_answer, web_ctx = prefetch_web
    else:
        online_answer = None
        web_ctx = None
        if a.should_try_online_fallback_for_unknown(text):
            online_answer, web_ctx = _gather_question_web_context(
                text, response_language
            )

    if online_answer and not CFG.get("local_llm_enabled", False):
        # No LLM available — fall back to raw Belgium KB if we have it
        if belgium_kb_ctx:
            if CFG.get("source_attribution_enabled", True):
                return CommandResult(True, f"{belgium_kb_ctx} [belgium-kb]", agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)
            return CommandResult(True, belgium_kb_ctx, agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)
        if CFG.get("source_attribution_enabled", True):
            return CommandResult(True, f"{online_answer} [web]", agent_id="knowledge")
        return CommandResult(True, online_answer, agent_id="knowledge")

    llm_web_ctx = web_ctx or None
    if online_answer and not web_ctx:
        llm_web_ctx = f"Web search results:\n[1] Quick answer: {online_answer}"

    llm_answer = a.try_local_llm(
        text,
        response_language=response_language,
        fast_mode=bool(gui_fast),
        on_chunk=on_chunk,
        web_context=llm_web_ctx,
        llm_sub_intent=sub_intent,
        belgium_kb_context=belgium_kb_ctx,
        expertise_level=expertise_level,
        tone_level=tone_level,
    )
    if llm_answer:
        llm_answer = _score_and_refine_answer(
            text,
            llm_answer,
            CFG,
            response_language=response_language,
            had_web_context=bool(llm_web_ctx),
            gather_web_fn=_gather_question_web_context,
            llm_fn=a.try_local_llm,
            score_fn=a.score_generated_reply_confidence,
            audit_fn=_audit,
            resolve_language_name_fn=a.resolve_language_name,
            current_response_language_fn=a.current_response_language,
            belgium_kb_ctx=belgium_kb_ctx,
            expertise_level=expertise_level,
            tone_level=tone_level,
            gui_fast=bool(gui_fast),
            on_chunk=on_chunk,
            llm_sub_intent=sub_intent,
            should_try_online_fn=a.should_try_online_fallback_for_unknown,
            has_source_evidence=bool(llm_web_ctx or belgium_kb_ctx),
        )

        if _is_clarification(llm_answer):
            return CommandResult(True, _unwrap_clarification(llm_answer), agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)

        a.knowledge_cache_set(text, llm_answer, response_language)
        return CommandResult(True, llm_answer, agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)

    if online_answer:
        if CFG.get("source_attribution_enabled", True):
            return CommandResult(True, f"{online_answer} [web]", agent_id="knowledge")
        return CommandResult(True, online_answer, agent_id="knowledge")

    # Fallback: return raw Belgium KB answer when the LLM is unavailable
    if belgium_kb_ctx:
        if CFG.get("source_attribution_enabled", True):
            return CommandResult(True, f"{belgium_kb_ctx} [belgium-kb]", agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)
        return CommandResult(True, belgium_kb_ctx, agent_id="knowledge", belgium_kb_context=belgium_kb_ctx)

    return CommandResult(
        True,
        "I couldn't find a clear answer to that. "
        "Could you rephrase or give me a bit more detail?",
        agent_id="knowledge",
    )


# ---------------------------------------------------------------------------
# Main dispatch
# ---------------------------------------------------------------------------

def handle_command(
    raw_text: str,
    speaker: Speaker,
    typed_input: bool = False,
    bypass_wake_word: bool = False,
    gui_fast: bool = False,
    on_chunk: Optional[Callable[[str], None]] = None,
    request_context: Optional[Dict[str, Any]] = None,
) -> CommandResult:
    a = _anora()
    CFG = a.CFG
    REG = a.REG
    text = (raw_text or "").strip()

    # Ignore assistant echo/log lines that can be picked up by the listener.
    lowered_text = text.lower()
    if (
        lowered_text.startswith(f"{str(CFG.get('assistant_name', 'anora')).lower()}:")
        or lowered_text.startswith("> [tts ok]")
        or lowered_text.startswith("[tts ok]")
    ):
        return CommandResult(True, "")

    # Some shells/pastes include a leading prompt marker.
    if text.startswith(">"):
        text = text.lstrip(">").strip()

    response_language = a.detect_response_language(text, typed_input=typed_input)
    previous_ctx = a._active_request_context[0]
    req_user_id = (request_context or {}).get("user_id", "default")
    a._active_request_context[0] = a.RequestContext(
        typed_input=typed_input,
        response_language=response_language,
        user_id=req_user_id,
        client_data=request_context or {},
    )

    # G5.3: Per-query profile adaptation (D2 language, D3 expertise,
    # D4 tone, B5 reasoning chain confirm/discard).
    _adapt = adapt_for_query(
        text, response_language, _get_profile_store(), _audit, CFG,
        typed_input=typed_input,
    )
    _effective_expertise = _adapt.effective_expertise
    _effective_tone = _adapt.effective_tone

    try:
        if not text:
            return CommandResult(False, localize_response_message("Say something.", response_language))

        # Run fact-learning off the hot path so it doesn't delay TTFB on mobile.
        threading.Thread(target=a.propose_facts_from_text, args=(text,), daemon=True).start()
        evicted = conversation_add("user", text)

        # Summarize evicted conversation entries in the background so the
        # running summary stays up-to-date without blocking the response.
        if evicted:
            threading.Thread(
                target=a._maybe_summarize_evicted, args=(evicted,), daemon=True
            ).start()

        if a.should_enforce_wake_word(typed_input=typed_input, bypass_wake_word=bypass_wake_word):
            is_wake, stripped = strip_wake_word_prefix(text)
            if not is_wake:
                return CommandResult(True, localize_response_message("Listening.", response_language))
            text = stripped
            if not text:
                return CommandResult(True, localize_response_message("Yes?", response_language))
        else:
            # Typed / bypass input: still strip wake-word prefix if present (not required, just tolerated).
            _is_wake, _stripped = strip_wake_word_prefix(text)
            if _is_wake:
                text = _stripped or text

        # --- B3.2: Panic detection — highest priority interception --------
        # Runs on EVERY utterance (voice + web console) before any skill
        # routing, coordinator, or LLM classification.  A matching panic
        # word triggers the associated emergency protocol immediately.
        if CFG.get("panic_detection_enabled", True):
            from anora_core.safety.panic import check_panic_trigger, DEFAULT_CONFIG_PATH as _PANIC_CFG_PATH
            _panic_protocol = check_panic_trigger(text, _PANIC_CFG_PATH)
            if _panic_protocol is not None:
                from skills.emergency import _get_manager as _get_emergency_manager
                _panic_mgr = _get_emergency_manager()
                _panic_result = _panic_mgr.trigger(_panic_protocol)
                _audit({"type": "panic_trigger", "protocol": _panic_protocol, "input": text[:200]})
                if _panic_result.get("ok"):
                    return CommandResult(
                        True,
                        f"Emergency protocol '{_panic_protocol}' activated. "
                        f"{_panic_result.get('steps_executed', 0)} steps executed.",
                        agent_id="safety",
                    )
                return CommandResult(
                    False,
                    f"Emergency protocol failed: {_panic_result.get('error', 'unknown error')}",
                    agent_id="safety",
                )

        language_request = a.extract_language_switch_request(text)
        if language_request:
            _lang_skill = REG.skills.get("language")
            if _lang_skill:
                _lang_result = _lang_skill(language_request, speaker)
                _lang_result.agent_id = _lang_result.agent_id or "profile"
                _lang_result.skill_id = _lang_result.skill_id or "language"
                return _wrap_result(_lang_result, response_language)

        # --- F2: Multi-action chaining ------------------------------------
        # Split compound queries ("X and then Y") into sequential actions.
        # Each action is dispatched individually; the prior step's output
        # is available as context for the next step.
        _actions = detect_multi_action(text)
        if len(_actions) > 1:
            _audit({"type": "multi_action_chain", "action_count": len(_actions), "actions": [a_[:120] for a_ in _actions]})

            def _chain_dispatch(action_text: str, **kwargs: Any) -> CommandResult:
                """Dispatch a single action within a skill chain."""
                return handle_command(
                    action_text,
                    speaker,
                    typed_input=typed_input,
                    bypass_wake_word=True,
                    gui_fast=gui_fast,
                    on_chunk=on_chunk,
                    request_context=request_context,
                )

            chain_result = execute_skill_chain(_actions, _chain_dispatch)
            combined = CommandResult(chain_result.ok, chain_result.message,
                                    agent_id=getattr(chain_result, 'agent_id', '') or "conversation",
                                    skill_id=getattr(chain_result, 'skill_id', '') or "")
            return _wrap_result(combined, response_language)

        # Deterministic routing for date/time prompts runs BEFORE pronoun
        # resolution so that fixed phrases like "what time is it" are not
        # broken by the pronoun expander matching "it".
        normalized_text = normalize_intent_text(text)

        # --- Fast-path: deterministic regex + instant chitchat (G5.1) -----
        _fast_result = _try_fast_path(
            text, normalized_text, REG, CFG, speaker, response_language,
            try_local_llm_fn=a.try_local_llm,
            on_chunk=on_chunk,
            expertise_level=_effective_expertise,
            tone_level=_effective_tone,
        )
        if _fast_result is not None:
            return _fast_result

        # --- Pronoun / follow-up resolution v2 (Step 4.1) ----------------
        # Expand vague references ("it", "that", "and tomorrow?") using
        # the last 5 conversation turns *before* LLM classification so
        # downstream consumers see a resolved query.  When the reference
        # is ambiguous across turns, ask the user to clarify.
        _conv_history = conversation_get()
        _stitch = stitch_context(text, _conv_history, max_turns=5, language=response_language)
        if _stitch.needs_clarification:
            # Guard: a direct skill match means the "reference word" is part of
            # the command itself ("Onthoud DAT mijn...", "Is DIT bericht een
            # scam?", "There's a fire..."), not an ambiguous back-reference.
            # Asking "what do you mean?" here misroutes real commands — and for
            # emergency phrases it is outright dangerous. Only clarify when no
            # skill claims the text as-is.
            _direct_skill, _ = REG.resolve(text)
            if _direct_skill:
                _audit({"type": "context_stitch_skipped_direct_skill",
                        "query": text[:200], "skill": _direct_skill})
                _stitch = None  # command stands as-is; no reference rewriting
            else:
                _audit({"type": "context_stitch_ambiguous", "query": text[:200],
                         "prompt": _stitch.clarification_prompt[:200]})
                return _finalize_response(
                    CommandResult(True, _stitch.clarification_prompt, agent_id="conversation"),
                    text, "clarification", response_language,
                    a._last_bot_reply, a.resolve_language_name,
                    cfg=CFG,
                )
        if _stitch is not None and _stitch.was_resolved:
            text = _stitch.resolved_query
        elif _stitch is not None:
            # Fall back to original resolve_references for edge cases
            text = resolve_references(text, _conv_history)

        # --- H7: Coordinator-first orchestration --------------------------
        # Let domain agents (workflow, memory, profile) and the
        # sequential conversation→knowledge pipeline handle the request
        # before falling back to the heavier LLM classifier.
        _coord_result = _try_coordinator_route(
            text,
            response_language=response_language,
            effective_expertise=_effective_expertise,
            effective_tone=_effective_tone,
            typed_input=typed_input,
            gui_fast=gui_fast,
            on_chunk=on_chunk,
        )
        if _coord_result is not None:
            return _finalize_response(
                _coord_result, text, "coordinator", response_language,
                a._last_bot_reply, a.resolve_language_name,
                cfg=CFG,
            )

        # --- LLM Intent Classification + Speculative Web Prefetch (G5.5) ---
        _is_likely_question = (
            looks_like_question(text)
            and a.should_try_online_fallback_for_unknown(text)
        )
        _skill_catalog = REG.get_skill_catalog() if hasattr(REG, "get_skill_catalog") else None
        _llm_intent, _prefetch_web = _classify_and_prefetch(
            text, CFG,
            classify_fn=a._svc_classify_intent,
            web_fn=_gather_question_web_context,
            response_language=response_language,
            is_likely_question=_is_likely_question,
            audit_fn=a.audit,
            skill_catalog=_skill_catalog,
        )

        _routing = _llm_intent.get("intent", "")
        _sub_intent = _llm_intent.get("sub_intent", "")

        # Attempt direct skill resolution BEFORE disambiguation so
        # registered commands like "status", "autolearn", "cleanpending"
        # are never blocked by a low-confidence classifier result.
        skill_name, args = REG.resolve(text)

        # --- Disambiguation check (E+3.3) --------------------------------
        # Only consider disambiguation when no direct skill match exists.
        if not skill_name:
            _llm_confidence = _llm_intent.get("confidence", 0.0)
            _top_candidates = REG.resolve_top_candidates(text) if hasattr(REG, "resolve_top_candidates") else []
            _is_eval = bool((request_context or {}).get("eval_mode", False))
            if needs_disambiguation(
                _llm_confidence,
                _top_candidates,
                cfg=CFG,
                eval_mode=_is_eval,
            ):
                from anora_core.runtime.app_facade import localized_text as _lt
                _disam_msg = build_disambiguation_prompt(
                    _top_candidates, response_language, _lt,
                )
                _audit({"type": "disambiguation", "confidence": _llm_confidence,
                        "candidates": [(c, s) for c, s in _top_candidates]})
                return CommandResult(True, _disam_msg, agent_id="conversation")

        intent = skill_name or "unknown"
        if skill_name:
            result = _run_skill_safe(REG.skills, skill_name, args, speaker)
        else:
            intent = _routing or "unknown"

            _audit({
                "type": "intent_routing",
                "routing": _routing,
                "sub_intent": _sub_intent,
                "source": _llm_intent.get("source", "none"),
                "confidence": _llm_intent.get("confidence", 0),
            })

            if _routing == _ROUTING_COMMAND:
                result, intent = _handle_command_intent(
                    a, text, speaker, _llm_intent, gui_fast, on_chunk,
                    _sub_intent, response_language,
                    expertise_level=_effective_expertise,
                    tone_level=_effective_tone,
                )

            elif _routing == _ROUTING_LEARNING:
                _learn_outcomes = a.propose_facts_from_text(text)
                from anora_core.memory.fact_extraction import describe_learning_outcomes
                _learn_msg = describe_learning_outcomes(_learn_outcomes or [])
                result = CommandResult(
                    True,
                    _learn_msg or "Understood. I extracted learnable details. Say 'pending' to review them or 'autolearn on' to save automatically.",
                    agent_id="memory",
                )

            elif _routing == _ROUTING_CHITCHAT:
                chat_reply = a.try_local_llm(
                    text,
                    response_language=response_language,
                    fast_mode=bool(gui_fast),
                    on_chunk=on_chunk,
                    web_context=None,
                    llm_sub_intent=_sub_intent,
                    expertise_level=_effective_expertise,
                    tone_level=_effective_tone,
                )
                if chat_reply:
                    result = CommandResult(True, chat_reply, agent_id="conversation")
                else:
                    result = CommandResult(True, "Hi. I am here with you. What would you like to talk about?", agent_id="conversation")

            else:
                result = _handle_question_intent(
                    a, text, CFG, _llm_intent, _sub_intent, _prefetch_web,
                    response_language, gui_fast, on_chunk,
                    expertise_level=_effective_expertise,
                    tone_level=_effective_tone,
                )
                result.agent_id = result.agent_id or "knowledge"

        # --- G5.4: Result finalization (localize, dedup, record, log) -----
        return _finalize_response(
            result, text, intent, response_language,
            a._last_bot_reply, a.resolve_language_name,
            cfg=CFG,
        )
    except Exception as _cmd_exc:
        report_error("COMMAND", f"Unhandled error processing: {text!r}", exc=_cmd_exc)
        _audit({"type": "command_unhandled_error", "input": text[:200], "error": str(_cmd_exc)})
        return CommandResult(False, "An internal error occurred. It has been logged for review.")
    finally:
        a._active_request_context[0] = previous_ctx
