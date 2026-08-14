#!/usr/bin/env python3
"""Tests for LLM intent classifier routing behavior in handle_command."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anora


class TestIntentClassifierRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speaker = SimpleNamespace(enabled=True)

    def setUp(self):
        # Isolation: the conversation ring buffer is module-level state.
        # Turns left behind by earlier tests make context-stitching see
        # phantom ambiguity ('did you mean ... or "show history please"?')
        # and hijack the response under test.
        from anora_core.workflow import approval as _approval
        _approval._conversation_history.clear()

    def test_chitchat_intent_uses_chat_path(self):
        with (
            patch.object(anora, "propose_facts_from_text", return_value=None),
            patch.object(
                anora,
                "_svc_classify_intent",
                return_value={
                    "intent": anora._ROUTING_CHITCHAT,
                    "sub_intent": "general",
                    "confidence": 0.95,
                    "source": "llm",
                },
            ),
            patch.object(anora.REG, "resolve", return_value=(None, "let us chat for a minute")),
            patch.object(anora, "try_local_llm", return_value="Nice to chat with you."),
            patch.object(anora, "online_quick_answer", side_effect=AssertionError("question flow should not run")),
        ):
            result = anora.handle_command(
                "let us chat for a minute",
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        self.assertTrue(result.ok)
        self.assertIn("Nice to chat", (result.message or ""))

    def test_learning_intent_returns_learning_ack(self):
        with (
            patch.object(anora, "propose_facts_from_text", return_value=None),
            patch.object(
                anora,
                "_svc_classify_intent",
                return_value={
                    "intent": anora._ROUTING_LEARNING,
                    "sub_intent": "general",
                    "confidence": 0.93,
                    "source": "llm",
                },
            ),
            patch.object(anora.REG, "resolve", return_value=(None, "remember this")),
            patch.object(anora, "online_quick_answer", side_effect=AssertionError("question flow should not run")),
        ):
            result = anora.handle_command(
                "remember this fact about me",
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        self.assertTrue(result.ok)
        msg = (result.message or "").lower()
        # The learning flow should produce a "pending" acknowledgement,
        # but the self-audit layer (Step 1.4) may replace it with a safe
        # fallback when it cannot verify the answer against memory/KB.
        self.assertTrue(
            "pending" in msg or "accurate" in msg or "reliable" in msg or "clarify" in msg,
            f"Expected learning ack or safe fallback, got: {result.message!r}",
        )

    def test_command_intent_attempts_relaxed_command_resolution(self):
        def fake_resolve(raw: str):
            lowered = (raw or "").strip().lower()
            if lowered.startswith("could you"):
                return None, raw
            if lowered in ("show history please", "show history"):
                return "history", ""
            return None, raw

        mock_history = MagicMock(return_value=anora.CommandResult(True, "HISTORY_OK"))
        original_history = anora.REG.skills.get("history")
        anora.REG.skills["history"] = mock_history
        try:
            with (
                patch.object(anora, "propose_facts_from_text", return_value=None),
                patch.object(
                    anora,
                    "_svc_classify_intent",
                    return_value={
                        "intent": anora._ROUTING_COMMAND,
                        "sub_intent": "general",
                        "confidence": 0.96,
                        "source": "llm",
                    },
                ),
                patch.object(anora.REG, "resolve", side_effect=fake_resolve),
                patch.object(anora, "online_quick_answer", side_effect=AssertionError("question flow should not run")),
            ):
                result = anora.handle_command(
                    "could you show history please",
                    self.speaker,
                    typed_input=True,
                    bypass_wake_word=True,
                )
        finally:
            if original_history is not None:
                anora.REG.skills["history"] = original_history
            else:
                anora.REG.skills.pop("history", None)

        self.assertTrue(result.ok)
        self.assertIn("history_ok", (result.message or "").lower())

    def test_question_intent_bypasses_skill_resolution(self):
        with (
            patch.object(anora, "propose_facts_from_text", return_value=None),
            patch.object(
                anora,
                "_svc_classify_intent",
                return_value={
                    "intent": anora._ROUTING_QUESTION,
                    "sub_intent": "definition",
                    "confidence": 0.97,
                    "source": "llm",
                },
            ),
            patch.object(anora.REG, "resolve", return_value=(None, "what is photosynthesis")),
            patch.object(anora, "belgium_quick_answer", return_value=None),
            patch.object(anora, "try_answer_math_text", return_value=None),
            patch.object(anora, "online_quick_answer", return_value=None),
            patch.object(anora, "try_local_llm", return_value="Photosynthesis converts light to chemical energy."),
        ):
            result = anora.handle_command(
                "what is photosynthesis",
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        self.assertTrue(result.ok)
        self.assertIn("photosynthesis", (result.message or "").lower())

    def test_yes_where_am_i_routes_to_whereami_before_fast_chitchat(self):
        mock_whereami = MagicMock(return_value=anora.CommandResult(True, "LOC_OK"))
        original_whereami = anora.REG.skills.get("whereami")
        anora.REG.skills["whereami"] = mock_whereami
        try:
            with patch.object(anora, "propose_facts_from_text", return_value=None):
                result = anora.handle_command(
                    "yes where ami because i need you to find me where to buy smart projector",
                    self.speaker,
                    typed_input=True,
                    bypass_wake_word=True,
                )
        finally:
            if original_whereami is not None:
                anora.REG.skills["whereami"] = original_whereami
            else:
                anora.REG.skills.pop("whereami", None)

        self.assertTrue(result.ok)
        self.assertIn("loc_ok", (result.message or "").lower())

    def test_aprove_use_my_location_enables_location_access(self):
        mock_location = MagicMock(return_value=anora.CommandResult(True, "LOCATION_ON"))
        original_location = anora.REG.skills.get("location")
        anora.REG.skills["location"] = mock_location
        try:
            with patch.object(anora, "propose_facts_from_text", return_value=None):
                result = anora.handle_command(
                    "i aprove use my location",
                    self.speaker,
                    typed_input=True,
                    bypass_wake_word=True,
                )
        finally:
            if original_location is not None:
                anora.REG.skills["location"] = original_location
            else:
                anora.REG.skills.pop("location", None)

        self.assertTrue(result.ok)
        self.assertIn("location_on", (result.message or "").lower())
        mock_location.assert_called_once_with("on", self.speaker)


if __name__ == "__main__":
    unittest.main(verbosity=2)
