"""Tests for sequential skill chain execution (Milestone F2).

Tests cover:
- Single-action chain (pass-through)
- Two-action sequential execution with context passing
- Three-action chain
- First step failure stops marking ok=False but continues execution
- All steps fail
- Context passing via _chain_prior_result kwarg
- ChainResult structure and fields
- Empty action list
- Dispatcher multi-action integration (mocked)
- Public API import from conversation facade
"""

import pytest
from unittest.mock import MagicMock, patch, call
from dataclasses import dataclass

from anora_core.conversation.chaining import (
    detect_multi_action,
    execute_skill_chain,
    ChainResult,
    CHAIN_CONTEXT_KEY,
)


# ---------------------------------------------------------------------------
# Helper: lightweight CommandResult stand-in
# ---------------------------------------------------------------------------

@dataclass
class _FakeResult:
    ok: bool
    message: str = ""


# ---------------------------------------------------------------------------
# ChainResult dataclass
# ---------------------------------------------------------------------------

class TestChainResult:
    def test_default_values(self):
        cr = ChainResult()
        assert cr.ok is True
        assert cr.message == ""
        assert cr.steps == []

    def test_custom_values(self):
        cr = ChainResult(ok=False, message="error", steps=[{"action": "x", "ok": False, "message": "boom"}])
        assert cr.ok is False
        assert cr.message == "error"
        assert len(cr.steps) == 1


# ---------------------------------------------------------------------------
# execute_skill_chain — basic behavior
# ---------------------------------------------------------------------------

class TestExecuteSkillChain:
    def test_single_action(self):
        dispatch = MagicMock(return_value=_FakeResult(True, "Done."))
        result = execute_skill_chain(["do something"], dispatch)

        assert result.ok is True
        assert result.message == "Done."
        assert len(result.steps) == 1
        assert result.steps[0]["action"] == "do something"
        dispatch.assert_called_once_with("do something")

    def test_two_actions_sequential(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "Result A"),
            _FakeResult(True, "Result B"),
        ])
        result = execute_skill_chain(["action one", "action two"], dispatch)

        assert result.ok is True
        assert "Result A" in result.message
        assert "Result B" in result.message
        assert len(result.steps) == 2
        # First call has no prior context
        dispatch.assert_any_call("action one")
        # Second call has prior context
        dispatch.assert_any_call("action two", **{CHAIN_CONTEXT_KEY: "Result A"})

    def test_three_actions_sequential(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "Step 1"),
            _FakeResult(True, "Step 2"),
            _FakeResult(True, "Step 3"),
        ])
        result = execute_skill_chain(["a", "b", "c"], dispatch)

        assert result.ok is True
        assert len(result.steps) == 3
        assert result.steps[0]["message"] == "Step 1"
        assert result.steps[1]["message"] == "Step 2"
        assert result.steps[2]["message"] == "Step 3"
        # Verify context chain
        dispatch.assert_any_call("b", **{CHAIN_CONTEXT_KEY: "Step 1"})
        dispatch.assert_any_call("c", **{CHAIN_CONTEXT_KEY: "Step 2"})

    def test_empty_actions_list(self):
        dispatch = MagicMock()
        result = execute_skill_chain([], dispatch)

        assert result.ok is True
        assert result.message == ""
        assert result.steps == []
        dispatch.assert_not_called()

    def test_combined_message_separated_by_newlines(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "Line one"),
            _FakeResult(True, "Line two"),
        ])
        result = execute_skill_chain(["a", "b"], dispatch)
        assert result.message == "Line one\nLine two"


# ---------------------------------------------------------------------------
# execute_skill_chain — failure handling
# ---------------------------------------------------------------------------

