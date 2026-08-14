"""Tests for skills.routines — routine create, run, list, delete."""

from __future__ import annotations

import json
import types
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from skills.routines import (
    SKILLS,
    _extract_routine_name,
    _parse_create_payload,
    skill_routine_create,
    skill_routine_delete,
    skill_routine_list,
    skill_routine_run,
)


# ── Helpers ──────────────────────────────────────────────────────────────


class _FakeResult:
    """Stand-in for anora.CommandResult."""

    def __init__(self, success: bool, message: str):
        self.success = success
        self.message = message


def _build_anora_stub(cfg: Optional[dict] = None):
    """Return a fake ``anora`` module with CFG and CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = cfg or {}
    mod.CommandResult = _FakeResult
    return mod


@pytest.fixture()
def anora_stub():
    return _build_anora_stub()


@pytest.fixture()
def routines_file(tmp_path):
    """Return a path to a fresh routines JSON file."""
    fp = str(tmp_path / "routines.json")
    return fp


@pytest.fixture()
def manager(routines_file):
    from anora_core.smart_home.routines import RoutineManager

    return RoutineManager(routines_file)


@pytest.fixture()
def seeded_manager(manager):
    """Manager with a 'goodnight' routine pre-created."""
    manager.create(
        "goodnight",
        [
            {"action": "turn_off", "target": "light.living_room"},
            {"action": "lock", "target": "lock.front_door"},
        ],
    )
    return manager


# ── _extract_routine_name ────────────────────────────────────────────────


class TestExtractRoutineName:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("goodnight", "goodnight"),
            ("run routine goodnight", "goodnight"),
            ("run the routine goodnight", "goodnight"),
            ("run goodnight", "goodnight"),
            ("start routine morning", "morning"),
            ("execute routine wake up", "wake up"),
            # Dutch
            ("voer routine uit goodnight", "goodnight"),
            ("start de routine morning", "morning"),
            ("draai routine bedtime", "bedtime"),
            # French
            ("lance routine matin", "matin"),
            ("lance la routine matin", "matin"),
            ("exécute routine soir", "soir"),
            # Trailing " routine" suffix stripped
            ("run the goodnight routine", "goodnight"),
            # Trailing " please" stripped
            ("run goodnight please", "goodnight"),
            # Empty
            ("", ""),
            ("  ", ""),
        ],
    )
    def test_extraction(self, text, expected):
        assert _extract_routine_name(text) == expected


# ── _parse_create_payload ────────────────────────────────────────────────


class TestParseCreatePayload:
    def test_basic(self):
        name, steps = _parse_create_payload(
            "create routine bedtime: turn_off light.bedroom, lock lock.front"
        )
        assert name == "bedtime"
        assert len(steps) == 2
        assert steps[0] == {"action": "turn_off", "target": "light.bedroom", "params": {}}
        assert steps[1] == {"action": "lock", "target": "lock.front", "params": {}}

    def test_with_params(self):
        name, steps = _parse_create_payload(
            "bedtime: set_temperature thermostat (temperature=18)"
        )
        assert name == "bedtime"
        assert len(steps) == 1
        assert steps[0]["action"] == "set_temperature"
        assert steps[0]["target"] == "thermostat"
        assert steps[0]["params"] == {"temperature": "18"}

    def test_dutch_prefix(self):
        name, steps = _parse_create_payload(
            "maak routine ochtend: turn_on light.kitchen"
        )
        assert name == "ochtend"

    def test_french_prefix(self):
        name, steps = _parse_create_payload(
            "cree routine matin: turn_on light.salon"
        )
        assert name == "matin"

    def test_no_colon_returns_none(self):
        name, steps = _parse_create_payload("create routine foo")
        assert name is None
        assert steps is None

    def test_empty_name_returns_none(self):
        name, steps = _parse_create_payload(": turn_off light")
        assert name is None
        assert steps is None

    def test_no_steps_returns_none(self):
        name, steps = _parse_create_payload("myname:")
        assert name is None
        assert steps is None

    def test_empty_string(self):
        name, steps = _parse_create_payload("")
        assert name is None
        assert steps is None

    def test_multi_params(self):
        name, steps = _parse_create_payload(
            "test: set alarm.home (mode=armed;level=high)"
        )
        assert steps[0]["params"] == {"mode": "armed", "level": "high"}

    def test_action_only_no_target(self):
        name, steps = _parse_create_payload("test: beep")
        assert name == "test"
        assert steps[0] == {"action": "beep", "target": "", "params": {}}


# ── skill_routine_create ─────────────────────────────────────────────────


class TestSkillRoutineCreate:
    def test_success(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_create(
                "create routine evening: turn_off light.hall, lock lock.back",
                speaker=None,
            )
        assert result.success is True
        assert "evening" in result.message
        assert "2 step(s)" in result.message

    def test_bad_format(self, anora_stub):
        with patch.dict("sys.modules", {"anora": anora_stub}):
            result = skill_routine_create("bla bla", speaker=None)
        assert result.success is False
        assert "specify" in result.message.lower()

    def test_empty_args(self, anora_stub):
        with patch.dict("sys.modules", {"anora": anora_stub}):
            result = skill_routine_create("", speaker=None)
        assert result.success is False

    def test_overwrite(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            skill_routine_create(
                "test: turn_off light.a", speaker=None,
            )
            result = skill_routine_create(
                "test: turn_on light.b, lock lock.c", speaker=None,
            )
        assert result.success is True
        assert "2 step(s)" in result.message


# ── skill_routine_run ────────────────────────────────────────────────────


class TestSkillRoutineRun:
    def test_success(self, anora_stub, routines_file, seeded_manager):
        def fake_dispatch(step):
            return "ok"

        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file), \
             patch("skills.routines._dispatch_step", side_effect=fake_dispatch):
            result = skill_routine_run("run routine goodnight", speaker=None)
        assert result.success is True
        assert "all 2 step(s) succeeded" in result.message

    def test_partial_failure(self, anora_stub, routines_file, seeded_manager):
        call_count = 0

        def partial_dispatch(step):
            nonlocal call_count
            call_count += 1
            if step.action == "lock":
                raise RuntimeError("jammed")
            return "ok"

        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file), \
             patch("skills.routines._dispatch_step", side_effect=partial_dispatch):
            result = skill_routine_run("run routine goodnight", speaker=None)
        assert result.success is True
        assert "1/2" in result.message

    def test_not_found(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_run("run routine nonexistent", speaker=None)
        assert result.success is False
        assert "not found" in result.message.lower()

    def test_empty_name(self, anora_stub):
        with patch.dict("sys.modules", {"anora": anora_stub}):
            result = skill_routine_run("", speaker=None)
        assert result.success is False
        assert "which routine" in result.message.lower()

    def test_case_insensitive(self, anora_stub, routines_file, seeded_manager):
        def fake_dispatch(step):
            return "ok"

        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file), \
             patch("skills.routines._dispatch_step", side_effect=fake_dispatch):
            result = skill_routine_run("run routine GoodNight", speaker=None)
        assert result.success is True


# ── skill_routine_list ───────────────────────────────────────────────────


class TestSkillRoutineList:
    def test_empty(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_list("", speaker=None)
        assert result.success is True
        assert "no routines" in result.message.lower()

    def test_with_routines(self, anora_stub, routines_file, seeded_manager):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_list("", speaker=None)
        assert result.success is True
        assert "goodnight" in result.message.lower()
        assert "turn_off" in result.message
        assert "lock" in result.message

    def test_multiple_routines(self, anora_stub, routines_file, seeded_manager):
        seeded_manager.create(
            "morning",
            [{"action": "turn_on", "target": "light.kitchen"}],
        )
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_list("list my routines", speaker=None)
        assert result.success is True
        assert "goodnight" in result.message.lower()
        assert "morning" in result.message.lower()


# ── skill_routine_delete ─────────────────────────────────────────────────


class TestSkillRoutineDelete:
    def test_success(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            # Seed via skill so same file is used
            skill_routine_create(
                "goodnight: turn_off light.living_room, lock lock.front",
                speaker=None,
            )
            result = skill_routine_delete("delete routine goodnight", speaker=None)
        assert result.success is True
        assert "deleted" in result.message.lower()

    def test_not_found(self, anora_stub, routines_file):
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.routines._ROUTINES_FILE", routines_file):
            result = skill_routine_delete("delete routine nope", speaker=None)
        assert result.success is False
        assert "not found" in result.message.lower()

    def test_empty_name(self, anora_stub):
        with patch.dict("sys.modules", {"anora": anora_stub}):
            result = skill_routine_delete("", speaker=None)
        assert result.success is False
        assert "which routine" in result.message.lower()


# ── _dispatch_step ───────────────────────────────────────────────────────


class TestDispatchStep:
    """Integration-level tests for the step dispatcher."""

    def test_unknown_action_raises(self, anora_stub):
        from anora_core.smart_home.routines import RoutineStep

        step = RoutineStep(action="fly", target="rocket")
        with patch.dict("sys.modules", {"anora": anora_stub}):
            from skills.routines import _dispatch_step

            with pytest.raises(ValueError, match="Unknown routine action"):
                _dispatch_step(step)

    def test_lock_action(self, anora_stub):
        from anora_core.smart_home.routines import RoutineStep

        step = RoutineStep(action="lock", target="lock.front_door")
        with patch.dict("sys.modules", {"anora": anora_stub}):
            from skills.routines import _dispatch_step

            result = _dispatch_step(step)
        assert result.success is True
        assert "Locked" in result.message

    def test_unlock_action(self, anora_stub):
        from anora_core.smart_home.routines import RoutineStep

        step = RoutineStep(action="unlock", target="lock.back")
        with patch.dict("sys.modules", {"anora": anora_stub}):
            from skills.routines import _dispatch_step

            result = _dispatch_step(step)
        assert result.success is True
        assert "Unlocked" in result.message

    def test_set_action(self, anora_stub):
        from anora_core.smart_home.routines import RoutineStep

        step = RoutineStep(
            action="set", target="alarm.home", params={"mode": "armed"},
        )
        with patch.dict("sys.modules", {"anora": anora_stub}):
            from skills.routines import _dispatch_step

            result = _dispatch_step(step)
        assert result.success is True
        assert "Set" in result.message


# ── SKILLS registration ─────────────────────────────────────────────────


class TestRegistration:
    def test_skills_list_has_four_entries(self):
        assert len(SKILLS) == 9

    def test_all_entries_have_required_keys(self):
        for entry in SKILLS:
            assert "name" in entry
            assert "fn" in entry
            assert "aliases" in entry
            assert callable(entry["fn"])
            assert len(entry["aliases"]) >= 1

    @pytest.mark.parametrize(
        "name",
        ["routine_create", "routine_run", "routine_list", "routine_delete"],
    )
    def test_skill_name_present(self, name):
        names = [s["name"] for s in SKILLS]
        assert name in names

    def test_trilingual_aliases_present(self):
        """Each skill should have at least one Dutch and one French alias."""
        dutch_markers = {"maak", "voer", "draai", "toon", "mijn", "welke",
                         "lijst", "verwijder", "wis", "start",
                         "slaaptijd", "sjablonen", "sjabloon", "ochtend",
                         "vertrek", "thuiskomst", "familie",
                         "automatiseringsregel", "automatiseringsregels",
                         "regels", "regel", "pas", "nieuwe", "voeg"}
        french_markers = {"crée", "créer", "cree", "creer", "lance",
                          "exécute", "execute", "liste", "mes", "quelles",
                          "montre", "affiche", "supprime", "efface",
                          "nouvelle", "routine", "coucher", "matin",
                          "départ", "arrivée", "modèle", "modèles",
                          "règle", "règles", "automatisation",
                          "ajouter", "créer"}
        for entry in SKILLS:
            aliases_lower = {a.lower() for a in entry["aliases"]}
            all_words = set()
            for a in aliases_lower:
                all_words.update(a.split())
            has_dutch = bool(all_words & dutch_markers)
            has_french = bool(all_words & french_markers)
            assert has_dutch, f"{entry['name']} missing Dutch alias"
            assert has_french, f"{entry['name']} missing French alias"
