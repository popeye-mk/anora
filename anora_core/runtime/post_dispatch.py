"""
Post-dispatch response finalization (G5.4).

Handles response localization, bot-reply deduplication, conversation
recording, episodic logging, answer enrichment (E+3.4), confidence
guard gating (K5.2), quality tracking (K6.2), and session turn
recording — extracted from the bottom of ``handle_command()`` in the
dispatcher.
"""

import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from anora_core.knowledge.web import CommandResult
from anora_core.memory.store import episodic_add
from anora_core.prompts import is_definitive_skill_answer
from anora_core.runtime.session import record_session_turn
from anora_core.workflow.approval import conversation_add
from languages.response_translations import localize_response_message

_log = logging.getLogger(__name__)

# Generic chitchat responses that are exempt from the dedup guard.
_GENERIC_FALLBACKS = frozenset({
    "Hi. I am here with you. What would you like to talk about?",
    "I'm here! What would you like to talk about?",
})

# Per-language dedup messages when the bot would repeat itself.
_DEDUP_FALLBACKS = {
    "dutch": "Ik heb dat net al gezegd. Kan ik je nog ergens anders mee helpen?",
    "french": "Je viens de répondre à ça. Puis-je vous aider avec autre chose?",
}
_DEDUP_FALLBACK_DEFAULT = "I already answered that. Can I help you with something else?"


