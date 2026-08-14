"""Tests for anora_core.smart_home.routines — routine manager."""

import json
import os

import pytest

from anora_core.smart_home.routines import Routine, RoutineManager, RoutineStep


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture()
def rt_file(tmp_path):
    """Return an absolute path to a fresh routines JSON file."""
    return str(tmp_path / "routines.json")


@pytest.fixture()
def manager(rt_file):
    """Return an empty RoutineManager backed by a temp file."""
    return RoutineManager(rt_file)


def _goodnight_steps():
    return [
        {"action": "turn_off", "target": "light.living_room"},
        {"action": "lock", "target": "lock.front_door"},
        {"action": "set", "target": "alarm.home", "params": {"mode": "armed"}},
    ]


def _ok_dispatch(step):
    """Dispatch that always succeeds and returns a string."""
    return f"done:{step.action}/{step.target}"


def _fail_dispatch(step):
    """Dispatch that always raises."""
    raise RuntimeError(f"fail:{step.action}")


def _partial_dispatch(step):
    """Dispatch that fails only on 'lock' actions."""
    if step.action == "lock":
        raise RuntimeError("lock jammed")
    return "ok"


# ── create ───────────────────────────────────────────────────────────────

class TestCreate:
    def test_create_returns_routine(self, manager):
        r = manager.create("goodnight", _goodnight_steps())
        assert isinstance(r, Routine)
        assert r.name == "goodnight"
        assert len(r.steps) == 3

    def test_steps_are_parsed(self, manager):
        r = manager.create("goodnight", _goodnight_steps())
        assert r.steps[0].action == "turn_off"
        assert r.steps[0].target == "light.living_room"
        assert r.steps[0].params == {}
        assert r.steps[2].params == {"mode": "armed"}

    def test_name_lowercased(self, manager):
        r = manager.create("GoodNight", _goodnight_steps())
        assert r.name == "goodnight"

    def test_name_stripped(self, manager):
        r = manager.create("  morning  ", [{"action": "on", "target": "light.br"}])
        assert r.name == "morning"

    def test_overwrite_existing(self, manager):
        manager.create("test", [{"action": "a", "target": "t1"}])
        manager.create("test", [{"action": "b", "target": "t2"}])
        assert len(manager.list_all()) == 1
        assert manager.get("test").steps[0].action == "b"

    def test_empty_name_raises(self, manager):
        with pytest.raises(ValueError, match="name must not be empty"):
            manager.create("", _goodnight_steps())

    def test_whitespace_name_raises(self, manager):
        with pytest.raises(ValueError, match="name must not be empty"):
            manager.create("   ", _goodnight_steps())

    def test_empty_steps_raises(self, manager):
        with pytest.raises(ValueError, match="at least one step"):
            manager.create("empty", [])


# ── run ──────────────────────────────────────────────────────────────────

class TestRun:
    def test_run_all_succeed(self, manager):
        manager.create("goodnight", _goodnight_steps())
        results = manager.run("goodnight", _ok_dispatch)
        assert len(results) == 3
        assert all(r["ok"] for r in results)
        assert results[0]["result"] == "done:turn_off/light.living_room"

    def test_run_all_fail(self, manager):
        manager.create("goodnight", _goodnight_steps())
        results = manager.run("goodnight", _fail_dispatch)
        assert len(results) == 3
        assert all(not r["ok"] for r in results)
        assert "error" in results[0]

    def test_run_partial_failure(self, manager):
        manager.create("goodnight", _goodnight_steps())
        results = manager.run("goodnight", _partial_dispatch)
        assert results[0]["ok"] is True
        assert results[1]["ok"] is False
        assert "lock jammed" in results[1]["error"]
        assert results[2]["ok"] is True

    def test_run_missing_raises(self, manager):
        with pytest.raises(KeyError, match="not found"):
            manager.run("nonexistent", _ok_dispatch)

    def test_run_case_insensitive(self, manager):
        manager.create("Morning", [{"action": "on", "target": "light.br"}])
        results = manager.run("MORNING", _ok_dispatch)
        assert len(results) == 1
        assert results[0]["ok"]

    def test_run_result_includes_step_dict(self, manager):
        manager.create("x", [{"action": "a", "target": "t"}])
        results = manager.run("x", _ok_dispatch)
        assert results[0]["step"]["action"] == "a"
        assert results[0]["step"]["target"] == "t"


