"""Tests for skills/time_date.py — time, date, timer, stopwatch."""

import sys
import types
import time
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Build a lightweight stub for the `anora` module so the skill file can call
# _rt() without importing the real (heavy) application module.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()

# In-memory store for memory_set / memory_get / memory_forget
_mem_store: dict = {}


def _memory_set(key, value, **_kw):
    _mem_store[key] = value


def _memory_get(key, default=None):
    return _mem_store.get(key, default)


def _memory_forget(key, **_kw):
    _mem_store.pop(key, None)


_fake_anora.memory_set = _memory_set
_fake_anora.memory_get = _memory_get
_fake_anora.memory_forget = _memory_forget

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
}

_SKILL_REBINDS = {
    "skills.time_date": ["skill_time", "skill_date", "skill_timer", "skill_stopwatch"],
}

# Placeholders — conftest re-imports skills.time_date and binds these names.
skill_time = skill_date = skill_timer = skill_stopwatch = None


class TestSkillTime(unittest.TestCase):
    """skill_time() returns the current time."""

    def test_returns_ok(self):
        result = skill_time("", MagicMock())
        self.assertTrue(result.ok)

    def test_contains_time_string(self):
        result = skill_time("", MagicMock())
        # Message should contain HH:MM:SS formatted time.
        self.assertRegex(result.message, r"\d{2}:\d{2}:\d{2}")


class TestSkillDate(unittest.TestCase):
    """skill_date() returns today's date."""

    def test_returns_ok(self):
        result = skill_date("", MagicMock())
        self.assertTrue(result.ok)

    def test_contains_day_name(self):
        result = skill_date("", MagicMock())
        today = time.strftime("%A")
        self.assertIn(today, result.message)


class TestSkillTimer(unittest.TestCase):
    """skill_timer() validates input and starts a background timer."""

    def test_no_args_returns_usage(self):
        result = skill_timer("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_non_numeric_returns_usage(self):
        result = skill_timer("abc", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_below_range_rejected(self):
        result = skill_timer("0", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("between 1 and 3600", result.message)

    def test_above_range_rejected(self):
        result = skill_timer("3601", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("between 1 and 3600", result.message)

    def test_valid_seconds_starts_timer(self):
        speaker = MagicMock()
        result = skill_timer("10", speaker)
        self.assertTrue(result.ok)
        self.assertIn("10 seconds", result.message)

    def test_valid_with_label(self):
        speaker = MagicMock()
        result = skill_timer("30 pasta", speaker)
        self.assertTrue(result.ok)
        self.assertIn("pasta", result.message)
        self.assertIn("30 seconds", result.message)

    def test_boundary_1_second(self):
        result = skill_timer("1", MagicMock())
        self.assertTrue(result.ok)

    def test_boundary_3600_seconds(self):
        result = skill_timer("3600", MagicMock())
        self.assertTrue(result.ok)


class TestSkillStopwatch(unittest.TestCase):
    """skill_stopwatch() supports start / stop / check / lap."""

    def setUp(self):
        _mem_store.clear()

    def test_start_returns_ok(self):
        result = skill_stopwatch("start", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("started", result.message.lower())

    def test_stop_without_start_fails(self):
        result = skill_stopwatch("stop", MagicMock())
        self.assertFalse(result.ok)

    def test_start_then_stop_returns_elapsed(self):
        skill_stopwatch("start", MagicMock())
        # Advance the stored start time slightly so elapsed > 0.
        _mem_store["__stopwatch_start__"] = time.time() - 5
        result = skill_stopwatch("stop", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Elapsed", result.message)

    def test_check_does_not_clear(self):
        skill_stopwatch("start", MagicMock())
        result = skill_stopwatch("check", MagicMock())
        self.assertTrue(result.ok)
        # Stopwatch should still be running after 'check'.
        self.assertIn("__stopwatch_start__", _mem_store)

    def test_stop_clears_stopwatch(self):
        skill_stopwatch("start", MagicMock())
        skill_stopwatch("stop", MagicMock())
        self.assertNotIn("__stopwatch_start__", _mem_store)

    def test_lap_returns_elapsed_without_clearing(self):
        skill_stopwatch("start", MagicMock())
        result = skill_stopwatch("lap", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("__stopwatch_start__", _mem_store)

    def test_default_action_is_start(self):
        result = skill_stopwatch("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("started", result.message.lower())

    def test_unknown_action_returns_usage(self):
        result = skill_stopwatch("reset", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)


if __name__ == "__main__":
    unittest.main()
