#!/usr/bin/env python3
"""Unit tests for the LLM intent classifier service layer.

These tests exercise classify_intent_llm() and classify_intent_with_fallback()
directly, without going through handle_command(), so the routing-level tests
in test_intent_classifier_routing.py remain independent.
"""
import json
import unittest
from unittest.mock import MagicMock, patch

from anora_services.intent_classifier import (
    ROUTING_INTENT_CHITCHAT,
    ROUTING_INTENT_COMMAND,
    ROUTING_INTENT_LEARNING,
    ROUTING_INTENT_QUESTION,
    classify_intent_llm,
    classify_intent_with_fallback,
    classify_query_intent,
    _intent_cache,
    _intent_cache_lock,
)

_BASE_CFG = {
    "local_llm_enabled": True,
    "intent_classifier_enabled": True,
    "intent_classifier_model": "test-model",
    "intent_classifier_timeout_seconds": 5,
    "ollama_url": "http://127.0.0.1:11434/api/chat",
}


def _mock_response(routing: str, sub_intent: str = "general", confidence: float = 0.9) -> MagicMock:
    """Build a fake requests.Response for the Ollama /api/chat endpoint."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "message": {
            "content": json.dumps(
                {"intent": routing, "sub_intent": sub_intent, "confidence": confidence}
            )
        }
    }
    return resp


class TestClassifyIntentLlm(unittest.TestCase):
    def setUp(self):
        # Clear the LRU cache between tests so results don't bleed across
        with _intent_cache_lock:
            _intent_cache.clear()

    def test_returns_none_when_llm_disabled(self):
        cfg = {**_BASE_CFG, "local_llm_enabled": False}
        result = classify_intent_llm("hello", cfg)
        self.assertIsNone(result)

    def test_returns_none_when_classifier_disabled(self):
        cfg = {**_BASE_CFG, "intent_classifier_enabled": False}
        result = classify_intent_llm("hello", cfg)
        self.assertIsNone(result)

    def test_returns_none_on_empty_text(self):
        result = classify_intent_llm("", _BASE_CFG)
        self.assertIsNone(result)

    @patch("anora_services.intent_classifier.requests.post")
    def test_correct_routing_intent_returned(self, mock_post):
        for routing in (ROUTING_INTENT_COMMAND, ROUTING_INTENT_QUESTION,
                        ROUTING_INTENT_LEARNING, ROUTING_INTENT_CHITCHAT):
            with _intent_cache_lock:
                _intent_cache.clear()

            mock_post.return_value = _mock_response(routing, confidence=0.9)
            result = classify_intent_llm(f"test input for {routing}", _BASE_CFG)
            self.assertIsNotNone(result)
            self.assertEqual(result["intent"], routing)
            self.assertAlmostEqual(result["confidence"], 0.9)

    @patch("anora_services.intent_classifier.requests.post")
    def test_invalid_routing_falls_back_to_question(self, mock_post):
        audit_events = []
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "message": {"content": '{"intent":"nonsense","sub_intent":"general","confidence":0.8}'}
        }
        mock_post.return_value = resp
        result = classify_intent_llm("what is a black hole", _BASE_CFG,
                                     audit_cb=audit_events.append)
        self.assertEqual(result["intent"], ROUTING_INTENT_QUESTION)
        # Audit event should have been fired for the correction
        types = [e["type"] for e in audit_events]
        self.assertIn("intent_llm_invalid_routing", types)

    @patch("anora_services.intent_classifier.requests.post")
    def test_result_is_cached(self, mock_post):
        mock_post.return_value = _mock_response(ROUTING_INTENT_QUESTION, confidence=0.85)
        text = "unique cache test string xyzzy"
        result1 = classify_intent_llm(text, _BASE_CFG)
        result2 = classify_intent_llm(text, _BASE_CFG)
        # Second call must not hit the network
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(result1, result2)

    @patch("anora_services.intent_classifier.requests.post",
           side_effect=__import__("requests").exceptions.Timeout)
    def test_returns_none_on_timeout(self, _):
        audit_events = []
        result = classify_intent_llm("something slow", _BASE_CFG,
                                     audit_cb=audit_events.append)
        self.assertIsNone(result)
        self.assertTrue(any(e["type"] == "intent_llm_timeout" for e in audit_events))

    @patch("anora_services.intent_classifier.requests.post",
           side_effect=__import__("requests").exceptions.ConnectionError)
    def test_returns_none_on_connection_error(self, _):
        result = classify_intent_llm("ping", _BASE_CFG)
        self.assertIsNone(result)


class TestClassifyIntentWithFallback(unittest.TestCase):
    def setUp(self):
        with _intent_cache_lock:
            _intent_cache.clear()

    @patch("anora_services.intent_classifier.requests.post")
    def test_uses_llm_when_available(self, mock_post):
        mock_post.return_value = _mock_response(ROUTING_INTENT_CHITCHAT, confidence=0.95)
        result = classify_intent_with_fallback("hey how are you", _BASE_CFG)
        self.assertEqual(result["intent"], ROUTING_INTENT_CHITCHAT)
        self.assertEqual(result["source"], "llm")

    @patch("anora_services.intent_classifier.requests.post",
           side_effect=__import__("requests").exceptions.ConnectionError)
    def test_falls_back_to_regex_when_llm_unavailable(self, _):
        result = classify_intent_with_fallback("what is machine learning", _BASE_CFG)
        self.assertEqual(result["source"], "regex")
        # "what is" → definition → question routing
        self.assertEqual(result["intent"], ROUTING_INTENT_QUESTION)

    @patch("anora_services.intent_classifier.requests.post")
    def test_falls_back_when_low_confidence(self, mock_post):
        mock_post.return_value = _mock_response(ROUTING_INTENT_COMMAND, confidence=0.1)
        result = classify_intent_with_fallback("open settings", _BASE_CFG)
        # Low confidence should trigger fallback
        self.assertEqual(result["source"], "regex")

    @patch("anora_services.intent_classifier.requests.post",
           side_effect=__import__("requests").exceptions.ConnectionError)
    def test_search_sub_intent_routes_as_question(self, _):
        # "find / search" triggers _INTENT_SEARCH in regex fallback.
        # Must route as question (informational), NOT as command.
        result = classify_intent_with_fallback("find the capital of Belgium", _BASE_CFG)
        self.assertEqual(result["source"], "regex")
        self.assertEqual(result["intent"], ROUTING_INTENT_QUESTION)

    def test_always_returns_dict_with_required_keys(self):
        cfg = {**_BASE_CFG, "local_llm_enabled": False}
        result = classify_intent_with_fallback("anything at all", cfg)
        for key in ("intent", "sub_intent", "source"):
            self.assertIn(key, result)


class TestClassifyQueryIntent(unittest.TestCase):
    """Smoke-tests for the regex-only legacy classifier."""

    def test_how_to_is_procedural(self):
        self.assertEqual(classify_query_intent("how do I set up Python"), "procedural")

    def test_what_is_is_definition(self):
        self.assertEqual(classify_query_intent("what is a neural network"), "definition")

    def test_find_is_search(self):
        self.assertEqual(classify_query_intent("find me the nearest hospital"), "search")

    def test_error_is_troubleshoot(self):
        self.assertEqual(classify_query_intent("my app is broken and shows an error"), "troubleshoot")

    def test_empty_is_general(self):
        self.assertEqual(classify_query_intent(""), "general")

    def test_unknown_is_general(self):
        self.assertEqual(classify_query_intent("blorp florp zorp"), "general")


if __name__ == "__main__":
    unittest.main(verbosity=2)