class TestChainFailureHandling:
    def test_first_step_fails(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(False, "Error in step 1"),
            _FakeResult(True, "Step 2 ok"),
        ])
        result = execute_skill_chain(["fail action", "ok action"], dispatch)

        assert result.ok is False
        assert len(result.steps) == 2
        assert result.steps[0]["ok"] is False
        assert result.steps[1]["ok"] is True
        # Second step still gets prior context
        dispatch.assert_any_call("ok action", **{CHAIN_CONTEXT_KEY: "Error in step 1"})

    def test_second_step_fails(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "Step 1 ok"),
            _FakeResult(False, "Error in step 2"),
        ])
        result = execute_skill_chain(["a", "b"], dispatch)

        assert result.ok is False
        assert result.steps[0]["ok"] is True
        assert result.steps[1]["ok"] is False

    def test_all_steps_fail(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(False, "Err 1"),
            _FakeResult(False, "Err 2"),
        ])
        result = execute_skill_chain(["a", "b"], dispatch)

        assert result.ok is False
        assert "Err 1" in result.message
        assert "Err 2" in result.message

    def test_dispatch_raises_exception(self):
        dispatch = MagicMock(side_effect=RuntimeError("boom"))
        result = execute_skill_chain(["explode"], dispatch)

        assert result.ok is False
        assert "boom" in result.steps[0]["message"]
        assert result.steps[0]["ok"] is False

    def test_exception_on_second_step_still_records(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "Step 1 ok"),
            RuntimeError("step 2 exploded"),
        ])
        result = execute_skill_chain(["a", "b"], dispatch)

        assert result.ok is False
        assert len(result.steps) == 2
        assert result.steps[0]["ok"] is True
        assert result.steps[1]["ok"] is False


# ---------------------------------------------------------------------------
# execute_skill_chain — context passing details
# ---------------------------------------------------------------------------

class TestContextPassing:
    def test_first_action_has_no_prior_context(self):
        calls = []

        def _capture(action, **kwargs):
            calls.append((action, kwargs))
            return _FakeResult(True, f"result of {action}")

        execute_skill_chain(["first", "second"], _capture)

        assert calls[0] == ("first", {})
        assert calls[1] == ("second", {CHAIN_CONTEXT_KEY: "result of first"})

    def test_empty_message_still_passes_context(self):
        dispatch = MagicMock(side_effect=[
            _FakeResult(True, ""),
            _FakeResult(True, "Done"),
        ])
        result = execute_skill_chain(["a", "b"], dispatch)

        # Empty string is still passed as context
        dispatch.assert_any_call("b", **{CHAIN_CONTEXT_KEY: ""})

    def test_context_key_constant_value(self):
        assert CHAIN_CONTEXT_KEY == "_chain_prior_result"


# ---------------------------------------------------------------------------
# Integration: detect_multi_action + execute_skill_chain
# ---------------------------------------------------------------------------

class TestDetectAndExecuteIntegration:
    def test_split_then_execute(self):
        """detect_multi_action splits → execute_skill_chain runs sequentially."""
        actions = detect_multi_action("check weather and save a note about the forecast")
        assert len(actions) == 2

        dispatch = MagicMock(side_effect=[
            _FakeResult(True, "It's sunny, 22°C"),
            _FakeResult(True, "Note saved."),
        ])
        result = execute_skill_chain(actions, dispatch)

        assert result.ok is True
        assert "sunny" in result.message
        assert "Note saved" in result.message

    def test_single_action_no_chain(self):
        """Single-action query skips chaining — just one dispatch call."""
        actions = detect_multi_action("what time is it")
        assert len(actions) == 1

        dispatch = MagicMock(return_value=_FakeResult(True, "3:45 PM"))
        result = execute_skill_chain(actions, dispatch)

        assert result.ok is True
        assert result.message == "3:45 PM"
        dispatch.assert_called_once()


# ---------------------------------------------------------------------------
# Public API import from conversation facade
# ---------------------------------------------------------------------------

class TestPublicAPIImport:
    def test_import_execute_skill_chain(self):
        from anora_core.conversation import execute_skill_chain as fn
        assert callable(fn)

    def test_import_chain_result(self):
        from anora_core.conversation import ChainResult as cls
        assert cls is ChainResult

    def test_import_chain_context_key(self):
        from anora_core.conversation import CHAIN_CONTEXT_KEY as key
        assert key == "_chain_prior_result"
