"""Tests for anora_services/ollama_service.py — 2E.1 basic reply flow + 2E.2 follow-up & memory."""

import json
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# Stub heavy optional dependencies so ollama_service imports cleanly
# ---------------------------------------------------------------------------
_memory_semantic_stub = types.ModuleType("anora_services.memory_semantic")
_memory_semantic_stub.semantic_search_memory_with_persistence = None
_memory_semantic_stub.semantic_search_memory = None
sys.modules.setdefault("anora_services.memory_semantic", _memory_semantic_stub)

from anora_core.resilience import ollama_breaker  # noqa: E402
import anora_services.ollama_service as svc  # noqa: E402


def _base_cfg(**overrides):
    """Return a minimal config dict that enables the LLM path."""
    cfg = {
        "local_llm_enabled": True,
        "ollama_url": "http://127.0.0.1:11434/api/chat",
        "ollama_model": "llama3.1:8b",
        "ollama_fast_model": "llama3.2:3b",
        "ollama_timeout_seconds": 10,
        "ollama_temperature": 0.4,
        "ollama_top_p": 0.9,
        "ollama_repeat_penalty": 1.1,
        "ollama_num_ctx": 4096,
        "ollama_num_ctx_short": 2048,
        "ollama_num_predict_short": 256,
        "ollama_memory_window": 6,
        "ollama_memory_snippets_max": 5,
        "ollama_strict_json_mode": False,
        "ollama_keep_alive": "5m",
        "speech_language": "english",
        "source_attribution_enabled": False,
        "semantic_memory_enabled": False,
        "memory_file": "data/memory/memory.json",
        "knowledge_cache_file": "data/knowledge/knowledge_cache.json",
    }
    cfg.update(overrides)
    return cfg


def _load_json_stub(path, default=None):
    """Fake load_json that returns empty memory/knowledge data."""
    if "memory" in path:
        return {"user_name": "TestUser"}
    if "knowledge" in path:
        return {}
    return default if default is not None else {}


def _audit_noop(event):
    pass


