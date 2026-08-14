"""Tests for B5: reasoning chain learning (store & reuse successful decompositions)."""

import unittest
from unittest.mock import patch, MagicMock

from anora_core.knowledge.reasoning import (
    ReasoningStep,
    ReasoningTrace,
    _normalise_chain_key,
    _chain_steps_from_proc,
    _query_similarity,
    _stash_pending_chain,
    _set_last_trace,
    confirm_pending_reasoning_chain,
    discard_pending_reasoning_chain,
    get_last_reasoning_trace,
    has_pending_reasoning_chain,
    is_correction,
    lookup_cached_chain,
    _CHAIN_NAME_PREFIX,
)


class TestCorrectionDetection(unittest.TestCase):
    def test_correction_signals_detected(self):
        self.assertTrue(is_correction("no, that's wrong"))
        self.assertTrue(is_correction("Actually the capital is Brussels"))
        self.assertTrue(is_correction("That is incorrect"))
        self.assertTrue(is_correction("Fout, het is anders"))
        self.assertTrue(is_correction("Non, c'est faux"))
        self.assertTrue(is_correction("I meant something else"))

    def test_normal_messages_not_correction(self):
        self.assertFalse(is_correction("What is the weather today?"))
        self.assertFalse(is_correction("Compare prices of electricity"))
        self.assertFalse(is_correction("Thank you"))
        self.assertFalse(is_correction("Tell me about Belgium"))


class TestChainKey(unittest.TestCase):
    def test_normalise_chain_key(self):
        key = _normalise_chain_key("Compare electricity prices in Belgium")
        self.assertTrue(key.startswith(_CHAIN_NAME_PREFIX))
        self.assertIn("compare electricity prices", key)

    def test_normalise_strips_extra_whitespace(self):
        key = _normalise_chain_key("  lots   of   spaces  ")
        self.assertNotIn("  ", key.replace(_CHAIN_NAME_PREFIX, ""))


class TestQuerySimilarity(unittest.TestCase):
    def test_identical(self):
        self.assertAlmostEqual(
            _query_similarity("compare prices in Belgium", "compare prices in Belgium"),
            1.0,
        )

    def test_overlap(self):
        score = _query_similarity(
            "compare electricity prices in Belgium",
            "compare gas prices in Belgium",
        )
        self.assertGreater(score, 0.4)

    def test_no_overlap(self):
        score = _query_similarity("the weather today", "quantum physics equations")
        self.assertLess(score, 0.2)


class TestChainStepsFromProc(unittest.TestCase):
    def test_parses_stored_format(self):
        proc = {
            "steps": [
                "[electricity prices Belgium] Find current rates",
                "[gas prices Belgium] Find current gas rates",
                "[] Synthesise comparison",
            ]
        }
        result = _chain_steps_from_proc(proc)
        self.assertIsNotNone(result)
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0]["query"], "electricity prices Belgium")
        self.assertEqual(result[0]["goal"], "Find current rates")
        self.assertEqual(result[2]["query"], "")
        self.assertIn("Synthesise", result[2]["goal"])

    def test_returns_none_for_too_few_steps(self):
        self.assertIsNone(_chain_steps_from_proc({"steps": ["one step"]}))
        self.assertIsNone(_chain_steps_from_proc({"steps": []}))


class TestPendingChainLifecycle(unittest.TestCase):
    def setUp(self):
        discard_pending_reasoning_chain()

    def test_stash_and_check(self):
        self.assertFalse(has_pending_reasoning_chain())
        _stash_pending_chain(
            "test query",
            [{"query": "q1", "goal": "g1"}, {"query": "", "goal": "synthesise"}],
            lambda _: None,
        )
        self.assertTrue(has_pending_reasoning_chain())

    def test_discard_clears(self):
        _stash_pending_chain(
            "test",
            [{"query": "a", "goal": "b"}, {"query": "", "goal": "c"}],
            lambda _: None,
        )
        discard_pending_reasoning_chain()
        self.assertFalse(has_pending_reasoning_chain())

    @patch("anora_core.memory.store.procedural_set")
    def test_confirm_persists(self, mock_ps):
        _stash_pending_chain(
            "compare electricity prices",
            [
                {"query": "electricity prices BE", "goal": "Find rates"},
                {"query": "", "goal": "Combine"},
            ],
            lambda _: None,
        )
        confirm_pending_reasoning_chain()
        self.assertFalse(has_pending_reasoning_chain())
        mock_ps.assert_called_once()
        call_kwargs = mock_ps.call_args
        self.assertEqual(call_kwargs.kwargs.get("source", ""), "reasoning_chain")


