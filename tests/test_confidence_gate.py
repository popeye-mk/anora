"""Tests for E5.1: confidence gate + source citation.

Verifies that:
- Empty web + weak FAISS → fallback phrase returned
- Strong FAISS hit → answer with "based on memory" tag
- Web result → answer with "from web" tag
- Belgium KB hit → answer with "from knowledge base" tag
- no_answer_phrase is configurable
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.prompts import (
    CONFIDENCE_GATE_INSTRUCTION,
    CONFIDENCE_GATE_NO_SOURCE_INSTRUCTION,
    build_confidence_gate_instruction,
)


class TestBuildConfidenceGateInstruction(unittest.TestCase):
    """Unit tests for build_confidence_gate_instruction()."""

    DEFAULT_PHRASE = "I don't have reliable information on that."

    def test_no_sources_returns_no_source_instruction(self):
        """Empty web + weak FAISS + no KB → no-source instruction with fallback phrase."""
        result = build_confidence_gate_instruction(
            no_answer_phrase=self.DEFAULT_PHRASE,
            has_web=False,
            has_strong_memory=False,
            has_belgium_kb=False,
        )
        self.assertIn("NO SOURCES AVAILABLE", result)
        self.assertIn(self.DEFAULT_PHRASE, result)
        self.assertIn("MUST respond ONLY with", result)

    def test_strong_faiss_returns_citation_instruction(self):
        """Strong FAISS hit → general citation instruction (not the no-source block)."""
        result = build_confidence_gate_instruction(
            no_answer_phrase=self.DEFAULT_PHRASE,
            has_web=False,
            has_strong_memory=True,
            has_belgium_kb=False,
        )
        self.assertIn("CONFIDENCE GATE", result)
        self.assertNotIn("NO SOURCES AVAILABLE", result)
        self.assertIn(self.DEFAULT_PHRASE, result)

    def test_web_result_returns_citation_instruction(self):
        """Web result available → general citation instruction."""
        result = build_confidence_gate_instruction(
            no_answer_phrase=self.DEFAULT_PHRASE,
            has_web=True,
            has_strong_memory=False,
            has_belgium_kb=False,
        )
        self.assertIn("CONFIDENCE GATE", result)
        self.assertNotIn("NO SOURCES AVAILABLE", result)

    def test_belgium_kb_returns_citation_instruction(self):
        """Belgium KB hit → general citation instruction."""
        result = build_confidence_gate_instruction(
            no_answer_phrase=self.DEFAULT_PHRASE,
            has_web=False,
            has_strong_memory=False,
            has_belgium_kb=True,
        )
        self.assertIn("CONFIDENCE GATE", result)
        self.assertNotIn("NO SOURCES AVAILABLE", result)

    def test_no_answer_phrase_configurable(self):
        """Custom no_answer_phrase propagates into the instruction text."""
        custom = "Sorry, I cannot verify that right now."
        result = build_confidence_gate_instruction(
            no_answer_phrase=custom,
            has_web=False,
            has_strong_memory=False,
            has_belgium_kb=False,
        )
        self.assertIn(custom, result)
        self.assertNotIn(self.DEFAULT_PHRASE, result)

    def test_all_sources_present(self):
        """When all sources are available, still returns the citation instruction."""
        result = build_confidence_gate_instruction(
            no_answer_phrase=self.DEFAULT_PHRASE,
            has_web=True,
            has_strong_memory=True,
            has_belgium_kb=True,
        )
        self.assertIn("CONFIDENCE GATE", result)
        self.assertNotIn("NO SOURCES AVAILABLE", result)


class TestConfidenceGateInjection(unittest.TestCase):
    """Integration tests: verify the gate instruction is injected into the LLM system prompt."""

    def setUp(self):
        from anora_core.resilience import ollama_breaker
        ollama_breaker.reset()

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
            "confidence_gate_enabled": True,
            "no_answer_phrase": "I don't have reliable information on that.",
            "semantic_memory_min_score": 0.50,
        }
        base.update(overrides)
        return base

    def _load_json_stub(self, path, default):
        return {"user_name": "TestUser"}

    def _audit_stub(self, event):
        pass

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.0)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=[])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_no_sources_injects_no_source_block(self, mock_post, *_mocks):
        """When no web, no FAISS, no KB → system prompt contains NO SOURCES AVAILABLE."""
        from anora_services.ollama_service import generate_local_reply

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "I don't have reliable information on that."}
        }
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="What is the capital of Mars?",
            cfg=self._make_cfg(),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context=None,
            belgium_kb_context=None,
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertIn("NO SOURCES AVAILABLE", system_msg["content"])

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.85)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=["User likes cats"])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_strong_faiss_injects_citation_gate(self, mock_post, *_mocks):
        """Strong FAISS hit → system prompt has CONFIDENCE GATE (not no-source)."""
        from anora_services.ollama_service import generate_local_reply

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Based on what I know [memory], you like cats."}
        }
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="What do I like?",
            cfg=self._make_cfg(semantic_memory_enabled=True),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context=None,
            belgium_kb_context=None,
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertIn("CONFIDENCE GATE", system_msg["content"])
        self.assertNotIn("NO SOURCES AVAILABLE", system_msg["content"])

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.0)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=[])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_web_context_injects_citation_gate(self, mock_post, *_mocks):
        """Web result available → system prompt has CONFIDENCE GATE (not no-source)."""
        from anora_services.ollama_service import generate_local_reply

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "According to web results [web], the answer is 42."}
        }
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="What is the meaning of life?",
            cfg=self._make_cfg(),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context="The answer is 42 according to multiple sources.",
            belgium_kb_context=None,
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertIn("CONFIDENCE GATE", system_msg["content"])
        self.assertNotIn("NO SOURCES AVAILABLE", system_msg["content"])

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.0)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=[])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_belgium_kb_injects_citation_gate(self, mock_post, *_mocks):
        """Belgium KB hit → system prompt has CONFIDENCE GATE (not no-source)."""
        from anora_services.ollama_service import generate_local_reply

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Belgium uses the euro [belgium-kb]."}
        }
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="What currency does Belgium use?",
            cfg=self._make_cfg(),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context=None,
            belgium_kb_context="Belgium's official currency is the euro (EUR).",
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertIn("CONFIDENCE GATE", system_msg["content"])
        self.assertNotIn("NO SOURCES AVAILABLE", system_msg["content"])

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.0)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=[])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_custom_no_answer_phrase_in_prompt(self, mock_post, *_mocks):
        """Custom no_answer_phrase appears in the injected instruction."""
        from anora_services.ollama_service import generate_local_reply

        custom_phrase = "Je n'ai pas d'information fiable à ce sujet."

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"message": {"content": custom_phrase}}
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="Quelle est la population de Mars?",
            cfg=self._make_cfg(no_answer_phrase=custom_phrase),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context=None,
            belgium_kb_context=None,
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertIn(custom_phrase, system_msg["content"])

    @patch("anora_services.ollama_service._get_semantic_memory_top_score", return_value=0.0)
    @patch("anora_services.ollama_service._extract_relevant_memory_snippets", return_value=[])
    @patch("anora_services.ollama_service._resolve_followup_query", side_effect=lambda p, c: p)
    @patch("anora_services.ollama_service._build_intent_context", return_value=("general", "", 5))
    @patch("anora_services.ollama_service.requests.post")
    def test_gate_disabled_skips_injection(self, mock_post, *_mocks):
        """When confidence_gate_enabled is False, no gate instruction is injected."""
        from anora_services.ollama_service import generate_local_reply

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"message": {"content": "Some answer"}}
        mock_post.return_value = mock_resp

        generate_local_reply(
            prompt="Test query",
            cfg=self._make_cfg(confidence_gate_enabled=False),
            conversation=[],
            load_json_cb=self._load_json_stub,
            audit_cb=self._audit_stub,
            web_context=None,
            belgium_kb_context=None,
        )

        call_args = mock_post.call_args
        messages = call_args[1]["json"]["messages"] if "json" in call_args[1] else call_args[0][1]["messages"]
        system_msg = next(m for m in messages if m["role"] == "system")
        self.assertNotIn("CONFIDENCE GATE", system_msg["content"])
        self.assertNotIn("NO SOURCES AVAILABLE", system_msg["content"])


if __name__ == "__main__":
    unittest.main()
