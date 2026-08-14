"""Coordinator-first orchestration layer for the Anora dispatcher.

Sits between the deterministic fast-path routing and the LLM intent
classification stage.  When enabled (``coordinator_routing_enabled``
config key), the coordinator attempts to route requests directly to
domain agents before falling back to the LLM-based pipeline.

Three routing patterns
----------------------
1. **Single-agent route** — domain-specific agents (workflow, memory,
   profile) handle queries matched by keyword heuristics.
2. **Sequential two-agent route** — conversation agent enriches context
   (topic tracking, follow-up metadata), then knowledge agent answers.
3. **Response synthesis** — convert agent result(s) into a
   ``CommandResult`` for downstream finalization.

The coordinator does **not** replace fast-path regex routes, multi-action
chaining, wake-word handling, or language switching — those are handled
upstream in the dispatcher.
"""

from __future__ import annotations

import concurrent.futures
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from anora_core.agents.collaboration import CollaborationPolicy, inject_collaborate_fn
from anora_core.agents.coordinator import Coordinator
from anora_core.agents.context_builder import build_agent_context
from anora_core.agents.observability import emit_trace
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus
from anora_core.knowledge.web import CommandResult

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Singleton state — lazily built on first call
# ---------------------------------------------------------------------------

_coordinator_cache: list = [None]
_registry_cache: list = [None]
_collab_policy_cache: list = [None]


def _anora():
    """Lazy import of the anora module."""
    import anora
    return anora