class TestLookupCachedChain(unittest.TestCase):
    @patch("anora_core.memory.store.procedural_get")
    @patch("anora_core.memory.store.procedural_search")
    def test_exact_match(self, mock_search, mock_get):
        mock_get.return_value = {
            "source": "reasoning_chain",
            "steps": [
                "[q1] goal1",
                "[q2] goal2",
                "[] synthesise",
            ],
        }
        result = lookup_cached_chain("some query", {})
        self.assertIsNotNone(result)
        self.assertEqual(len(result), 3)
        mock_search.assert_not_called()

    @patch("anora_core.memory.store.procedural_get")
    @patch("anora_core.memory.store.procedural_search")
    def test_disabled_returns_none(self, mock_search, mock_get):
        result = lookup_cached_chain("query", {"reasoning_chain_learning_enabled": False})
        self.assertIsNone(result)
        mock_get.assert_not_called()


# ── 5B.1: Structured chain-of-thought tracking ──────────────────────────

class TestReasoningStep(unittest.TestCase):
    def test_default_status_pending(self):
        s = ReasoningStep(number=1, goal="Find tax rate")
        self.assertEqual(s.status, "pending")

    def test_source_and_findings(self):
        s = ReasoningStep(number=1, goal="Search", query="tax Belgium", source="web_search")
        s.findings = "21% VAT rate"
        s.status = "completed"
        d = s.to_dict()
        self.assertEqual(d["source"], "web_search")
        self.assertEqual(d["findings"], "21% VAT rate")
        self.assertEqual(d["status"], "completed")

    def test_elapsed_tracking(self):
        s = ReasoningStep(number=2, goal="Lookup", elapsed_seconds=1.23)
        self.assertAlmostEqual(s.elapsed_seconds, 1.23)

    def test_to_dict_keys(self):
        s = ReasoningStep(number=1, goal="g")
        d = s.to_dict()
        expected = {"number", "goal", "query", "status", "source",
                    "source_urls", "findings", "elapsed_seconds"}
        self.assertEqual(set(d.keys()), expected)


class TestReasoningTrace(unittest.TestCase):
    def test_empty_trace(self):
        t = ReasoningTrace(query="test?")
        self.assertEqual(t.query, "test?")
        self.assertEqual(t.steps, [])
        self.assertEqual(t.answer, "")
        self.assertFalse(t.from_cache)

    def test_trace_with_steps(self):
        s1 = ReasoningStep(number=1, goal="A", status="completed", source="web_search")
        s2 = ReasoningStep(number=2, goal="Synthesise", status="completed", source="synthesis")
        t = ReasoningTrace(query="q", steps=[s1, s2], answer="Final.")
        d = t.to_dict()
        self.assertEqual(len(d["steps"]), 2)
        self.assertEqual(d["answer"], "Final.")

    def test_summary_output(self):
        s1 = ReasoningStep(number=1, goal="Find rates", status="completed", source="web_search")
        s2 = ReasoningStep(number=2, goal="Combine", status="completed", source="synthesis")
        t = ReasoningTrace(query="tax?", steps=[s1, s2], answer="21%", total_elapsed_seconds=2.5)
        summary = t.summary()
        self.assertIn("tax?", summary)
        self.assertIn("Find rates", summary)
        self.assertIn("web_search", summary)
        self.assertIn("2.50s", summary)

    def test_from_cache_flag(self):
        t = ReasoningTrace(query="q", from_cache=True)
        self.assertTrue(t.from_cache)
        self.assertTrue(t.to_dict()["from_cache"])


class TestLastReasoningTrace(unittest.TestCase):
    def test_set_and_get(self):
        t = ReasoningTrace(query="hello")
        _set_last_trace(t)
        retrieved = get_last_reasoning_trace()
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.query, "hello")

    def test_overwrite(self):
        _set_last_trace(ReasoningTrace(query="first"))
        _set_last_trace(ReasoningTrace(query="second"))
        self.assertEqual(get_last_reasoning_trace().query, "second")


if __name__ == "__main__":
    unittest.main()
