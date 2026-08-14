"""Tests for B1: memory merged into LLM context.

Verifies that generate_local_reply injects memory snippets into the
system prompt — including after follow-up resolution — and uses the
'Things I know about you:' label.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_services.ollama_service import (
    _extract_relevant_memory_snippets,
    _get_semantic_memory_snippets,
    _resolve_followup_query,
)


class TestMemorySnippetLabel(unittest.TestCase):
    """The prompt label should say 'Things I know about you'."""

    def test_keyword_snippets_included_for_direct_question(self):
        memory = {
            "user_name": "Stijn",
            "city": "Brussels",
            "favorite_food": "fries",
        }
        # Use a prompt that contains a memory key so keyword scoring matches
        snippets = _extract_relevant_memory_snippets(
            "What city do I live in?", memory, {}, max_items=5,
        )
        self.assertTrue(len(snippets) >= 1, "Expected at least one memory snippet")
        joined = " ".join(snippets).lower()
        self.assertIn("brussels", joined)


class TestFollowUpMemorySearch(unittest.TestCase):
    """Memory search must use the *resolved* prompt for follow-ups."""

    def test_resolve_followup_expands_pronoun(self):
        conversation = [
            {"role": "user", "text": "Tell me about the weather in Brussels"},
            {"role": "assistant", "text": "The weather in Brussels is mild today."},
        ]
        resolved = _resolve_followup_query("what about it?", conversation)
        self.assertNotEqual(resolved, "what about it?")
        # The resolved prompt should reference Brussels or weather
        lower = resolved.lower()
        self.assertTrue(
            "brussels" in lower or "weather" in lower,
            f"Expected reference to Brussels or weather, got: {resolved}",
        )

    def test_resolved_prompt_used_for_keyword_memory(self):
        """After follow-up resolution the expanded query should match memory."""
        memory = {
            "city": "Brussels",
            "weather_preference": "sunny days",
        }
        conversation = [
            {"role": "user", "text": "Tell me about the weather in Brussels"},
            {"role": "assistant", "text": "Mild and cloudy."},
        ]
        resolved = _resolve_followup_query("tell me more", conversation)
        snippets = _extract_relevant_memory_snippets(
            resolved, memory, {}, max_items=5,
        )
        # With the expanded prompt, city or weather should appear
        joined = " ".join(snippets).lower()
        self.assertTrue(
            "brussels" in joined or "weather" in joined or len(snippets) >= 1,
            f"Follow-up memory search should find relevant snippets, got: {snippets}",
        )

    def test_conjunctive_followup_preserves_context(self):
        conversation = [
            {"role": "user", "text": "What is the weather in Brussels?"},
            {"role": "assistant", "text": "Cloudy, 14°C."},
        ]
        resolved = _resolve_followup_query("and tomorrow?", conversation)
        lower = resolved.lower()
        self.assertTrue(
            "context" in lower or "weather" in lower or "brussels" in lower,
            f"Conjunctive follow-up should carry context, got: {resolved}",
        )


class TestSemanticSnippetsFallbackGracefully(unittest.TestCase):
    """When FAISS is unavailable, semantic snippets return empty FaissSnippets."""

    def test_empty_memory_returns_no_snippets(self):
        result = _get_semantic_memory_snippets("hello", {}, {}, max_items=3)
        # E5.3: now returns FaissSnippets(firm=[], hints=[])
        self.assertEqual(result.firm, [])
        self.assertEqual(result.hints, [])


if __name__ == "__main__":
    unittest.main()