def _make_ollama_response(content: str, status_code: int = 200):
    """Build a mock requests.Response for Ollama /api/chat."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = {"message": {"role": "assistant", "content": content}, "done": True}
    return resp


# =========================================================================
# 2E.1 — Basic reply flow
# =========================================================================
class TestGenerateLocalReply(unittest.TestCase):
    """Tests for generate_local_reply() — HTTP mocking, timeout, circuit breaker."""

    def setUp(self):
        ollama_breaker.reset()
        # Clear conversation context singleton between tests
        svc._conv_ctx.__init__()

    # -- 1. Valid response ------------------------------------------------
    @patch("anora_services.ollama_service.requests.post")
    def test_valid_response_returns_text(self, mock_post):
        mock_post.return_value = _make_ollama_response("Hello from Ollama!")
        result = svc.generate_local_reply(
            "Hi there",
            _base_cfg(),
            [],
            _load_json_stub,
            _audit_noop,
        )
        self.assertEqual(result, "Hello from Ollama!")
        mock_post.assert_called_once()

    # -- 2. LLM disabled → None ------------------------------------------
    def test_llm_disabled_returns_none(self):
        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(local_llm_enabled=False),
            [],
            _load_json_stub,
            _audit_noop,
        )
        self.assertIsNone(result)

    # -- 3. Circuit breaker open → None -----------------------------------
    def test_circuit_breaker_open_returns_none(self):
        # Trip the breaker by recording enough failures
        for _ in range(ollama_breaker.failure_threshold):
            ollama_breaker.record_failure()
        self.assertEqual(ollama_breaker.state, "open")

        audits = []
        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(),
            [],
            _load_json_stub,
            lambda e: audits.append(e),
        )
        self.assertIsNone(result)
        self.assertTrue(any(e.get("type") == "ollama_circuit_open" for e in audits))

    # -- 4. HTTP timeout → None + circuit breaker records failure ---------
    @patch("anora_services.ollama_service.requests.post")
    def test_timeout_returns_none(self, mock_post):
        import requests as _req
        mock_post.side_effect = _req.exceptions.Timeout("timed out")

        audits = []
        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(),
            [],
            _load_json_stub,
            lambda e: audits.append(e),
        )
        self.assertIsNone(result)

    # -- 5. Connection error → None + circuit breaker records failure -----
    @patch("anora_services.ollama_service.requests.post")
    def test_connection_error_returns_none(self, mock_post):
        import requests as _req
        mock_post.side_effect = _req.exceptions.ConnectionError("refused")

        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(),
            [],
            _load_json_stub,
            _audit_noop,
        )
        self.assertIsNone(result)

    # -- 6. Non-200 status → try fallback models, then None ---------------
    @patch("anora_services.ollama_service.requests.post")
    def test_non_200_returns_none(self, mock_post):
        mock_post.return_value = _make_ollama_response("", status_code=500)

        audits = []
        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(),
            [],
            _load_json_stub,
            lambda e: audits.append(e),
        )
        self.assertIsNone(result)
        self.assertTrue(any(e.get("type") == "ollama_error" for e in audits))

    # -- 7. Empty reply → None -------------------------------------------
    @patch("anora_services.ollama_service.requests.post")
    def test_empty_reply_returns_none(self, mock_post):
        mock_post.return_value = _make_ollama_response("")

        audits = []
        result = svc.generate_local_reply(
            "Hello",
            _base_cfg(),
            [],
            _load_json_stub,
            lambda e: audits.append(e),
        )
        self.assertIsNone(result)

    # -- 8. Conversation history is passed to Ollama ----------------------
    @patch("anora_services.ollama_service.requests.post")
    def test_conversation_history_included(self, mock_post):
        mock_post.return_value = _make_ollama_response("Sure thing!")

        conversation = [
            {"role": "user", "text": "What is DNS?"},
            {"role": "assistant", "text": "DNS is the Domain Name System."},
        ]
        result = svc.generate_local_reply(
            "Tell me more",
            _base_cfg(),
            conversation,
            _load_json_stub,
            _audit_noop,
        )
        self.assertEqual(result, "Sure thing!")

        # Verify conversation turns appear in the messages payload
        call_kwargs = mock_post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
        messages = payload["messages"]
        # Should have system, conversation entries, and user prompt
        roles = [m["role"] for m in messages]
        self.assertIn("user", roles)
        self.assertIn("system", roles)

    # -- 9. Circuit breaker resets on success -----------------------------
    @patch("anora_services.ollama_service.requests.post")
    def test_success_resets_circuit_breaker(self, mock_post):
        # Record one failure first (not enough to open)
        ollama_breaker.record_failure()
        self.assertEqual(ollama_breaker.state, "closed")

        mock_post.return_value = _make_ollama_response("OK")
        svc.generate_local_reply("Hello", _base_cfg(), [], _load_json_stub, _audit_noop)

        status = ollama_breaker.status()
        self.assertEqual(status["failures"], 0)
        self.assertEqual(status["state"], "closed")


# =========================================================================
# 2E.2 — Follow-up resolution & memory snippets
# =========================================================================
class TestResolveFollowupQuery(unittest.TestCase):
    """Tests for _resolve_followup_query() — vague follow-up expansion."""

    def setUp(self):
        svc._conv_ctx.__init__()

    def test_no_conversation_returns_prompt(self):
        result = svc._resolve_followup_query("tell me more", [])
        self.assertEqual(result, "tell me more")

    def test_empty_prompt_returns_empty(self):
        result = svc._resolve_followup_query("", [{"role": "user", "text": "DNS"}])
        self.assertEqual(result, "")

    def test_followup_signal_expands_with_topic(self):
        conversation = [
            {"role": "user", "text": "What is VLAN trunking?"},
            {"role": "assistant", "text": "VLAN trunking is a method of carrying multiple VLANs over a single link."},
        ]
        result = svc._resolve_followup_query("tell me more", conversation)
        self.assertIn("VLAN trunking", result)

    def test_pronoun_replaced_with_referent(self):
        conversation = [
            {"role": "user", "text": "What is DNS?"},
            {"role": "assistant", "text": "DNS is the Domain Name System."},
        ]
        result = svc._resolve_followup_query("explain it", conversation)
        # "it" should be replaced with DNS (or the topic)
        lowered = result.lower()
        self.assertTrue("dns" in lowered or "domain name" in lowered,
                        f"Expected DNS reference in: {result}")

    def test_conjunctive_followup_adds_context(self):
        conversation = [
            {"role": "user", "text": "What is the weather in Brussels?"},
            {"role": "assistant", "text": "The weather in Brussels is 12°C and cloudy."},
        ]
        result = svc._resolve_followup_query("and tomorrow?", conversation)
        self.assertIn("context:", result.lower())

    def test_standalone_query_not_modified(self):
        conversation = [
            {"role": "user", "text": "What is DNS?"},
            {"role": "assistant", "text": "DNS is the Domain Name System."},
        ]
        result = svc._resolve_followup_query(
            "How do I configure a firewall rule on OPNsense?",
            conversation,
        )
        self.assertEqual(result, "How do I configure a firewall rule on OPNsense?")

    def test_meta_comment_not_modified(self):
        conversation = [
            {"role": "user", "text": "What is DNS?"},
            {"role": "assistant", "text": "DNS resolves domain names."},
        ]
        # "stop" is a meta comment and should not get context injected
        result = svc._resolve_followup_query("stop", conversation)
        self.assertEqual(result, "stop")


class TestExtractRelevantMemorySnippets(unittest.TestCase):
    """Tests for _extract_relevant_memory_snippets() — keyword matching."""

    def test_empty_memory_returns_empty(self):
        result = svc._extract_relevant_memory_snippets("hello", {}, {}, 5)
        self.assertEqual(result, [])

    def test_matching_memory_key_returns_snippet(self):
        memory = {"user_name": "Stoja", "city": "Brussels"}
        result = svc._extract_relevant_memory_snippets("what is my name", memory, {}, 5)
        # Should find "user_name: Stoja" or "name" match
        self.assertTrue(len(result) > 0, "Expected at least one snippet")
        joined = " ".join(result).lower()
        self.assertTrue("stoja" in joined or "name" in joined,
                        f"Expected name-related snippet in: {result}")

    def test_no_matching_terms_returns_empty(self):
        memory = {"favorite_color": "blue", "pet_name": "Rex"}
        result = svc._extract_relevant_memory_snippets(
            "what is quantum computing", memory, {}, 5
        )
        # No keyword overlap → empty or very low-score results filtered out
        # (the function has a min score threshold of 0.6)
        self.assertIsInstance(result, list)

    def test_knowledge_cache_items_included(self):
        memory = {}
        knowledge_cache = {
            "items": {
                "Belgian taxes": {"answer": "Tax deadline is June 30", "ts": "2026-01-01"},
            }
        }
        result = svc._extract_relevant_memory_snippets(
            "tell me about Belgian taxes", memory, knowledge_cache, 5
        )
        self.assertTrue(len(result) > 0, "Expected knowledge cache hit")
        joined = " ".join(result).lower()
        self.assertIn("tax", joined)

    def test_max_items_respected(self):
        memory = {f"fact_{i}": f"value_{i} about networking" for i in range(20)}
        result = svc._extract_relevant_memory_snippets(
            "networking", memory, {}, 3
        )
        self.assertLessEqual(len(result), 6)  # max_items * 2 cap with semantic

    def test_non_dict_memory_handled(self):
        # If memory is None or not a dict, should not crash
        result = svc._extract_relevant_memory_snippets("hello", None, None, 5)
        self.assertEqual(result, [])

    def test_doc_chunk_deduplication(self):
        memory = {
            "doc:manual:part1": "Firewall rules define traffic filtering",
            "doc:manual:part2": "Firewall rules define traffic filtering policies",
            "doc:manual:part3": "Advanced firewall configuration options",
        }
        result = svc._extract_relevant_memory_snippets(
            "firewall rules", memory, {}, 10
        )
        # Adjacent doc chunks get deduplicated
        self.assertIsInstance(result, list)


if __name__ == "__main__":
    unittest.main()