def finalize_response(
    result: CommandResult,
    text: str,
    intent: str,
    response_language: str,
    last_bot_reply: List[str],
    resolve_language_name_fn: Callable[[str], Optional[str]],
    cfg: Optional[Dict[str, Any]] = None,
    enrichment_context: Optional[Dict[str, Any]] = None,
) -> CommandResult:
    """Localize, enrich, deduplicate, record, and log a dispatcher result.

    Parameters
    ----------
    result : CommandResult
        The raw result produced by skill execution or LLM generation.
    text : str
        The original user query (used for episodic logging).
    intent : str
        The resolved intent name (e.g. skill name or routing label).
    response_language : str
        Language code for response localization.
    last_bot_reply : list
        Single-element mutable list holding the previous bot reply
        (for deduplication).  Updated in-place.
    resolve_language_name_fn : callable
        ``(language_code) -> Optional[str]``  Maps a language code to a
        canonical name like ``"dutch"`` or ``"french"``.
    cfg : dict, optional
        Application configuration.  When provided, answer enrichment
        (E+3.4) is applied after localization.
    enrichment_context : dict, optional
        Extra context passed to :meth:`AnswerEnricher.enrich`
        (``agent_id``, ``skill_id``, ``gemeente``, etc.).

    Returns
    -------
    CommandResult
        The finalized result with localized (and possibly deduplicated)
        message, or the original result when no message is present.
    """
    if not result.message:
        return result

    localized_message = localize_response_message(result.message, response_language)

    # --- Answer enrichment (E+3.4) ---
    if cfg is not None and cfg.get("answer_enrichment_enabled", True):
        try:
            from anora_core.conversation.answer_enricher import AnswerEnricher

            ctx: Dict[str, Any] = {
                "language": response_language,
                "agent_id": result.agent_id or "",
                "skill_id": result.skill_id or "",
            }
            if enrichment_context:
                ctx.update(enrichment_context)

            # E+8.1b: Mark definitive skill answers so the enricher
            # skips style formatting that would alter the canonical output.
            if is_definitive_skill_answer(localized_message):
                ctx["definitive"] = True

            enricher = AnswerEnricher(cfg)
            source_used = ctx.pop("source_used", "none")
            localized_message = enricher.enrich(localized_message, source_used, ctx)
        except Exception:
            _log.debug("Answer enrichment failed — passing through", exc_info=True)

    # --- K5.2: ConfidenceGuard — gate LLM-generated responses --------
    # The hallucination layers (guard, self-audit, strict factual) apply
    # ONLY to knowledge-path answers — the one place LLM free text can
    # invent facts. Everything else bypasses:
    #   - real skill output (non-empty skill_id): deterministic code —
    #     auditing it replaced EMERGENCY instructions with "clarify?"
    #   - non-knowledge agents (conversation chitchat, memory/learning
    #     acks, profile confirmations): canned templates with no factual
    #     claims — auditing them turned "Nice to chat!" into fallbacks
    #   - definitive message prefixes: secondary net for legacy paths
    _agent = str(getattr(result, "agent_id", "") or "")
    _is_definitive = (
        bool(getattr(result, "skill_id", ""))
        or (_agent not in ("", "knowledge"))
        or is_definitive_skill_answer(localized_message)
    )
    _confidence_checked = False
    if cfg is not None and cfg.get("confidence_guard_enabled", True) and not _is_definitive:
        try:
            from anora_core.self_evolving.confidence_guard import ConfidenceGuard

            _guard = ConfidenceGuard.from_config(cfg, language=response_language)
            # Retrieve context from enrichment_context if available
            _retrieved_context = (enrichment_context or {}).get("retrieved_context", [])
            if _retrieved_context:
                _conf_result = _guard.check(
                    query=text,
                    answer=localized_message,
                    retrieved_context=_retrieved_context,
                    language=response_language,
                )
                _confidence_checked = True
                if not _conf_result.is_grounded:
                    _log.info(
                        "ConfidenceGuard blocked ungrounded response (score=%.2f): %s",
                        _conf_result.score, text[:100],
                    )
                    localized_message = _conf_result.safe_answer
                    # Log the failure for DiagnosisEngine to find
                    try:
                        from anora_core.self_evolving.fix_memory import FixMemory, FixRecord, FixOutcome
                        _fm = FixMemory("data/self_evolving/fix_history.json")
                        _fm.record(FixRecord(
                            description=f"Confidence failure: {text[:100]}",
                            category="confidence_failure",
                            outcome=FixOutcome(
                                success=False,
                                details=f"score={_conf_result.score:.2f}, reason={_conf_result.reason}",
                            ),
                        ))
                    except Exception:
                        pass
        except ImportError:
            _log.debug("ConfidenceGuard not available — skipping", exc_info=True)
        except Exception:
            _log.debug("ConfidenceGuard check failed — passing through", exc_info=True)

    # --- Step 1.4: Self-audit layer — post-generation answer check ----
    # Runs AFTER ConfidenceGuard, BEFORE strict factual mode.
    # Checks for memory contradictions, session contradictions, and
    # unverifiable claims.  May regenerate the answer once or fall back
    # to a safe clarification request.
    if cfg is not None and cfg.get("self_audit_enabled", True) and not _is_definitive:
        try:
            from anora_core.self_evolving.self_audit import audit_answer

            # Gather memory facts for contradiction checking
            _sa_memory_facts: list = []
            try:
                from anora_core.memory.store import memory_all
                _raw_mem = memory_all()
                if isinstance(_raw_mem, dict):
                    for k, v in _raw_mem.items():
                        _sa_memory_facts.append({"key": k, "value": str(v)})
            except Exception:
                pass  # memory unavailable — audit proceeds without it

            # Gather session history
            _sa_session: list = []
            try:
                from anora_core.workflow.approval import conversation_get
                _sa_session = conversation_get()
            except Exception:
                pass

            # KB context from enrichment_context
            _sa_kb_ctx = (enrichment_context or {}).get("retrieved_context", [])

            # Build a lightweight regeneration function (single retry)
            _sa_regenerate_fn = None
            try:
                def _self_audit_regenerate(q: str, constraint: str):
                    """Regenerate answer with audit constraint."""
                    import anora as _a
                    if not _a.CFG.get("local_llm_enabled", False):
                        return None
                    prompt = (
                        f"The previous answer had issues: {constraint}\n"
                        f"Please answer this question again, avoiding those issues:\n{q}"
                    )
                    return _a.try_local_llm(
                        prompt,
                        response_language=response_language,
                        fast_mode=True,
                        web_context=None,
                    )
                _sa_regenerate_fn = _self_audit_regenerate
            except Exception:
                pass

            _sa_result = audit_answer(
                query=text,
                answer=localized_message,
                memory_facts=_sa_memory_facts,
                session_history=_sa_session,
                kb_context=_sa_kb_ctx if isinstance(_sa_kb_ctx, list) else [],
                cfg=cfg,
                language=response_language,
                regenerate_fn=_sa_regenerate_fn,
            )

            if not _sa_result.all_passed or _sa_result.was_regenerated:
                localized_message = _sa_result.final_answer
                _log.info(
                    "Self-audit modified response (regenerated=%s, fallback=%s): %s",
                    _sa_result.was_regenerated,
                    _sa_result.used_fallback,
                    text[:100],
                )

        except ImportError:
            _log.debug("Self-audit module not available — skipping", exc_info=True)
        except Exception:
            _log.debug("Self-audit check failed — passing through", exc_info=True)

    # --- Step 3.1: Strict factual mode — enforce across all agents ----
    # Runs AFTER self-audit, BEFORE QualityTracker and dedup.
    # When enabled, enforces: unsure → "I don't know", ambiguous → clarify,
    # conflicting → show both sides.  Never guesses or extrapolates.
    if cfg is not None and cfg.get("strict_factual_mode", True) and not _is_definitive:
        try:
            from anora_core.knowledge.strict_factual import enforce_strict_factual

            _sf_sources: list = []
            _sf_source_dicts: list = []
            if enrichment_context:
                _sf_sources = enrichment_context.get("sources", [])
                _sf_source_dicts = enrichment_context.get("source_dicts", [])
                if not _sf_source_dicts:
                    _sf_source_dicts = enrichment_context.get("retrieved_context", [])

            _sf_confidence = enrichment_context.get("confidence") if enrichment_context else None

            _sf_result = enforce_strict_factual(
                answer=localized_message,
                query=text,
                cfg=cfg,
                sources=_sf_sources,
                source_dicts=_sf_source_dicts,
                language=response_language,
                confidence=_sf_confidence,
                is_definitive_skill=_is_definitive,
            )

            if _sf_result.was_modified:
                localized_message = _sf_result.final_answer
                _log.info(
                    "Strict factual mode modified response (action=%s): %s",
                    _sf_result.action,
                    text[:100],
                )

        except ImportError:
            _log.debug("Strict factual module not available — skipping", exc_info=True)
        except Exception:
            _log.debug("Strict factual check failed — passing through", exc_info=True)

    # --- Step 3.2: Knowledge guardrails — source confidence + fallback -
    # Runs AFTER strict factual mode, BEFORE QualityTracker.
    # Scores KB results by match_score × recency_weight × source_reliability.
    # Appends staleness notes for old results; falls back to web/"I don't know"
    # when no KB match is found.
    if cfg is not None and cfg.get("knowledge_guardrails_enabled", True) and not _is_definitive:
        try:
            from anora_core.knowledge.guardrails import (
                apply_knowledge_guardrails,
                KBResult,
            )

            _kg_kb_results: list = []
            if enrichment_context:
                for _kb_item in enrichment_context.get("kb_results", []):
                    if isinstance(_kb_item, dict):
                        _kg_kb_results.append(KBResult(
                            text=str(_kb_item.get("text", "")),
                            match_score=float(_kb_item.get("match_score", 0.0)),
                            updated_at=_kb_item.get("updated_at"),
                            source_url=_kb_item.get("source_url"),
                            source_label=str(_kb_item.get("source_label", "")),
                        ))

            if _kg_kb_results:
                _kg_result = apply_knowledge_guardrails(
                    answer=localized_message,
                    query=text,
                    cfg=cfg,
                    kb_results=_kg_kb_results,
                    language=response_language,
                )

                if _kg_result.was_modified:
                    localized_message = _kg_result.final_answer
                    _log.info(
                        "Knowledge guardrails modified response (action=%s, score=%.3f): %s",
                        _kg_result.action,
                        _kg_result.best_score,
                        text[:100],
                    )

        except ImportError:
            _log.debug("Knowledge guardrails module not available — skipping", exc_info=True)
        except Exception:
            _log.debug("Knowledge guardrails check failed — passing through", exc_info=True)

    # --- Step 4.1: Long-term memory integration -----------------------
    # Weave relevant long-term memory facts into the response naturally.
    # Uses memory relevance scoring (Step 1.5) to decide which facts.
    if cfg is not None and cfg.get("memory_integration_enabled", True) and not _is_definitive:
        try:
            from anora_core.conversation.memory_integration import integrate_memory
            from anora_core.memory.store import memory_semantic_search

            _mi_results = memory_semantic_search(text, top_k=5)
            if _mi_results:
                _mi_result = integrate_memory(
                    query=text,
                    answer=localized_message,
                    memory_results=_mi_results,
                    cfg=cfg,
                    language=response_language,
                )
                if _mi_result.was_enriched:
                    localized_message = _mi_result.enriched_answer
                    _log.debug(
                        "Memory integration enriched response with %d facts: %s",
                        len(_mi_result.facts_used), text[:100],
                    )
        except ImportError:
            _log.debug("Memory integration module not available — skipping", exc_info=True)
        except Exception:
            _log.debug("Memory integration failed — passing through", exc_info=True)

    # --- Step 4.1: Tone adaptation ------------------------------------
    # Apply tone transformation based on user profile preference.
    # Runs after all content modifications, before QualityTracker.
    if cfg is not None and cfg.get("tone_adaptation_enabled", True) and not _is_definitive:
        try:
            from anora_core.conversation.tone_adapter import adapt_tone

            _tone = (enrichment_context or {}).get("effective_tone")
            if _tone:
                localized_message = adapt_tone(localized_message, _tone, response_language)
        except ImportError:
            _log.debug("Tone adapter module not available — skipping", exc_info=True)
        except Exception:
            _log.debug("Tone adaptation failed — passing through", exc_info=True)

    # --- K6.2: QualityTracker — record every response -----------------
    if cfg is not None and cfg.get("quality_tracker_enabled", True):
        try:
            from anora_core.self_evolving.quality_tracker import QualityTracker

            _qt = QualityTracker.from_config(cfg)
            _retrieved_ctx = (enrichment_context or {}).get("retrieved_context", [])
            _qt.record_response(
                query=text,
                agent_id=result.agent_id or intent or "",
                answer=localized_message,
                context=_retrieved_ctx,
                faith_score=0.0,  # actual score computed by eval batch
                rel_score=0.0,
                confidence_failure=(_confidence_checked and not _is_definitive and localized_message != result.message),
            )
        except ImportError:
            pass
        except Exception:
            _log.debug("QualityTracker recording failed", exc_info=True)

    # Deduplication guard: avoid repeating the exact same reply twice.
    if localized_message == last_bot_reply[0] and localized_message not in _GENERIC_FALLBACKS:
        lang_name = resolve_language_name_fn(response_language) or "english"
        localized_message = _DEDUP_FALLBACKS.get(lang_name, _DEDUP_FALLBACK_DEFAULT)

    last_bot_reply[0] = localized_message
    conversation_add("assistant", localized_message)
    record_session_turn(text, localized_message, intent, response_language)

    # Log interaction to episodic memory (fire-and-forget).
    threading.Thread(
        target=episodic_add,
        args=("conversation",),
        kwargs={
            "summary": text[:200],
            "details": {
                "user_text": text[:500],
                "intent": intent,
                "language": response_language,
            },
            "triggered_by": "handle_command",
        },
        daemon=True,
    ).start()

    return CommandResult(result.ok, localized_message, agent_id=result.agent_id, skill_id=result.skill_id)