def _build_registry(a: Any) -> AgentRegistry:
    """Build and populate an AgentRegistry from live runtime state."""
    from anora_core.agents import (
        AutomationAgent,
        CareAgent,
        HealthAgent,
        KnowledgeAgent,
        MemoryAgent,
        ConversationAgent,
        NetworkAgent,
        PrivacyAgent,
        SafetyAgent,
        SmartHomeAgent,
        WorkflowAgent,
        ProfileAgent,
    )
    from anora_core.profile.store import UserProfileStore
    from anora_core.workflow.approval import conversation_get

    registry = AgentRegistry()
    CFG = a.CFG

    # --- Workflow Agent (priority 10, narrow can_handle) ---
    registry.register(WorkflowAgent(
        cfg=CFG,
        audit_fn=a.audit,
        task_list_fn=a.task_list,
        task_add_fn=a.task_add,
        task_done_fn=a.task_done,
        task_delete_fn=a.task_delete,
        task_clear_done_fn=a.task_clear_done,
        reminder_list_fn=a.reminder_list,
        reminder_add_fn=a.reminder_add,
        reminder_delete_fn=a.reminder_delete,
        notes_all_fn=a.notes_all,
        note_add_fn=a.add_note,
        note_delete_fn=a.note_delete,
        note_search_fn=a.note_search,
    ))

    # --- Memory Agent (priority 5, keyword-gated) ---
    registry.register(MemoryAgent(
        cfg=CFG,
        audit_fn=a.audit,
        memory_semantic_search_fn=a.memory_semantic_search,
    ))

    # --- Profile Agent (priority 5, keyword-gated) ---
    registry.register(ProfileAgent(
        cfg=CFG,
        audit_fn=a.audit,
        profile_store=UserProfileStore(),
    ))

    # --- Care Agent (priority 5, keyword-gated) ---
    _checkin_mgr = getattr(a, "_checkin_mgr", None)
    _medication_mgr = getattr(a, "_medication_mgr", None)
    _family_hub = getattr(a, "_family_hub", None)

    registry.register(CareAgent(
        cfg=CFG,
        audit_fn=a.audit,
        checkin_mgr=_checkin_mgr,
        medication_mgr=_medication_mgr,
        family_hub=_family_hub,
    ))

    # --- Conversation Agent (priority 1, broad — enrichment only) ---
    registry.register(ConversationAgent(
        cfg=CFG,
        audit_fn=a.audit,
        conversation_get_fn=conversation_get,
    ))

    # --- Knowledge Agent (priority 10, broad — answers questions) ---
    registry.register(KnowledgeAgent(
        cfg=CFG,
        resolve_language_name_fn=a.resolve_language_name,
        current_response_language_fn=a.current_response_language,
        audit_fn=a.audit,
        load_json_fn=a.load_json,
        conversation_get_fn=conversation_get,
        generate_reply_fn=getattr(a, "_svc_generate_local_reply", None),
        memory_semantic_search_fn=a.memory_semantic_search,
    ))

    # --- Smart Home Agent (priority 8, keyword-gated) ---
    registry.register(SmartHomeAgent(
        cfg=CFG,
        audit_fn=a.audit,
    ))

    # --- Network Agent (priority 8, keyword-gated) ---
    registry.register(NetworkAgent(
        cfg=CFG,
        audit_fn=a.audit,
    ))

    # --- Safety Agent (priority 0, HIGHEST — emergencies, scams, panic) ---
    _emergency_mgr = getattr(a, "_emergency_mgr", None)
    _emergency_trigger = _emergency_mgr.trigger if _emergency_mgr else None

    _scam_analyze: Any = None
    try:
        from anora_core.safety.scam_analyzer import ScamAnalyzer
        _scam_analyze = ScamAnalyzer().analyze_text
    except Exception:
        _log.debug("ScamAnalyzer unavailable — safety agent scam analysis disabled")

    _panic_check: Any = None
    try:
        from anora_core.safety.panic import check_panic_trigger, DEFAULT_CONFIG_PATH as _panic_cfg
        _panic_check = lambda utterance: check_panic_trigger(utterance, _panic_cfg)
    except Exception:
        _log.debug("Panic module unavailable — safety agent panic detection disabled")

    registry.register(SafetyAgent(
        cfg=CFG,
        audit_fn=a.audit,
        emergency_trigger_fn=_emergency_trigger,
        scam_analyze_fn=_scam_analyze,
        panic_check_fn=_panic_check,
    ))

    # --- Privacy Agent (priority 6, keyword-gated) ---
    _privacy_report_fn: Any = None
    _full_audit_fn: Any = None
    _vault: Any = None
    try:
        from anora_core.privacy.dashboard import get_privacy_report
        _privacy_report_fn = lambda: get_privacy_report(cfg=CFG)
    except Exception:
        _log.debug("Privacy dashboard unavailable")
    try:
        from anora_core.privacy.audit_report import run_full_audit
        _full_audit_fn = lambda: run_full_audit(cfg=CFG)
    except Exception:
        _log.debug("Privacy audit module unavailable")
    try:
        from anora_core.privacy.vault import DigitalVault
        _vault = getattr(a, "_vault", None)
    except Exception:
        _log.debug("Digital vault unavailable")

    registry.register(PrivacyAgent(
        cfg=CFG,
        audit_fn=a.audit,
        privacy_report_fn=_privacy_report_fn,
        full_audit_fn=_full_audit_fn,
        vault=_vault,
    ))

    # --- Health Agent (priority 7, keyword-gated) ---
    _vitals_tracker: Any = None
    _appointment_mgr: Any = None
    try:
        from anora_core.health.vitals import VitalsTracker
        _vitals_tracker = getattr(a, "_vitals_tracker", None)
    except Exception:
        _log.debug("VitalsTracker unavailable")
    try:
        from anora_core.health.appointments import AppointmentManager
        _appointment_mgr = getattr(a, "_appointment_mgr", None)
    except Exception:
        _log.debug("AppointmentManager unavailable")

    registry.register(HealthAgent(
        cfg=CFG,
        audit_fn=a.audit,
        vitals_tracker=_vitals_tracker,
        appointment_mgr=_appointment_mgr,
    ))

    # --- Automation Agent (priority 9, IF-THEN rules; narrow can_handle) ---
    registry.register(AutomationAgent())

    return registry


def _get_coordinator() -> Coordinator:
    """Return the lazily-built coordinator singleton."""
    if _coordinator_cache[0] is None:
        a = _anora()
        _registry_cache[0] = _build_registry(a)
        _collab_policy_cache[0] = CollaborationPolicy()
        _coordinator_cache[0] = Coordinator(
            _registry_cache[0],
            collaboration_policy=_collab_policy_cache[0],
        )
    return _coordinator_cache[0]


def reset_coordinator() -> None:
    """Reset the coordinator singleton (for tests and hot-reload)."""
    _coordinator_cache[0] = None
    _registry_cache[0] = None
    _collab_policy_cache[0] = None


