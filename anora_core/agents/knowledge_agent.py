"""
Knowledge domain agent — wraps ``anora_core.knowledge`` for the coordinator.

Responsibilities:
- Belgium KB lookup (fast, deterministic)
- Web grounding (search + scrape)
- LLM-backed answer generation with confidence scoring
- Multi-step reasoning for complex queries
- Retrieval-backed answer proposals
- Composite confidence scoring (KB match + source count + contradiction)

The agent does **not** own memory retrieval (that is the memory agent's job)
but it accepts memory snippets via ``ctx.memory_snippets`` and forwards them
to the LLM prompt.

All heavy lifting delegates to existing knowledge-domain functions — this
class is a thin orchestration wrapper, not a reimplementation.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — avoid startup import-chain weight
# ---------------------------------------------------------------------------

_knowledge_loaded = False


def _ensure_knowledge():
    """Import knowledge-domain helpers on first use."""
    global _knowledge_loaded
    if _knowledge_loaded:
        return
    # These are all re-exports from anora_core.knowledge.__init__
    import anora_core.knowledge  # noqa: F401
    _knowledge_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_KB = "belgium_kb"         # Belgium KB matched topic + answer
_PLAN_WEB = "web_context"       # gathered web context string
_PLAN_MULTISTEP = "multistep"   # query needs decomposition
_PLAN_ONLINE_QA = "online_qa"   # quick online answer


class KnowledgeAgent(AgentContract):
    """Domain agent wrapping the knowledge retrieval pipeline.

    Constructor parameters are callback/config objects that the agent
    needs but does not own.  They are injected once at registration time
    so individual ``run()`` calls stay dependency-free.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    resolve_language_name_fn : callable
        ``resolve_language_name(lang) -> str``.
    current_response_language_fn : callable
        ``() -> str`` returning the current response language.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    load_json_fn : callable
        ``load_json(path, default)`` I/O helper.
    conversation_get_fn : callable
        ``conversation_get() -> list[dict]`` returning recent turns.
    conversation_summary_get_fn : callable, optional
        ``() -> str`` returning a one-line conversation summary.
    generate_reply_fn : callable, optional
        Custom LLM generate function override (used in tests).
    web_search_fn : callable, optional
        Custom web search override (used in tests).
    memory_semantic_search_fn : callable, optional
        ``(query, top_k) -> list[str]`` for semantic memory search
        (used by ``gather_question_web_context``).
    """

    def __init__(
        self,
        cfg: dict,
        resolve_language_name_fn: Callable,
        current_response_language_fn: Callable,
        audit_fn: Callable,
        load_json_fn: Callable,
        conversation_get_fn: Callable,
        conversation_summary_get_fn: Callable = lambda: "",
        generate_reply_fn: Optional[Callable] = None,
        web_search_fn: Optional[Callable] = None,
        memory_semantic_search_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._resolve_language_name_fn = resolve_language_name_fn
        self._current_response_language_fn = current_response_language_fn
        self._audit_fn = audit_fn
        self._load_json_fn = load_json_fn
        self._conversation_get_fn = conversation_get_fn
        self._conversation_summary_get_fn = conversation_summary_get_fn
        self._generate_reply_fn = generate_reply_fn
        self._web_search_fn = web_search_fn
        self._memory_semantic_search_fn = memory_semantic_search_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "knowledge"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=10)

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Accept any query that looks like a question or knowledge request.

        Declines trivial/empty inputs and pure command prefixes that belong
        to other agents (tasks, reminders, voice commands, etc.).
        """
        text = ctx.user_text.strip()
        if not text:
            return False

        # Fast reject: pure commands handled by other agents
        from anora_core.knowledge.resolver import COMMAND_LIKE_PREFIXES
        lower = text.lower()
        for prefix in COMMAND_LIKE_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Accept questions and general knowledge queries
        from anora_core.knowledge.query import looks_like_question
        if looks_like_question(text):
            return True

        # Accept if Belgium KB has a match
        from anora_core.knowledge.belgium_scoring import best_belgium_topic_match
        _topic, score = best_belgium_topic_match(text)
        if score >= 10:
            return True

        # Accept anything that isn't obviously a command — let the knowledge
        # pipeline try.  The coordinator can always fall back if we return
        # low confidence.
        return True

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Determine which knowledge sources to consult.

        Returns a plan dict with boolean/string flags consumed by
        ``execute()``.
        """
        _ensure_knowledge()
        text = ctx.user_text.strip()
        plan: Dict[str, Any] = {}

        # 1. Belgium KB lookup
        from anora_core.knowledge.belgium_scoring import best_belgium_topic_match
        topic, score = best_belgium_topic_match(text)
        if topic and score >= 10:
            from anora_core.knowledge.belgium_kb import get_belgium_kb_content
            lang = self._resolve_language_name_fn(ctx.language) or "english"
            kb_answer = get_belgium_kb_content(topic, lang)
            if kb_answer:
                plan[_PLAN_KB] = {"topic": topic, "score": score,
                                  "answer": kb_answer}

        # 2. Multi-step check
        from anora_core.knowledge.reasoning import needs_multistep
        if needs_multistep(text, self._cfg):
            plan[_PLAN_MULTISTEP] = True

        # 3. Web context is gathered in execute() if needed — just flag
        #    whether web search is allowed
        web_allowed = self._cfg.get("web_search_enabled", True)
        plan["web_allowed"] = web_allowed

        return plan

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Run the knowledge retrieval pipeline and return an answer.

        Strategy:
        1. If plan has Belgium KB match, include as context.
        2. Attempt LLM answer (with memory snippets + KB context).
        3. Compute composite confidence (KB match + source count + contradiction).
        4. Apply threshold behavior:
           - >= knowledge_confidence_threshold (0.6) → answer normally
           - 0.4–0.6 → answer with "I'm not fully certain" note
           - < 0.4 → ask user for clarification
           - Conflicting sources → show both sides
        5. For multi-step queries, use the decomposition pipeline instead.
        """
        _ensure_knowledge()
        plan = plan or {}
        text = ctx.user_text.strip()
        response_language = ctx.language
        sources: List[str] = []
        source_dicts: List[Dict[str, Any]] = []

        # -- Belgium KB context -------------------------------------------
        belgium_kb_ctx: Optional[str] = None
        kb_match_score: float = 0.0
        if _PLAN_KB in plan:
            belgium_kb_ctx = plan[_PLAN_KB]["answer"]
            kb_match_score = min(1.0, plan[_PLAN_KB].get("score", 0) / 100.0)
            sources.append("belgium-kb")
            source_dicts.append({"text": belgium_kb_ctx, "source": "belgium-kb"})

        # -- Multi-step path ----------------------------------------------
        if plan.get(_PLAN_MULTISTEP):
            return self._execute_multistep(ctx, belgium_kb_ctx, sources)

        # -- Single-step LLM path ----------------------------------------
        from anora_core.knowledge.llm import try_local_llm

        expertise = ctx.profile_snapshot.get("expertise_level", "intermediate")
        tone = ctx.profile_snapshot.get("tone_preference")

        # First attempt: LLM with memory + KB context (no web yet)
        llm_answer = try_local_llm(
            text, self._cfg,
            conversation_get_fn=self._conversation_get_fn,
            conversation_summary_get_fn=self._conversation_summary_get_fn,
            load_json_fn=self._load_json_fn,
            audit_fn=self._audit_fn,
            resolve_language_name_fn=self._resolve_language_name_fn,
            current_response_language_fn=self._current_response_language_fn,
            response_language=response_language,
            belgium_kb_context=belgium_kb_ctx,
            expertise_level=expertise,
            tone_level=tone,
        )

        if llm_answer:
            sources.append("llm")
            source_dicts.append({"text": llm_answer, "source": "llm"})

        # -- Confidence scoring + web retry --------------------------------
        if llm_answer and self._cfg.get("answer_confidence_scoring_enabled", False):
            llm_answer, extra_sources = self._score_and_refine(
                text, llm_answer, response_language,
                belgium_kb_ctx=belgium_kb_ctx,
                expertise=expertise,
                tone=tone,
                web_allowed=plan.get("web_allowed", True),
            )
            sources.extend(extra_sources)
            for s in extra_sources:
                source_dicts.append({"text": llm_answer[:200], "source": s})
        elif not llm_answer and plan.get("web_allowed", True):
            # No LLM answer — try web fallback
            web_answer = self._try_web_fallback(text, response_language)
            if web_answer:
                llm_answer = web_answer
                sources.append("web")
                source_dicts.append({"text": web_answer[:200], "source": "web"})

        # -- Fallback: raw KB answer if no LLM/web -------------------------
        if not llm_answer and belgium_kb_ctx:
            llm_answer = belgium_kb_ctx

        # -- Composite confidence scoring (Step 1.2) -----------------------
        if llm_answer and self._cfg.get("answer_confidence_scoring_enabled", True):
            llm_answer, composite_conf = self._apply_knowledge_confidence(
                text, llm_answer, response_language,
                kb_match_score=kb_match_score,
                sources=sources,
                source_dicts=source_dicts,
                plan=plan,
            )

            return AgentResult.success(
                llm_answer,
                confidence=composite_conf,
                sources=sources,
                data={
                    "belgium_topic": plan.get(_PLAN_KB, {}).get("topic"),
                    "composite_confidence": composite_conf,
                },
            )

        # -- Legacy path (scoring disabled) --------------------------------
        if llm_answer:
            return AgentResult.success(
                llm_answer,
                confidence=0.8 if "web" in sources or "belgium-kb" in sources else 0.6,
                sources=sources,
                data={"belgium_topic": plan.get(_PLAN_KB, {}).get("topic")},
            )

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="",
            confidence=0.0,
            sources=sources,
            error_message="No knowledge sources produced an answer",
        )

    # ------------------------------------------------------------------
    # Explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        """Human-readable explanation with source attribution."""
        if result.status == AgentStatus.DECLINED:
            return f"[{self.name}] declined"
        if result.status == AgentStatus.ERROR:
            return f"[{self.name}] error: {result.error_message}"
        if not result.sources:
            return result.body
        tags = ", ".join(f"[{s}]" for s in result.sources)
        return f"{result.body} (sources: {tags})"

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _execute_multistep(
        self,
        ctx: AgentContext,
        belgium_kb_ctx: Optional[str],
        sources: List[str],
    ) -> AgentResult:
        """Handle complex queries via chain-of-thought decomposition."""
        from anora_core.knowledge.reasoning import execute_multistep

        answer = execute_multistep(
            ctx.user_text,
            self._cfg,
            conversation=[
                {"role": t.get("role", "user"), "content": t.get("text", "")}
                for t in ctx.session_turns
            ],
            load_json_cb=self._load_json_fn,
            audit_cb=self._audit_fn,
            response_language=ctx.language,
            generate_reply_fn=self._generate_reply_fn,
            web_search_fn=self._web_search_fn,
        )

        if answer:
            sources.append("llm")
            sources.append("multistep")
            return AgentResult.success(answer, confidence=0.7, sources=sources)

        # Multistep failed — fall back to single-step
        _log.info("Multistep decomposition returned nothing; falling back")
        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="",
            confidence=0.0,
            sources=sources,
            error_message="Multi-step reasoning produced no result",
        )

    def _score_and_refine(
        self,
        text: str,
        llm_answer: str,
        response_language: str,
        *,
        belgium_kb_ctx: Optional[str] = None,
        expertise: Optional[str] = None,
        tone: Optional[str] = None,
        web_allowed: bool = True,
    ) -> tuple[str, List[str]]:
        """Score confidence and optionally retry with web context.

        Runs confidence scoring and speculative web prefetch **in parallel**
        so that if confidence is low the web results are already available,
        saving 1-2s of sequential latency.

        Returns ``(refined_answer, extra_source_tags)``.
        """
        import concurrent.futures

        extra_sources: List[str] = []

        from anora_core.knowledge.confidence import score_generated_reply_confidence
        from anora_core.knowledge.web import gather_web_context

        low_threshold = self._cfg.get("answer_confidence_low_threshold", 0.5)

        if web_allowed:
            # Run confidence scoring + web prefetch concurrently.
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="anora-ka-score",
            ) as executor:
                score_fut = executor.submit(
                    score_generated_reply_confidence,
                    text, llm_answer, self._cfg,
                    resolve_language_name_fn=self._resolve_language_name_fn,
                    current_response_language_fn=self._current_response_language_fn,
                    audit_fn=self._audit_fn,
                    response_language=response_language,
                )
                web_fut = executor.submit(gather_web_context, text)
                confidence = score_fut.result()
                try:
                    prefetched_web_ctx = web_fut.result()
                except Exception:
                    prefetched_web_ctx = None
        else:
            confidence = score_generated_reply_confidence(
                text, llm_answer, self._cfg,
                resolve_language_name_fn=self._resolve_language_name_fn,
                current_response_language_fn=self._current_response_language_fn,
                audit_fn=self._audit_fn,
                response_language=response_language,
            )
            prefetched_web_ctx = None

        if confidence >= low_threshold:
            return llm_answer, extra_sources

        # Low confidence — retry with prefetched web context
        if not web_allowed or not prefetched_web_ctx:
            return llm_answer, extra_sources

        extra_sources.append("web")
        from anora_core.knowledge.llm import try_local_llm
        retry_answer = try_local_llm(
            text, self._cfg,
            conversation_get_fn=self._conversation_get_fn,
            conversation_summary_get_fn=self._conversation_summary_get_fn,
            load_json_fn=self._load_json_fn,
            audit_fn=self._audit_fn,
            resolve_language_name_fn=self._resolve_language_name_fn,
            current_response_language_fn=self._current_response_language_fn,
            response_language=response_language,
            web_context=prefetched_web_ctx,
            belgium_kb_context=belgium_kb_ctx,
            expertise_level=expertise,
            tone_level=tone,
        )

        return (retry_answer or llm_answer), extra_sources

    # ------------------------------------------------------------------
    # Composite confidence scoring + threshold behavior  (Step 1.2)
    # ------------------------------------------------------------------

    def _apply_knowledge_confidence(
        self,
        text: str,
        llm_answer: str,
        response_language: str,
        *,
        kb_match_score: float = 0.0,
        sources: List[str],
        source_dicts: List[Dict[str, Any]],
        plan: Optional[Dict[str, Any]] = None,
    ) -> tuple[str, float]:
        """Compute composite confidence and apply threshold behavior.

        Returns ``(final_answer, composite_confidence)``.

        Thresholds (from config):
        - ``knowledge_confidence_threshold`` (default 0.6):
          score >= this → answer normally.
        - ``knowledge_ask_clarification_threshold`` (default 0.4):
          score < this → ask user for clarification.
        - Between the two → answer with "I'm not fully certain" note.
        - Conflicting sources → show both sides regardless of score.
        """
        from anora_core.knowledge.confidence import (
            compute_composite_confidence,
            detect_source_contradiction,
            heuristic_confidence_fallback,
            KNOWLEDGE_UNCERTAIN_NOTES,
            KNOWLEDGE_CLARIFICATION_REQUESTS,
            KNOWLEDGE_CONFLICTING_SOURCES,
        )

        # --- Detect contradictions among sources --------------------------
        has_contradiction, side_a, side_b = detect_source_contradiction(
            source_dicts,
        )

        # --- LLM self-score (heuristic fallback — no LLM call needed) ----
        llm_self_score = heuristic_confidence_fallback(llm_answer)

        # --- Compute composite score -------------------------------------
        composite = compute_composite_confidence(
            kb_match_score=kb_match_score,
            source_count=len(sources),
            has_contradiction=has_contradiction,
            llm_self_score=llm_self_score,
        )

        # --- Read thresholds from config ----------------------------------
        high_threshold = float(
            self._cfg.get("knowledge_confidence_threshold", 0.6)
        )
        low_threshold = float(
            self._cfg.get("knowledge_ask_clarification_threshold", 0.4)
        )

        # --- Resolve language for localised messages ----------------------
        lang_name = (
            self._resolve_language_name_fn(response_language) or "english"
        )

        # --- Audit the composite score ------------------------------------
        self._audit_fn({
            "type": "knowledge_composite_confidence",
            "composite": round(composite, 4),
            "kb_match_score": round(kb_match_score, 4),
            "source_count": len(sources),
            "has_contradiction": has_contradiction,
            "llm_self_score": round(llm_self_score, 4),
            "high_threshold": high_threshold,
            "low_threshold": low_threshold,
            "query": text[:200],
        })

        # --- Conflicting sources: show both sides -------------------------
        if has_contradiction and side_a and side_b:
            template = KNOWLEDGE_CONFLICTING_SOURCES.get(
                lang_name, KNOWLEDGE_CONFLICTING_SOURCES["english"],
            )
            conflict_answer = template.format(
                side_a=side_a, side_b=side_b,
            )
            return conflict_answer, composite

        # --- High confidence: answer normally -----------------------------
        if composite >= high_threshold:
            return llm_answer, composite

        # --- Medium confidence: answer with uncertainty note --------------
        if composite >= low_threshold:
            note = KNOWLEDGE_UNCERTAIN_NOTES.get(
                lang_name, KNOWLEDGE_UNCERTAIN_NOTES["english"],
            )
            # Don't duplicate the note if it's already present
            if note.lower() not in llm_answer.lower():
                return f"{note} {llm_answer}", composite
            return llm_answer, composite

        # --- Low confidence: ask for clarification ------------------------
        clarification = KNOWLEDGE_CLARIFICATION_REQUESTS.get(
            lang_name, KNOWLEDGE_CLARIFICATION_REQUESTS["english"],
        )
        return clarification, composite

    # ------------------------------------------------------------------
    # Web fallback
    # ------------------------------------------------------------------

    def _try_web_fallback(self, text: str, response_language: str) -> Optional[str]:
        """Gather web context and try LLM with it; returns answer or None."""
        from anora_core.knowledge.web import gather_web_context
        web_ctx = gather_web_context(text)
        if not web_ctx:
            return None

        from anora_core.knowledge.llm import try_local_llm
        return try_local_llm(
            text, self._cfg,
            conversation_get_fn=self._conversation_get_fn,
            conversation_summary_get_fn=self._conversation_summary_get_fn,
            load_json_fn=self._load_json_fn,
            audit_fn=self._audit_fn,
            resolve_language_name_fn=self._resolve_language_name_fn,
            current_response_language_fn=self._current_response_language_fn,
            response_language=response_language,
            web_context=web_ctx,
        )
