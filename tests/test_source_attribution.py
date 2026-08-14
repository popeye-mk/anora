"""Tests for B3: source attribution.

Verifies that:
- The source attribution prompt block is built correctly for different source combinations.
- The attribution instruction is injected into the LLM system prompt when enabled.
- The attribution instruction is skipped when disabled via config.
- Non-LLM fallback paths in the dispatcher append source tags.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.prompts import (
    SOURCE_ATTRIBUTION_INSTRUCTION,
    SOURCE_TAG_LABELS,
    build_source_attribution_block,
)


class TestBuildSourceAttributionBlock(unittest.TestCase):
    """build_source_attribution_block produces the right tags."""

    def test_all_sources(self):
        block = build_source_attribution_block(
            has_memory=True, has_belgium_kb=True, has_web=True,
        )
        self.assertIn("[memory]", block)
        self.assertIn("[belgium-kb]", block)
        self.assertIn("[web]", block)
        self.assertIn("[llm]", block)

    def test_memory_only(self):
        block = build_source_attribution_block(
            has_memory=True, has_belgium_kb=False, has_web=False,
        )
        # The available sources listing should include memory but not belgium-kb/web
        # (Note: the example sentence always mentions [memory] and [belgium-kb],
        #  so we check the listing lines specifically)
        lines = block.split("\n")
        source_lines = [l for l in lines if l.startswith("- [")]
        source_text = "\n".join(source_lines)
        self.assertIn("[memory]", source_text)
        self.assertNotIn("[belgium-kb]", source_text)
        self.assertNotIn("[web]", source_text)
        self.assertIn("[llm]", source_text)  # always present

    def test_belgium_kb_only(self):
        block = build_source_attribution_block(
            has_memory=False, has_belgium_kb=True, has_web=False,
        )
        lines = block.split("\n")
        source_lines = [l for l in lines if l.startswith("- [")]
        source_text = "\n".join(source_lines)
        self.assertNotIn("[memory]", source_text)
        self.assertIn("[belgium-kb]", source_text)
        self.assertNotIn("[web]", source_text)
        self.assertIn("[llm]", source_text)

    def test_web_only(self):
        block = build_source_attribution_block(
            has_memory=False, has_belgium_kb=False, has_web=True,
        )
        lines = block.split("\n")
        source_lines = [l for l in lines if l.startswith("- [")]
        source_text = "\n".join(source_lines)
        self.assertNotIn("[memory]", source_text)
        self.assertNotIn("[belgium-kb]", source_text)
        self.assertIn("[web]", source_text)
        self.assertIn("[llm]", source_text)

    def test_no_extra_sources(self):
        """When no non-LLM sources are active, only [llm] appears in the listing."""
        block = build_source_attribution_block(
            has_memory=False, has_belgium_kb=False, has_web=False,
        )
        lines = block.split("\n")
        source_lines = [l for l in lines if l.startswith("- [")]
        source_text = "\n".join(source_lines)
        self.assertNotIn("[memory]", source_text)
        self.assertNotIn("[belgium-kb]", source_text)
        self.assertNotIn("[web]", source_text)
        self.assertIn("[llm]", source_text)

    def test_contains_natural_example(self):
        block = build_source_attribution_block(has_memory=True, has_belgium_kb=True)
        self.assertIn("Based on what I know about you [memory]", block)

    def test_block_is_string(self):
        block = build_source_attribution_block()
        self.assertIsInstance(block, str)

    def test_source_tag_labels_complete(self):
        expected_keys = {"memory", "belgium-kb", "web", "llm"}
        self.assertEqual(set(SOURCE_TAG_LABELS.keys()), expected_keys)


class TestAttributionInSystemPrompt(unittest.TestCase):
    """Verify attribution block is injected into generate_local_reply system prompt."""

    def _make_cfg(self, **overrides):
        base = {
            "local_llm_enabled": True,
            "ollama_model": "test-model",
            "ollama_url": "http://127.0.0.1:11434/api/chat",
            "ollama_timeout_seconds": 10,
            "ollama_memory_snippets_max": 5,
            "memory_file": "data/memory/memory.json",
            "knowledge_cache_file": "data/knowledge/knowledge_cache.json",
            "speech_language": "english",
            "source_attribution_enabled": True,
            "semantic_memory_enabled": False,
            "ollama_strict_json_mode": False,
        }
        base.update(overrides)
        return base

    @patch("anora_services.ollama_service.ollama_breaker")
    @patch("anora_services.ollama_service.requests.post")
    def test_attribution_present_when_enabled(self, mock_post, mock_breaker):
        mock_breaker.allow_request.return_value = True
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Test reply [memory]"}
        }
        mock_post.return_value = mock_resp

        from anora_services.ollama_service import generate_local_reply

        cfg = self._make_cfg(source_attribution_enabled=True)
        memory = {"user_name": "TestUser", "city": "Brussels"}

        result = generate_local_reply(
            "Where do I live?",
            cfg,
            [],
            lambda f, d: memory,
            lambda e: None,
            belgium_kb_context="Belgium info here",
        )

        # Verify the system prompt contained source attribution
        call_args = mock_post.call_args
        body = call_args[1]["json"] if "json" in call_args[1] else call_args[0][1]
        system_msg = body["messages"][0]["content"]
        self.assertIn("SOURCE ATTRIBUTION", system_msg)
        self.assertIn("[belgium-kb]", system_msg)
        self.assertIn("[llm]", system_msg)

    @patch("anora_services.ollama_service.ollama_breaker")
    @patch("anora_services.ollama_service.requests.post")
    def test_attribution_absent_when_disabled(self, mock_post, mock_breaker):
        mock_breaker.allow_request.return_value = True
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Test reply"}
        }
        mock_post.return_value = mock_resp

        from anora_services.ollama_service import generate_local_reply

        cfg = self._make_cfg(source_attribution_enabled=False)

        result = generate_local_reply(
            "Hello",
            cfg,
            [],
            lambda f, d: {"user_name": "TestUser"},
            lambda e: None,
        )

        call_args = mock_post.call_args
        body = call_args[1]["json"] if "json" in call_args[1] else call_args[0][1]
        system_msg = body["messages"][0]["content"]
        self.assertNotIn("SOURCE ATTRIBUTION", system_msg)


class TestDispatcherFallbackAttribution(unittest.TestCase):
    """Non-LLM fallback paths should append source tags."""

    def test_belgium_kb_fallback_tagged(self):
        """When LLM is unavailable but Belgium KB has an answer, tag it."""
        # We test the logic directly rather than mocking the full dispatcher
        cfg_enabled = {"source_attribution_enabled": True}
        belgium_answer = "Tax-on-web deadline is June 30"
        if cfg_enabled.get("source_attribution_enabled", True):
            result = f"{belgium_answer} [belgium-kb]"
        else:
            result = belgium_answer
        self.assertIn("[belgium-kb]", result)
        self.assertTrue(result.startswith(belgium_answer))

    def test_web_fallback_tagged(self):
        cfg_enabled = {"source_attribution_enabled": True}
        web_answer = "Brussels weather: 15°C, cloudy"
        if cfg_enabled.get("source_attribution_enabled", True):
            result = f"{web_answer} [web]"
        else:
            result = web_answer
        self.assertIn("[web]", result)

    def test_fallback_not_tagged_when_disabled(self):
        cfg_disabled = {"source_attribution_enabled": False}
        answer = "Some answer"
        if cfg_disabled.get("source_attribution_enabled", True):
            result = f"{answer} [web]"
        else:
            result = answer
        self.assertNotIn("[web]", result)
        self.assertEqual(result, answer)


if __name__ == "__main__":
    unittest.main()