# ── list_all ─────────────────────────────────────────────────────────────

class TestListAll:
    def test_empty(self, manager):
        assert manager.list_all() == []

    def test_returns_all(self, manager):
        manager.create("a", [{"action": "x", "target": "t"}])
        manager.create("b", [{"action": "y", "target": "t"}])
        assert len(manager.list_all()) == 2

    def test_returns_routine_objects(self, manager):
        manager.create("r", [{"action": "x", "target": "t"}])
        for r in manager.list_all():
            assert isinstance(r, Routine)


# ── get ──────────────────────────────────────────────────────────────────

class TestGet:
    def test_existing(self, manager):
        manager.create("hello", [{"action": "x", "target": "t"}])
        r = manager.get("hello")
        assert r is not None
        assert r.name == "hello"

    def test_missing(self, manager):
        assert manager.get("nope") is None

    def test_case_insensitive(self, manager):
        manager.create("Morning", [{"action": "x", "target": "t"}])
        assert manager.get("morning") is not None
        assert manager.get("MORNING") is not None


# ── delete ───────────────────────────────────────────────────────────────

class TestDelete:
    def test_delete_existing(self, manager):
        manager.create("tmp", [{"action": "x", "target": "t"}])
        assert manager.delete("tmp") is True
        assert manager.get("tmp") is None

    def test_delete_missing(self, manager):
        assert manager.delete("nope") is False

    def test_delete_case_insensitive(self, manager):
        manager.create("TestRoutine", [{"action": "x", "target": "t"}])
        assert manager.delete("TESTROUTINE") is True
        assert manager.list_all() == []


# ── persistence ──────────────────────────────────────────────────────────

class TestPersistence:
    def test_roundtrip(self, rt_file):
        m1 = RoutineManager(rt_file)
        m1.create("goodnight", _goodnight_steps())
        m1.create("morning", [{"action": "on", "target": "light.br"}])

        m2 = RoutineManager(rt_file)
        assert len(m2.list_all()) == 2
        r = m2.get("goodnight")
        assert r is not None
        assert len(r.steps) == 3
        assert r.steps[2].params == {"mode": "armed"}

    def test_delete_persists(self, rt_file):
        m1 = RoutineManager(rt_file)
        m1.create("a", [{"action": "x", "target": "t"}])
        m1.create("b", [{"action": "y", "target": "t"}])
        m1.delete("a")

        m2 = RoutineManager(rt_file)
        assert len(m2.list_all()) == 1
        assert m2.get("a") is None

    def test_empty_file_loads_ok(self, rt_file):
        m = RoutineManager(rt_file)
        assert m.list_all() == []

    def test_corrupt_entry_skipped(self, rt_file):
        data = {"routines": [
            {"name": "ok", "steps": [{"action": "x", "target": "t"}]},
            {"bad_key": "no_name"},
        ]}
        with open(rt_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

        m = RoutineManager(rt_file)
        assert len(m.list_all()) == 1
        assert m.get("ok") is not None

    def test_json_file_content(self, rt_file):
        m = RoutineManager(rt_file)
        m.create("test", [{"action": "a", "target": "t", "params": {"k": "v"}}])
        with open(rt_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "routines" in data
        assert len(data["routines"]) == 1
        assert data["routines"][0]["name"] == "test"
        assert data["routines"][0]["steps"][0]["params"] == {"k": "v"}

    def test_preexisting_file_loaded(self, rt_file):
        data = {"routines": [
            {"name": "preset", "steps": [
                {"action": "off", "target": "light.all"},
            ]},
        ]}
        with open(rt_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

        m = RoutineManager(rt_file)
        assert len(m.list_all()) == 1
        r = m.get("preset")
        assert r.steps[0].action == "off"


# ── RoutineStep dataclass ────────────────────────────────────────────────

class TestRoutineStep:
    def test_defaults(self):
        s = RoutineStep(action="on", target="light.x")
        assert s.params == {}

    def test_with_params(self):
        s = RoutineStep(action="set", target="thermo.1", params={"temp": 20})
        assert s.params == {"temp": 20}