# ---------------------------------------------------------------------------
# Response synthesis
# ---------------------------------------------------------------------------

def _synthesize_single(result: AgentResult, agent_name: str = "") -> Optional[CommandResult]:
    """Convert a single successful ``AgentResult`` to a ``CommandResult``.

    Returns ``None`` if the result is declined, errored, or has no body.
    """
    if result.status in (AgentStatus.DECLINED, AgentStatus.ERROR):
        return None
    body = (result.body or "").strip()
    if not body:
        return None
    return CommandResult(True, body, agent_id=agent_name)


def _synthesize_sequential(
    enrichment_result: AgentResult,
    answer_result: AgentResult,
) -> Optional[CommandResult]:
    """Combine a sequential enrichment + answer pair.

    The *answer_result* (knowledge agent) provides the primary response.
    The *enrichment_result* (conversation agent) is metadata-only; its
    body is not included in the user-facing response.
    """
    return _synthesize_single(answer_result, agent_name="knowledge")


# ---------------------------------------------------------------------------
# Context builder helper
# ---------------------------------------------------------------------------

def _build_context(
    text: str,
    response_language: str,
    effective_expertise: str,
    effective_tone: str,
    typed_input: bool,
    gui_fast: bool,
) -> AgentContext:
    """Build an ``AgentContext`` from dispatcher state."""
    return build_agent_context(
        user_text=text,
        language=response_language,
        extra={
            "typed_input": typed_input,
            "gui_fast": gui_fast,
            "effective_expertise": effective_expertise,
            "effective_tone": effective_tone,
        },
        tool_permissions={"write_workflow": True},
    )


# ---------------------------------------------------------------------------
# Domain agent names tried in single-agent routing (order matters).
# These agents have narrow can_handle() that only accepts domain keywords.
# ---------------------------------------------------------------------------

_DOMAIN_AGENT_NAMES = ("workflow", "memory", "profile", "smart_home", "network")

# ---------------------------------------------------------------------------
# H9: Agent execution safety — timeout + exception protection
# ---------------------------------------------------------------------------

_AGENT_TIMEOUT_S_DEFAULT = 10.0
_AGENT_SLOW_THRESHOLD_MS = 3000.0


def _run_agent_safe(
    agent: Any,
    ctx: AgentContext,
    timeout_s: float = _AGENT_TIMEOUT_S_DEFAULT,
) -> Tuple[AgentResult, float]:
    """Execute *agent.run(ctx)* with exception and timeout protection.

    Returns ``(AgentResult, elapsed_ms)``.  On timeout or unhandled
    exception the result has ``status == ERROR`` and the caller should
    fall back to the direct path.
    """
    t0 = time.perf_counter()
    try:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = pool.submit(agent.run, ctx)
        try:
            result = future.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            pool.shutdown(wait=False, cancel_futures=True)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            _log.warning(
                "Agent %s timed out after %.1fms (limit: %.0fs)",
                agent.name, elapsed_ms, timeout_s,
            )
            ctx.trace.record(
                agent.name, "timeout", elapsed_ms,
                detail=f"exceeded {timeout_s}s limit",
            )
            return AgentResult.error(f"timeout after {timeout_s:.0f}s"), elapsed_ms
        else:
            pool.shutdown(wait=False)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if elapsed_ms > _AGENT_SLOW_THRESHOLD_MS:
                _log.warning(
                    "Agent %s slow response: %.1fms",
                    agent.name, elapsed_ms,
                )
            return result, elapsed_ms
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        _log.exception("Agent %s raised an exception", agent.name)
        ctx.trace.record(
            agent.name, "error", elapsed_ms,
            detail=str(exc)[:200],
        )
        return AgentResult.error(str(exc)[:200]), elapsed_ms


# ---------------------------------------------------------------------------
# H10: Proven-path filter — only high-value flows go through coordinator
# ---------------------------------------------------------------------------

_PROVEN_FOLLOW_UP_SIGNALS = (
    # English
    "tell me more", "explain more", "more details", "go on",
    "elaborate", "what about ", "how about ",
    "and tomorrow", "and next week", "and then what",
    "you just said", "you mentioned", "earlier you",
    # Dutch
    "vertel meer", "leg uit", "meer details", "ga door",
    "hoe zit het met", "en morgen", "en dan",
    "je zei net", "je noemde",
    # French
    "dis-moi plus", "explique plus", "plus de détails",
    "qu'en est-il", "et demain", "et ensuite",
    "tu viens de dire", "tu as mentionné",
)


