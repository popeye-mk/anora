"""Tests for H7 coordinator-first orchestration.

Validates:
- try_coordinator_route is called in the dispatcher hot path
- Single-agent routing returns a CommandResult when an agent handles it
- Sequential conversation→knowledge routing for questions
- Fall-through to None when no agent handles the request
- Config guard disables coordinator routing when opt-out
- Response synthesis helpers
- Dispatcher integration: coordinator result goes through finalize_response
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch, create_autospec

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus
from anora_core.knowledge.web import CommandResult
from anora_core.profile.query_adaptation import QueryAdaptation
from anora_core.runtime import coordinator_orchestration as co
from anora_core.runtime import dispatcher


# ---------------------------------------------------------------------------
# Unit tests for synthesis helpers
# ---------------------------------------------------------------------------

class TestSynthesizeSingle(unittest.TestCase):

    def test_success_result_returns_command_result(self):
        result = AgentResult.success("Hello world", confidence=0.9)
        cr = co._synthesize_single(result)
        self.assertIsNotNone(cr)
        self.assertTrue(cr.ok)
        self.assertEqual(cr.message, "Hello world")

    def test_declined_result_returns_none(self):
        result = AgentResult.declined("nope")
        self.assertIsNone(co._synthesize_single(result))

    def test_error_result_returns_none(self):
        result = AgentResult.error("boom")
        self.assertIsNone(co._synthesize_single(result))

    def test_empty_body_returns_none(self):
        result = AgentResult(status=AgentStatus.SUCCESS, body="   ")
        self.assertIsNone(co._synthesize_single(result))


class TestSynthesizeSequential(unittest.TestCase):

    def test_returns_answer_result_only(self):
        enrichment = AgentResult.success("topic=weather", confidence=0.5)
        answer = AgentResult.success("It will rain tomorrow", confidence=0.85)
        cr = co._synthesize_sequential(enrichment, answer)
        self.assertIsNotNone(cr)
        self.assertTrue(cr.ok)
        self.assertEqual(cr.message, "It will rain tomorrow")

    def test_declined_answer_returns_none(self):
        enrichment = AgentResult.success("topic=weather", confidence=0.5)
        answer = AgentResult.declined("no answer")
        self.assertIsNone(co._synthesize_sequential(enrichment, answer))


class TestFinalResponseSynthesis(unittest.TestCase):
    """End-to-end: agent result → synthesize → CommandResult with finalize."""

    def test_single_agent_success_produces_final_command_result(self):
        """Single-agent success is synthesized into a finalized CommandResult."""
        result = AgentResult.success("Task added!", confidence=0.95,
                                     sources=["workflow"])
        cr = co._synthesize_single(result)
        self.assertIsNotNone(cr)
        self.assertTrue(cr.ok)
        self.assertEqual(cr.message, "Task added!")
        # CommandResult is the terminal type: no further wrapping needed
        self.assertIsInstance(cr, CommandResult)

    def test_sequential_success_produces_final_command_result(self):
        """Sequential enrichment+answer is synthesized into a finalized CommandResult."""
        enrichment = AgentResult.success(
            "topic=geography", confidence=0.5,
            data={"resolved_query": "capital of Belgium", "topic": "geography"},
            sources=["conversation"],
        )
        answer = AgentResult.success(
            "Brussels is the capital of Belgium",
            confidence=0.92, sources=["kb"],
        )
        cr = co._synthesize_sequential(enrichment, answer)
        self.assertIsNotNone(cr)
        self.assertTrue(cr.ok)
        self.assertEqual(cr.message, "Brussels is the capital of Belgium")
        self.assertIsInstance(cr, CommandResult)

    def test_all_agents_decline_produces_none(self):
        """When every agent declines, synthesis returns None (fall-through)."""
        declined = AgentResult.declined("not my job")
        self.assertIsNone(co._synthesize_single(declined))
        answer_declined = AgentResult.declined("no answer")
        enrichment = AgentResult.success("enriched", confidence=0.5)
        self.assertIsNone(co._synthesize_sequential(enrichment, answer_declined))

    def test_synthesize_single_sets_agent_id(self):
        """_synthesize_single propagates agent_name to CommandResult.agent_id."""
        result = AgentResult.success("Done!", confidence=0.9)
        cr = co._synthesize_single(result, agent_name="workflow")
        self.assertIsNotNone(cr)
        self.assertEqual(cr.agent_id, "workflow")

    def test_synthesize_sequential_sets_knowledge_agent_id(self):
        """_synthesize_sequential sets agent_id='knowledge'."""
        enrichment = AgentResult.success("enriched", confidence=0.5)
        answer = AgentResult.success("The answer is 42.", confidence=0.9)
        cr = co._synthesize_sequential(enrichment, answer)
        self.assertIsNotNone(cr)
        self.assertEqual(cr.agent_id, "knowledge")


# ---------------------------------------------------------------------------
# Unit tests for try_coordinator_route
# ---------------------------------------------------------------------------

class _FakeAgent:
    """Minimal fake agent for testing coordinator orchestration."""

    def __init__(self, name, can_handle_val=False, result=None):
        self._name = name
        self._can_handle_val = can_handle_val
        self._result = result or AgentResult.declined("nope")

    @property
    def name(self):
        return self._name

    def can_handle(self, ctx):
        return self._can_handle_val

    def run(self, ctx):
        return self._result


class _FakeRegistry:
    def __init__(self, agents=None):
        self._agents = {a.name: a for a in (agents or [])}

    def get(self, name):
        return self._agents.get(name)


class _FakeCoordinator:
    pass


def _make_anora_mock(**overrides):
    a = SimpleNamespace(
        CFG={"coordinator_routing_enabled": True},
        audit=MagicMock(),
    )
    for k, v in overrides.items():
        setattr(a, k, v)
    return a


class TestTryCoordinatorRoute(unittest.TestCase):

    def _call(self, text="hello", anora_mock=None, registry=None,
              coordinator=None, **kwargs):
        anora_mock = anora_mock or _make_anora_mock()
        registry = registry or _FakeRegistry()
        coordinator = coordinator or _FakeCoordinator()

        defaults = dict(
            response_language="english",
            effective_expertise="intermediate",
            effective_tone="friendly",
            typed_input=True,
            gui_fast=False,
            on_chunk=None,
        )
        defaults.update(kwargs)

        with (
            patch.object(co, "_anora", return_value=anora_mock),
            patch.object(co, "_coordinator_cache", [coordinator]),
            patch.object(co, "_registry_cache", [registry]),
        ):
            return co.try_coordinator_route(text, **defaults)

    # -- Config guard ------------------------------------------------------

    def test_returns_none_when_disabled(self):
        a = _make_anora_mock(CFG={"coordinator_routing_enabled": False})
        result = self._call("add a task", anora_mock=a)
        self.assertIsNone(result)

    def test_returns_none_for_empty_text(self):
        self.assertIsNone(self._call(""))
        self.assertIsNone(self._call("   "))

    # -- Pattern 1: Single-agent route -------------------------------------

    def test_single_agent_handles_request(self):
        agent = _FakeAgent(
            "workflow",
            can_handle_val=True,
            result=AgentResult.success("Task added!", confidence=0.95,
                                       sources=["workflow"]),
        )
        registry = _FakeRegistry([agent])

        result = self._call("add task buy milk", registry=registry)
        self.assertIsNotNone(result)
        self.assertTrue(result.ok)
        self.assertEqual(result.message, "Task added!")

    def test_single_agent_declined_falls_through(self):
        agent = _FakeAgent("workflow", can_handle_val=True,
                           result=AgentResult.declined("nope"))
        registry = _FakeRegistry([agent])

        with patch("anora_core.knowledge.query.looks_like_question", return_value=False):
            result = self._call("random text", registry=registry)
        self.assertIsNone(result)

    def test_single_agent_skipped_when_cannot_handle(self):
        agent = _FakeAgent("workflow", can_handle_val=False)
        registry = _FakeRegistry([agent])

        with patch("anora_core.knowledge.query.looks_like_question", return_value=False):
            result = self._call("random text", registry=registry)
        self.assertIsNone(result)

    def test_single_agent_tries_all_domain_agents_in_order(self):
        workflow = _FakeAgent("workflow", can_handle_val=False)
        memory = _FakeAgent(
            "memory",
            can_handle_val=True,
            result=AgentResult.success("Found memory",
                                       confidence=0.8, sources=["memory"]),
        )
        profile = _FakeAgent("profile", can_handle_val=False)
        registry = _FakeRegistry([workflow, memory, profile])

        result = self._call("what did I tell you yesterday", registry=registry)
        self.assertIsNotNone(result)
        self.assertEqual(result.message, "Found memory")

    # -- Pattern 2: Sequential conversation→knowledge ----------------------

    def test_sequential_route_for_question(self):
        conv_agent = _FakeAgent(
            "conversation",
            can_handle_val=True,
            result=AgentResult.success(
                "enriched", confidence=0.5,
                data={"resolved_query": "tell me more about Brussels", "topic": "geography"},
                sources=["conversation"],
            ),
        )
        knowledge_agent = _FakeAgent(
            "knowledge",
            can_handle_val=True,
            result=AgentResult.success(
                "Brussels is the capital of Belgium",
                confidence=0.92, sources=["kb"],
            ),
        )
        # Domain agents that don't handle this
        workflow = _FakeAgent("workflow", can_handle_val=False)
        registry = _FakeRegistry([workflow, conv_agent, knowledge_agent])

        # H10: sequential route requires a proven follow-up signal
        with patch("anora_core.knowledge.query.looks_like_question", return_value=True):
            result = self._call("tell me more about Brussels", registry=registry)

        self.assertIsNotNone(result)
        self.assertTrue(result.ok)
        self.assertEqual(result.message, "Brussels is the capital of Belgium")

    def test_sequential_falls_through_when_not_question(self):
        conv = _FakeAgent("conversation", can_handle_val=True,
                          result=AgentResult.success("ok"))
        knowledge = _FakeAgent("knowledge", can_handle_val=True,
                               result=AgentResult.success("answer"))
        registry = _FakeRegistry([conv, knowledge])

        with patch("anora_core.knowledge.query.looks_like_question", return_value=False):
            result = self._call("play music", registry=registry)
        self.assertIsNone(result)

    def test_sequential_falls_through_when_knowledge_declines(self):
        conv = _FakeAgent(
            "conversation", can_handle_val=True,
            result=AgentResult.success("enriched"),
        )
        knowledge = _FakeAgent(
            "knowledge", can_handle_val=True,
            result=AgentResult.declined("cannot answer"),
        )
        registry = _FakeRegistry([conv, knowledge])

        # H10: proven follow-up signal required for sequential route
        with patch("anora_core.knowledge.query.looks_like_question", return_value=True):
            result = self._call("tell me more about life", registry=registry)
        self.assertIsNone(result)

    # -- Pattern 3: Full fall-through --------------------------------------

    def test_no_agent_handled_returns_none(self):
        registry = _FakeRegistry()
        with patch("anora_core.knowledge.query.looks_like_question", return_value=False):
            result = self._call("random gibberish", registry=registry)
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# H9: Trace output and fallback rules
# ---------------------------------------------------------------------------

class _ErrorAgent:
    """Agent that raises an exception during run()."""

    def __init__(self, name, error=None):
        self._name = name
        self._error = error or RuntimeError("agent crashed")

    @property
    def name(self):
        return self._name

    def can_handle(self, ctx):
        return True

    def run(self, ctx):
        raise self._error


class _SlowAgent:
    """Agent that blocks for a long time (simulated via result delay)."""

    def __init__(self, name, delay_s=0.0, result=None):
        self._name = name
        self._delay_s = delay_s
        self._result = result or AgentResult.success("slow answer")

    @property
    def name(self):
        return self._name

    def can_handle(self, ctx):
        return True

    def run(self, ctx):
        import time
        time.sleep(self._delay_s)
        return self._result


class TestH9FallbackRules(unittest.TestCase):
    """H9: agent failures and timeouts fall back to direct path."""

    def _call(self, text="hello", anora_mock=None, registry=None,
              coordinator=None, **kwargs):
        anora_mock = anora_mock or _make_anora_mock()
        registry = registry or _FakeRegistry()
        coordinator = coordinator or _FakeCoordinator()

        defaults = dict(
            response_language="english",
            effective_expertise="intermediate",
            effective_tone="friendly",
            typed_input=True,
            gui_fast=False,
            on_chunk=None,
        )
        defaults.update(kwargs)

        with (
            patch.object(co, "_anora", return_value=anora_mock),
            patch.object(co, "_coordinator_cache", [coordinator]),
            patch.object(co, "_registry_cache", [registry]),
        ):
            return co.try_coordinator_route(text, **defaults)

    def test_agent_exception_falls_back_to_none(self):
        """When a single-agent raises, coordinator returns None (fallback)."""
        agent = _ErrorAgent("workflow")
        registry = _FakeRegistry([agent])
        anora_mock = _make_anora_mock()

        result = self._call("add task test", anora_mock=anora_mock,
                            registry=registry)
        self.assertIsNone(result)
        # Audit was called with fallback event
        audit_calls = [c[0][0] for c in anora_mock.audit.call_args_list]
        fallback_calls = [c for c in audit_calls
                          if c.get("type") == "coordinator_fallback"]
        self.assertTrue(len(fallback_calls) > 0)
        self.assertEqual(fallback_calls[0]["agent"], "workflow")

    def test_agent_error_result_falls_back_to_none(self):
        """When agent.run() returns ERROR status, fall back to direct path."""
        agent = _FakeAgent(
            "workflow", can_handle_val=True,
            result=AgentResult.error("something went wrong"),
        )
        registry = _FakeRegistry([agent])
        anora_mock = _make_anora_mock()

        result = self._call("add task test", anora_mock=anora_mock,
                            registry=registry)
        self.assertIsNone(result)

    def test_sequential_conv_error_falls_back(self):
        """When conversation agent errors during sequential, fall back."""
        conv = _ErrorAgent("conversation")
        knowledge = _FakeAgent(
            "knowledge", can_handle_val=True,
            result=AgentResult.success("answer"),
        )
        registry = _FakeRegistry([conv, knowledge])
        anora_mock = _make_anora_mock()

        with patch("anora_core.knowledge.query.looks_like_question",
                    return_value=True):
            result = self._call("tell me more about taxes",
                                anora_mock=anora_mock, registry=registry)
        self.assertIsNone(result)

    def test_sequential_knowledge_error_falls_back(self):
        """When knowledge agent errors during sequential, fall back."""
        conv = _FakeAgent(
            "conversation", can_handle_val=True,
            result=AgentResult.success("enriched",
                                       data={"resolved_query": "tell me more"}),
        )
        knowledge = _FakeAgent(
            "knowledge", can_handle_val=True,
            result=AgentResult.error("LLM unavailable"),
        )
        registry = _FakeRegistry([conv, knowledge])
        anora_mock = _make_anora_mock()

        with patch("anora_core.knowledge.query.looks_like_question",
                    return_value=True):
            result = self._call("tell me more about taxes",
                                anora_mock=anora_mock, registry=registry)
        self.assertIsNone(result)
        fallback_calls = [c[0][0] for c in anora_mock.audit.call_args_list
                          if c[0][0].get("type") == "coordinator_fallback"]
        self.assertTrue(len(fallback_calls) > 0)
        self.assertEqual(fallback_calls[0]["agent"], "knowledge")

    def test_agent_timeout_falls_back(self):
        """Agent exceeding timeout returns None (fallback)."""
        agent = _SlowAgent("workflow", delay_s=5.0)
        registry = _FakeRegistry([agent])
        anora_mock = _make_anora_mock(
            CFG={"coordinator_routing_enabled": True,
                 "agent_timeout_seconds": 0.2},
        )

        result = self._call("add task test", anora_mock=anora_mock,
                            registry=registry)
        # Timeout → ERROR → fallback → None
        self.assertIsNone(result)

    def test_trace_emitted_on_single_agent_success(self):
        """Trace is emitted even on successful single-agent route."""
        agent = _FakeAgent(
            "workflow", can_handle_val=True,
            result=AgentResult.success("Done!", confidence=0.95,
                                       sources=["workflow"]),
        )
        registry = _FakeRegistry([agent])
        anora_mock = _make_anora_mock()

        with patch.object(co, "emit_trace") as mock_trace:
            result = self._call("add task buy milk",
                                anora_mock=anora_mock, registry=registry)
        self.assertIsNotNone(result)
        self.assertTrue(mock_trace.called)

    def test_trace_emitted_on_agent_error(self):
        """Trace is emitted when agent errors (for debugging)."""
        agent = _FakeAgent(
            "workflow", can_handle_val=True,
            result=AgentResult.error("crash"),
        )
        registry = _FakeRegistry([agent])
        anora_mock = _make_anora_mock()

        with patch.object(co, "emit_trace") as mock_trace:
            result = self._call("add task test",
                                anora_mock=anora_mock, registry=registry)
        self.assertIsNone(result)
        self.assertTrue(mock_trace.called)


# ---------------------------------------------------------------------------
# H10: Proven-path filter
# ---------------------------------------------------------------------------

class TestH10ProvenPathFilter(unittest.TestCase):
    """H10: only proven high-value flows go through sequential routing."""

    def test_is_proven_follow_up_english(self):
        self.assertTrue(co._is_proven_sequential_flow("tell me more about it"))
        self.assertTrue(co._is_proven_sequential_flow("what about Brussels?"))
        self.assertTrue(co._is_proven_sequential_flow("and tomorrow?"))
        self.assertTrue(co._is_proven_sequential_flow("you mentioned taxes"))
        self.assertTrue(co._is_proven_sequential_flow("elaborate on that"))

    def test_is_proven_follow_up_dutch(self):
        self.assertTrue(co._is_proven_sequential_flow("vertel meer over dat"))
        self.assertTrue(co._is_proven_sequential_flow("en morgen?"))
        self.assertTrue(co._is_proven_sequential_flow("je zei net iets"))

    def test_is_proven_follow_up_french(self):
        self.assertTrue(co._is_proven_sequential_flow("dis-moi plus"))
        self.assertTrue(co._is_proven_sequential_flow("et demain?"))
        self.assertTrue(co._is_proven_sequential_flow("tu as mentionné les taxes"))

    def test_generic_question_is_not_proven(self):
        """General questions should NOT use sequential route (H10)."""
        self.assertFalse(co._is_proven_sequential_flow("what is Brussels"))
        self.assertFalse(co._is_proven_sequential_flow("who is the king"))
        self.assertFalse(co._is_proven_sequential_flow("how many people live in Belgium"))

    def test_generic_question_falls_through_to_direct_path(self):
        """A generic question that is not a proven follow-up falls through."""
        conv = _FakeAgent(
            "conversation", can_handle_val=True,
            result=AgentResult.success("enriched"),
        )
        knowledge = _FakeAgent(
            "knowledge", can_handle_val=True,
            result=AgentResult.success("answer"),
        )
        registry = _FakeRegistry([conv, knowledge])
        anora_mock = _make_anora_mock()

        with (
            patch.object(co, "_anora", return_value=anora_mock),
            patch.object(co, "_coordinator_cache", [_FakeCoordinator()]),
            patch.object(co, "_registry_cache", [registry]),
            patch("anora_core.knowledge.query.looks_like_question",
                  return_value=True),
        ):
            result = co.try_coordinator_route(
                "what is the capital of Belgium",
                response_language="english",
                effective_expertise="intermediate",
                effective_tone="friendly",
                typed_input=True,
            )
        self.assertIsNone(result)

    def test_proven_follow_up_uses_sequential_route(self):
        """A proven follow-up question goes through coordinator."""
        conv = _FakeAgent(
            "conversation", can_handle_val=True,
            result=AgentResult.success(
                "enriched", confidence=0.5,
                data={"resolved_query": "elaborate on Brussels"},
                sources=["conversation"],
            ),
        )
        knowledge = _FakeAgent(
            "knowledge", can_handle_val=True,
            result=AgentResult.success(
                "Brussels is the capital...",
                confidence=0.9, sources=["kb"],
            ),
        )
        registry = _FakeRegistry([conv, knowledge])
        anora_mock = _make_anora_mock()

        with (
            patch.object(co, "_anora", return_value=anora_mock),
            patch.object(co, "_coordinator_cache", [_FakeCoordinator()]),
            patch.object(co, "_registry_cache", [registry]),
            patch("anora_core.knowledge.query.looks_like_question",
                  return_value=True),
        ):
            result = co.try_coordinator_route(
                "elaborate on Brussels",
                response_language="english",
                effective_expertise="intermediate",
                effective_tone="friendly",
                typed_input=True,
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.message, "Brussels is the capital...")


# ---------------------------------------------------------------------------
# H9: _run_agent_safe unit tests
# ---------------------------------------------------------------------------

class TestRunAgentSafe(unittest.TestCase):
    """Direct unit tests for the _run_agent_safe helper."""

    def test_normal_agent_returns_result(self):
        agent = _FakeAgent(
            "test", can_handle_val=True,
            result=AgentResult.success("ok", confidence=0.9),
        )
        ctx = co._build_context("hello", "english", "intermediate",
                                "friendly", True, False)
        result, elapsed = co._run_agent_safe(agent, ctx, timeout_s=5.0)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "ok")
        self.assertGreater(elapsed, 0)

    def test_exception_returns_error_result(self):
        agent = _ErrorAgent("test")
        ctx = co._build_context("hello", "english", "intermediate",
                                "friendly", True, False)
        result, elapsed = co._run_agent_safe(agent, ctx, timeout_s=5.0)
        self.assertEqual(result.status, AgentStatus.ERROR)
        self.assertIn("crashed", result.error_message)

    def test_timeout_returns_error_result(self):
        agent = _SlowAgent("test", delay_s=5.0)
        ctx = co._build_context("hello", "english", "intermediate",
                                "friendly", True, False)
        result, elapsed = co._run_agent_safe(agent, ctx, timeout_s=0.2)
        self.assertEqual(result.status, AgentStatus.ERROR)
        self.assertIn("timeout", result.error_message)


# ---------------------------------------------------------------------------
# Dispatcher integration: coordinator is wired into the hot path
# ---------------------------------------------------------------------------

class _NoOpThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


class TestDispatcherCoordinatorIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.speaker = SimpleNamespace(enabled=True)

    def _make_runtime(self):
        return SimpleNamespace(
            CFG={
                "assistant_name": "Anora",
                "coordinator_routing_enabled": True,
            },
            REG=SimpleNamespace(
                skills={},
                resolve=MagicMock(return_value=(None, "")),
                get_skill_catalog=MagicMock(return_value=None),
            ),
            _active_request_context=[None],
            _last_bot_reply=[None],
            RequestContext=lambda **kw: SimpleNamespace(**kw),
            detect_response_language=MagicMock(return_value="english"),
            propose_facts_from_text=MagicMock(),
            _maybe_summarize_evicted=MagicMock(),
            should_enforce_wake_word=MagicMock(return_value=False),
            extract_language_switch_request=MagicMock(return_value=None),
            audit=MagicMock(),
            resolve_language_name=MagicMock(return_value="english"),
            try_local_llm=MagicMock(return_value="mock reply"),
            _svc_classify_intent=MagicMock(return_value={
                "intent": "CHITCHAT", "sub_intent": "general",
                "confidence": 0.9, "source": "llm",
            }),
            should_try_online_fallback_for_unknown=MagicMock(return_value=False),
        )

    def test_coordinator_result_short_circuits_llm_classification(self):
        runtime = self._make_runtime()
        coord_result = CommandResult(True, "COORD_HANDLED")

        finalize_called = []

        def fake_finalize(result, text, intent, lang, last_reply, resolve_fn, **kwargs):
            finalize_called.append((result, intent))
            return result

        with (
            patch.object(dispatcher, "_anora", return_value=runtime),
            patch.object(dispatcher, "conversation_add", return_value=[]),
            patch.object(dispatcher, "conversation_get", return_value=[]),
            patch.object(dispatcher, "adapt_for_query",
                         return_value=QueryAdaptation()),
            patch.object(dispatcher, "localize_response_message",
                         side_effect=lambda m, _: m),
            patch.object(dispatcher, "resolve_references",
                         side_effect=lambda t, _: t),
            patch.object(dispatcher, "strip_wake_word_prefix",
                         side_effect=lambda t: (False, t)),
            patch.object(dispatcher, "_try_fast_path", return_value=None),
            patch.object(dispatcher, "_try_coordinator_route",
                         return_value=coord_result),
            patch.object(dispatcher, "_finalize_response",
                         side_effect=fake_finalize),
            patch.object(dispatcher, "_classify_and_prefetch",
                         side_effect=AssertionError(
                             "LLM classifier should not be called")),
            patch.object(dispatcher.threading, "Thread", _NoOpThread),
        ):
            result = dispatcher.handle_command(
                "add task buy milk",
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "COORD_HANDLED")
        # finalize was called with intent="coordinator"
        self.assertEqual(len(finalize_called), 1)
        self.assertEqual(finalize_called[0][1], "coordinator")

    def test_coordinator_none_falls_through_to_llm(self):
        runtime = self._make_runtime()

        classifier_called = []

        def fake_classify(*args, **kwargs):
            classifier_called.append(True)
            return (
                {"intent": "CHITCHAT", "sub_intent": "general",
                 "confidence": 0.9, "source": "llm"},
                None,
            )

        with (
            patch.object(dispatcher, "_anora", return_value=runtime),
            patch.object(dispatcher, "conversation_add", return_value=[]),
            patch.object(dispatcher, "conversation_get", return_value=[]),
            patch.object(dispatcher, "adapt_for_query",
                         return_value=QueryAdaptation()),
            patch.object(dispatcher, "localize_response_message",
                         side_effect=lambda m, _: m),
            patch.object(dispatcher, "resolve_references",
                         side_effect=lambda t, _: t),
            patch.object(dispatcher, "strip_wake_word_prefix",
                         side_effect=lambda t: (False, t)),
            patch.object(dispatcher, "_try_fast_path", return_value=None),
            patch.object(dispatcher, "_try_coordinator_route",
                         return_value=None),
            patch.object(dispatcher, "_classify_and_prefetch",
                         side_effect=fake_classify),
            patch.object(dispatcher, "_finalize_response",
                         side_effect=lambda result, *a, **kw: result),
            patch.object(dispatcher.threading, "Thread", _NoOpThread),
            patch("anora_core.runtime.dispatcher.looks_like_question",
                  return_value=False),
        ):
            runtime.try_local_llm = MagicMock(return_value="chitchat reply")
            result = dispatcher.handle_command(
                "let us chat",
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        # LLM classifier was called because coordinator returned None
        self.assertTrue(len(classifier_called) > 0)


class TestResetCoordinator(unittest.TestCase):

    def test_reset_clears_caches(self):
        co._coordinator_cache[0] = "something"
        co._registry_cache[0] = "something"
        co.reset_coordinator()
        self.assertIsNone(co._coordinator_cache[0])
        self.assertIsNone(co._registry_cache[0])


if __name__ == "__main__":
    unittest.main()
