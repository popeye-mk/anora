"""Tests for macro skill (Milestone F3).

Tests cover:
- Parsing macro definitions (name = step1 + step2 + step3)
- Normalizing macro names
- Creating macros (stored in procedural memory)
- Listing macros
- Deleting macros
- Running macros (executes skill chain)
- Macro resolution fallback in SkillRegistry.resolve()
- Edge cases: empty input, unknown macro, no steps
"""

import types
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Fake anora module for skill isolation
# ---------------------------------------------------------------------------

@dataclass
class _FakeCommandResult:
    ok: bool
    message: str = ""


_fake_reg = MagicMock()
_fake_reg.resolve = MagicMock(return_value=(None, ""))
_fake_reg.skills = {}

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = _FakeCommandResult
_fake_anora.audit = MagicMock()
_fake_anora.REG = _fake_reg

_FAKE_SYS_MODULES = {"anora": _fake_anora}
_SKILL_REBINDS = {
    "skills.macros": [
        "skill_macro_create",
        "skill_macro_list",
        "skill_macro_delete",
        "skill_macro_run",
        "_parse_definition",
        "_normalize_name",
        "resolve_macro",
    ],
}


# After conftest rebinds, these are available at module level
from skills.macros import (
    skill_macro_create,
    skill_macro_list,
    skill_macro_delete,
    skill_macro_run,
    _parse_definition,
    _normalize_name,
    resolve_macro,
)


# ---------------------------------------------------------------------------
# _normalize_name
# ---------------------------------------------------------------------------

class TestNormalizeName:
    def test_simple(self):
        assert _normalize_name("morning routine") == "morning_routine"

    def test_mixed_case(self):
        assert _normalize_name("Morning Routine") == "morning_routine"

    def test_punctuation_stripped(self):
        assert _normalize_name("my-macro!") == "mymacro"

    def test_extra_whitespace(self):
        assert _normalize_name("  hello   world  ") == "hello_world"


# ---------------------------------------------------------------------------
# _parse_definition
# ---------------------------------------------------------------------------

class TestParseDefinition:
    def test_plus_separator(self):
        result = _parse_definition("create macro morning routine = time + weather + tasks")
        assert result is not None
        name, steps = result
        assert name == "morning_routine"
        assert steps == ["time", "weather", "tasks"]

    def test_comma_separator(self):
        result = _parse_definition("define macro daily = date, weather, tasks")
        assert result is not None
        name, steps = result
        assert name == "daily"
        assert steps == ["date", "weather", "tasks"]

    def test_and_separator(self):
        result = _parse_definition("create macro check = time and weather and tasks")
        assert result is not None
        _, steps = result
        assert steps == ["time", "weather", "tasks"]

    def test_no_match(self):
        assert _parse_definition("hello world") is None

    def test_no_steps(self):
        assert _parse_definition("create macro empty =") is None

    def test_no_name(self):
        assert _parse_definition("create macro = time + weather") is None

    def test_save_keyword(self):
        result = _parse_definition("save macro quick check = time + date")
        assert result is not None
        assert result[0] == "quick_check"

    def test_new_keyword(self):
        result = _parse_definition("new macro startup = tasks + weather")
        assert result is not None
        assert result[0] == "startup"


# ---------------------------------------------------------------------------
# skill_macro_create
# ---------------------------------------------------------------------------

class TestSkillMacroCreate:
    @patch("anora_core.memory.store.procedural_set")
    def test_create_success(self, mock_set):
        result = skill_macro_create(
            "create macro morning = time + weather + tasks", None
        )
        assert result.ok is True
        assert "morning" in result.message
        assert "3 steps" in result.message
        mock_set.assert_called_once_with(
            "morning",
            "Macro: run time, weather, tasks in sequence",
            ["time", "weather", "tasks"],
            source="macro",
            triggered_by="macro_create",
        )

    def test_create_bad_syntax(self):
        result = skill_macro_create("hello world", None)
        assert result.ok is False
        assert "Use:" in result.message

    def test_create_empty(self):
        result = skill_macro_create("", None)
        assert result.ok is False


# ---------------------------------------------------------------------------
# skill_macro_list
# ---------------------------------------------------------------------------

class TestSkillMacroList:
    @patch("anora_core.memory.store.procedural_all")
    def test_list_with_macros(self, mock_all):
        mock_all.return_value = {
            "morning": {
                "name": "morning",
                "source": "macro",
                "steps": ["time", "weather", "tasks"],
            },
            "some_procedure": {
                "name": "some_procedure",
                "source": "learned",
                "steps": ["a", "b"],
            },
        }
        result = skill_macro_list("", None)
        assert result.ok is True
        assert "morning" in result.message
        assert "some_procedure" not in result.message

    @patch("anora_core.memory.store.procedural_all")
    def test_list_empty(self, mock_all):
        mock_all.return_value = {}
        result = skill_macro_list("", None)
        assert result.ok is True
        assert "No macros" in result.message