def _is_proven_sequential_flow(text: str) -> bool:
    """H10: check whether *text* matches a proven high-value sequential flow.

    Proven flows for conversation → knowledge routing:
    - Follow-up questions that benefit from conversation context enrichment.
    - Questions referencing prior conversation turns.

    General knowledge questions fall through to the direct path where the
    LLM classifier handles them without extra coordinator overhead.
    """
    text_lower = text.lower()
    return any(sig in text_lower for sig in _PROVEN_FOLLOW_UP_SIGNALS)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def try_coordinator_route(
    text: str,
    response_language: str,
    effective_expertise: str,
    effective_tone: str,
    typed_input: bool,
    gui_fast: bool = False,
    on_chunk: Optional[Callable[[str], None]] = None,
) -> Optional[CommandResult]:
    """Attempt coordinator-first routing before the LLM classifier.

    Returns a ``CommandResult`` if a domain agent fully handled the
    request, or ``None`` to fall through to the traditional dispatcher
    pipeline.

    Routing order:

    1. **Single-agent** — try workflow / memory / profile agents.  These
       have narrow ``can_handle()`` criteria (keyword heuristics) and
       return self-contained answers.
    2. **Sequential conversation → knowledge** — for queries that look
       like questions: conversation enriches context (topic tracking),
       then knowledge agent produces the answer.
    3. **Fall through** — return ``None`` so the dispatcher continues
       with LLM classification and intent routing.
    """
    a = _anora()
    CFG = a.CFG

    # Config guard — coordinator routing is opt-in.
    if not CFG.get("coordinator_routing_enabled", False):
        return None

    if not text or not text.strip():
        return None

    coordinator = _get_coordinator()
    registry = _registry_cache[0]
    ctx = _build_context(
        text, response_language,
        effective_expertise, effective_tone,
        typed_input, gui_fast,
    )

    # ------------------------------------------------------------------
    # Pattern 1: Single-agent route for domain-specific queries
    # ------------------------------------------------------------------
    collab_policy = _collab_policy_cache[0] or CollaborationPolicy()
    timeout_s = CFG.get("agent_timeout_seconds", _AGENT_TIMEOUT_S_DEFAULT)

    for agent_name in _DOMAIN_AGENT_NAMES:
        agent = registry.get(agent_name)
        if agent is None:
            continue
        if not agent.can_handle(ctx):
            continue

        inject_collaborate_fn(ctx, agent_name, registry.get, collab_policy)
        result, elapsed_ms = _run_agent_safe(agent, ctx, timeout_s)

        # H9: Emit trace for every routing outcome.
        emit_trace(ctx, result, routing_strategy="single_agent")

        # H9: On error/timeout, fall back to direct path immediately.
        if result.status == AgentStatus.ERROR:
            _log.warning(
                "Coordinator: agent %s failed — falling back to direct "
                "path (%.1fms: %s)",
                agent_name, elapsed_ms, result.error_message[:120],
            )
            a.audit({
                "type": "coordinator_fallback",
                "strategy": "single_agent",
                "agent": agent_name,
                "reason": result.error_message[:200],
                "elapsed_ms": round(elapsed_ms, 1),
            })
            return None

        response = _synthesize_single(result, agent_name=agent_name)
        if response is not None:
            _log.info(
                "Coordinator single-agent → %s: %s (%.1fms, conf=%.2f)",
                agent_name, result.status.value, elapsed_ms,
                result.confidence,
            )
            a.audit({
                "type": "coordinator_route",
                "strategy": "single_agent",
                "agent": agent_name,
                "status": result.status.value,
                "confidence": result.confidence,
                "sources": result.sources,
                "elapsed_ms": round(elapsed_ms, 1),
            })
            return response

        _log.debug(
            "Coordinator single-agent %s produced no usable response",
            agent_name,
        )

    # ------------------------------------------------------------------
    # Pattern 2: Sequential conversation → knowledge for questions
    # H10: Only proven high-value flows go through this path.
    # ------------------------------------------------------------------
    from anora_core.knowledge.query import looks_like_question

    if looks_like_question(text) and _is_proven_sequential_flow(text):
        conv_agent = registry.get("conversation")
        knowledge_agent = registry.get("knowledge")

        if conv_agent is not None and knowledge_agent is not None:
            t0 = time.perf_counter()

            # Step 1: Conversation enrichment (topic detection, metadata)
            inject_collaborate_fn(
                ctx, "conversation", registry.get, collab_policy,
            )
            conv_result, conv_ms = _run_agent_safe(
                conv_agent, ctx, timeout_s,
            )

            # H9: On conversation agent error, fall back to direct path.
            if conv_result.status == AgentStatus.ERROR:
                _log.warning(
                    "Coordinator: conversation agent failed — "
                    "falling back (%.1fms: %s)",
                    conv_ms, conv_result.error_message[:120],
                )
                emit_trace(
                    ctx, conv_result,
                    routing_strategy="route_sequential",
                )
                a.audit({
                    "type": "coordinator_fallback",
                    "strategy": "sequential",
                    "agent": "conversation",
                    "reason": conv_result.error_message[:200],
                    "elapsed_ms": round(conv_ms, 1),
                })
                return None

            # Extract the resolved query (may differ if follow-ups remain)
            resolved_query = text
            if (
                conv_result.status == AgentStatus.SUCCESS
                and conv_result.data
            ):
                resolved_query = (
                    conv_result.data.get("resolved_query") or text
                )

            # Step 2: Knowledge answer using the enriched query
            knowledge_ctx = _build_context(
                resolved_query, response_language,
                effective_expertise, effective_tone,
                typed_input, gui_fast,
            )
            # Pass conversation enrichment forward
            knowledge_ctx.extra["prior_results"] = [{
                "agent": "conversation",
                "status": conv_result.status.value,
                "body": conv_result.body,
                "confidence": conv_result.confidence,
                "sources": conv_result.sources,
            }]
            if conv_result.data and conv_result.data.get("topic"):
                knowledge_ctx.extra["topic"] = conv_result.data["topic"]

            inject_collaborate_fn(
                knowledge_ctx, "knowledge", registry.get, collab_policy,
            )
            knowledge_result, knowledge_ms = _run_agent_safe(
                knowledge_agent, knowledge_ctx, timeout_s,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000

            # H9: Emit trace for ALL outcomes.
            ctx.trace.record(
                "coordinator", "sequential_enrichment", elapsed_ms,
                detail=(
                    f"conversation→knowledge; "
                    f"conv={conv_result.status.value} "
                    f"knowledge={knowledge_result.status.value}"
                ),
            )
            emit_trace(
                ctx,
                [conv_result, knowledge_result],
                routing_strategy="route_sequential",
            )

            # H9: On knowledge agent error, fall back to direct path.
            if knowledge_result.status == AgentStatus.ERROR:
                _log.warning(
                    "Coordinator: knowledge agent failed — "
                    "falling back (%.1fms: %s)",
                    elapsed_ms, knowledge_result.error_message[:120],
                )
                a.audit({
                    "type": "coordinator_fallback",
                    "strategy": "sequential",
                    "agent": "knowledge",
                    "reason": knowledge_result.error_message[:200],
                    "elapsed_ms": round(elapsed_ms, 1),
                })
                return None

            response = _synthesize_sequential(conv_result, knowledge_result)
            if response is not None:
                _log.info(
                    "Coordinator sequential conversation→knowledge: "
                    "%s (%.1fms, conf=%.2f)",
                    knowledge_result.status.value, elapsed_ms,
                    knowledge_result.confidence,
                )
                a.audit({
                    "type": "coordinator_route",
                    "strategy": "sequential",
                    "agents": ["conversation", "knowledge"],
                    "statuses": [
                        conv_result.status.value,
                        knowledge_result.status.value,
                    ],
                    "confidence": knowledge_result.confidence,
                    "sources": knowledge_result.sources,
                    "elapsed_ms": round(elapsed_ms, 1),
                })
                return response

            _log.debug(
                "Coordinator sequential route produced no usable answer"
            )

    # ------------------------------------------------------------------
    # No agent handled it — fall through to traditional pipeline
    # ------------------------------------------------------------------
    return None