# ---------------------------------------------------------------------------
# skill_macro_delete
# ---------------------------------------------------------------------------

class TestSkillMacroDelete:
    @patch("anora_core.memory.store.procedural_delete")
    @patch("anora_core.memory.store.procedural_get")
    def test_delete_success(self, mock_get, mock_delete):
        mock_get.return_value = {"name": "morning", "source": "macro", "steps": ["time"]}
        result = skill_macro_delete("morning", None)
        assert result.ok is True
        assert "deleted" in result.message
        mock_delete.assert_called_once_with("morning")

    @patch("anora_core.memory.store.procedural_get")
    def test_delete_not_found(self, mock_get):
        mock_get.return_value = None
        result = skill_macro_delete("nonexistent", None)
        assert result.ok is False
        assert "No macro" in result.message

    @patch("anora_core.memory.store.procedural_get")
    def test_delete_not_a_macro(self, mock_get):
        mock_get.return_value = {"name": "x", "source": "learned", "steps": []}
        result = skill_macro_delete("x", None)
        assert result.ok is False

    def test_delete_empty(self):
        result = skill_macro_delete("", None)
        assert result.ok is False


# ---------------------------------------------------------------------------
# skill_macro_run
# ---------------------------------------------------------------------------

class TestSkillMacroRun:
    @patch("anora_core.memory.store.procedural_get")
    def test_run_success(self, mock_get):
        mock_get.return_value = {
            "name": "morning",
            "source": "macro",
            "steps": ["time", "date"],
        }
        # Set up registry to resolve known skills
        _fake_reg.resolve.side_effect = [
            ("time", ""),
            ("date", ""),
        ]
        _fake_reg.skills["time"] = lambda args, sp: _FakeCommandResult(True, "time result")
        _fake_reg.skills["date"] = lambda args, sp: _FakeCommandResult(True, "date result")

        result = skill_macro_run("morning", None)
        assert result.ok is True
        assert "time result" in result.message
        assert "date result" in result.message
        assert "2 steps" in result.message

        # cleanup
        _fake_reg.resolve.side_effect = None
        _fake_reg.skills.clear()

    @patch("anora_core.memory.store.procedural_get")
    def test_run_not_found(self, mock_get):
        mock_get.return_value = None
        result = skill_macro_run("nonexistent", None)
        assert result.ok is False
        assert "No macro" in result.message

    def test_run_empty(self):
        result = skill_macro_run("", None)
        assert result.ok is False

    @patch("anora_core.memory.store.procedural_get")
    def test_run_no_steps(self, mock_get):
        mock_get.return_value = {"name": "empty", "source": "macro", "steps": []}
        result = skill_macro_run("empty", None)
        assert result.ok is False
        assert "no steps" in result.message


# ---------------------------------------------------------------------------
# resolve_macro
# ---------------------------------------------------------------------------

class TestResolveMacro:
    @patch("anora_core.memory.store.procedural_get")
    def test_found(self, mock_get):
        mock_get.return_value = {
            "name": "morning",
            "source": "macro",
            "steps": ["time", "weather"],
        }
        result = resolve_macro("morning routine")
        assert result is not None
        name, steps = result
        assert name == "morning_routine"
        assert steps == ["time", "weather"]

    @patch("anora_core.memory.store.procedural_get")
    def test_not_found(self, mock_get):
        mock_get.return_value = None
        assert resolve_macro("doesnt exist") is None

    @patch("anora_core.memory.store.procedural_get")
    def test_not_a_macro(self, mock_get):
        mock_get.return_value = {"name": "x", "source": "learned", "steps": []}
        assert resolve_macro("x") is None

    def test_empty(self):
        assert resolve_macro("") is None


# ---------------------------------------------------------------------------
# SkillRegistry macro fallback integration
# ---------------------------------------------------------------------------

class TestRegistryMacroFallback:
    def test_resolve_falls_back_to_macro(self):
        from anora_core.skill_registry import SkillRegistry

        reg = SkillRegistry()
        reg.register("time", lambda a, s: None, aliases=["what time is it"])

        with patch("skills.macros.resolve_macro") as mock_resolve:
            mock_resolve.return_value = ("morning_routine", ["time", "weather"])
            skill_name, args = reg.resolve("morning routine")
            assert skill_name == "macro_run"
            assert args == "morning_routine"

    def test_resolve_prefers_skill_over_macro(self):
        from anora_core.skill_registry import SkillRegistry

        reg = SkillRegistry()
        reg.register("time", lambda a, s: None, aliases=["time"])

        with patch("skills.macros.resolve_macro") as mock_resolve:
            skill_name, args = reg.resolve("time")
            assert skill_name == "time"
            mock_resolve.assert_not_called()

    def test_resolve_no_macro_returns_none(self):
        from anora_core.skill_registry import SkillRegistry

        reg = SkillRegistry()
        with patch("skills.macros.resolve_macro") as mock_resolve:
            mock_resolve.return_value = None
            skill_name, args = reg.resolve("something unknown")
            assert skill_name is None
