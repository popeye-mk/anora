"""Tests for skills/care.py — medication care skills.

Covers C2.3 and C2.3b:
    • test add parses time + name
    • test taken acknowledges
    • test list returns formatted
    • test auto_discover_skills() finds medication skills
    • test status shows compliance
    • test status requires admin/family permission
    • test remove deletes schedule
    • test end-to-end: trilingual alias routing
"""

from __future__ import annotations

import os
import sys
import types
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest


# ── Helpers ──────────────────────────────────────────────────────────────


class _FakeResult:
    """Stand-in for anora.CommandResult."""

    def __init__(self, ok: bool, message: str = ""):
        self.ok = ok
        self.message = message

    def __repr__(self) -> str:
        return f"_FakeResult(ok={self.ok!r}, message={self.message!r})"


def _build_anora_stub():
    """Return a fake ``anora`` module with CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = {}
    mod.CommandResult = _FakeResult
    return mod


class _FakeSpeaker:
    """Minimal speaker stub with a user_id attribute."""

    def __init__(self, user_id: str = "testuser"):
        self.user_id = user_id


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture()
def anora_stub():
    stub = _build_anora_stub()
    with patch.dict("sys.modules", {"anora": stub}):
        yield stub


@pytest.fixture()
def _patch_anora(anora_stub):
    """Ensure anora module is stubbed for every test that needs it."""
    yield anora_stub


@pytest.fixture()
def med_manager(tmp_path):
    """Return a fresh MedicationManager backed by a temp file."""
    from anora_core.care.medication import MedicationManager
    return MedicationManager(filepath=str(tmp_path / "medications.json"))


@pytest.fixture()
def care_module(_patch_anora, med_manager):
    """Import skills.care with a temporary MedicationManager injected."""
    # Clear cached module so we get a fresh import
    sys.modules.pop("skills.care", None)
    import skills.care as care_mod
    care_mod.set_medication_manager(med_manager)
    yield care_mod
    # Cleanup
    care_mod._manager = None
    sys.modules.pop("skills.care", None)


@pytest.fixture()
def speaker():
    """Default test speaker."""
    return _FakeSpeaker("testuser")


ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ── C2.3: Test add parses time + name ────────────────────────────────────


class TestMedicationAdd:
    """skill_medication_add parses times, name, days, and critical flag."""

    def test_add_parses_12h_times(self, care_module, speaker, med_manager):
        """12-hour times like '8am and 8pm' are parsed correctly."""
        result = care_module.skill_medication_add(
            "add medication metformin at 8am and 8pm", speaker,
        )
        assert result.ok is True
        assert "metformin" in result.message
        assert "08:00" in result.message
        assert "20:00" in result.message

        # Verify persisted
        schedules = med_manager.list_schedules("testuser")
        assert len(schedules) == 1
        assert schedules[0]["med_name"] == "metformin"
        assert schedules[0]["times"] == ["08:00", "20:00"]

    def test_add_parses_24h_times(self, care_module, speaker, med_manager):
        """24-hour times like '08:00 and 20:00' are parsed correctly."""
        result = care_module.skill_medication_add(
            "set medication aspirin at 08:00 and 20:00 every day", speaker,
        )
        assert result.ok is True
        assert "aspirin" in result.message

        schedules = med_manager.list_schedules("testuser")
        assert len(schedules) == 1
        assert schedules[0]["times"] == ["08:00", "20:00"]

    def test_add_parses_critical_flag(self, care_module, speaker, med_manager):
        """The 'critical' keyword sets the critical flag."""
        result = care_module.skill_medication_add(
            "add medication warfarin at 9am critical", speaker,
        )
        assert result.ok is True
        assert "critical" in result.message.lower()

        schedules = med_manager.list_schedules("testuser")
        assert schedules[0]["critical"] is True

    def test_add_parses_specific_days(self, care_module, speaker, med_manager):
        """Specific day names are parsed from the input."""
        result = care_module.skill_medication_add(
            "add medication aspirin at 12pm on monday wednesday friday", speaker,
        )
        assert result.ok is True

        schedules = med_manager.list_schedules("testuser")
        assert set(schedules[0]["days"]) == {"mon", "wed", "fri"}

    def test_add_defaults_to_every_day(self, care_module, speaker, med_manager):
        """When no days are specified, defaults to every day."""
        result = care_module.skill_medication_add(
            "add medication vitamin at 9am", speaker,
        )
        assert result.ok is True

        schedules = med_manager.list_schedules("testuser")
        assert set(schedules[0]["days"]) == set(ALL_DAYS)

    def test_add_no_times_returns_error(self, care_module, speaker):
        """Missing times produce an error message."""
        result = care_module.skill_medication_add(
            "add medication metformin", speaker,
        )
        assert result.ok is False
        assert "time" in result.message.lower()

    def test_add_fallback_generic_name(self, care_module, speaker, med_manager):
        """When no medication name is found, uses 'medication' as fallback."""
        result = care_module.skill_medication_add(
            "remind me pills at 8am and 8pm", speaker,
        )
        assert result.ok is True

        schedules = med_manager.list_schedules("testuser")
        assert len(schedules) == 1
        # The name should be some non-empty string
        assert schedules[0]["med_name"]

    def test_add_dutch_day_names(self, care_module, speaker, med_manager):
        """Dutch day names like 'maandag' are parsed correctly."""
        result = care_module.skill_medication_add(
            "medicijn toevoegen aspirine om 12:00 op maandag woensdag vrijdag",
            speaker,
        )
        assert result.ok is True

        schedules = med_manager.list_schedules("testuser")
        assert set(schedules[0]["days"]) == {"mon", "wed", "fri"}

    def test_add_french_day_names(self, care_module, speaker, med_manager):
        """French day names like 'lundi' are parsed correctly."""
        result = care_module.skill_medication_add(
            "ajouter médicament aspirine à 12:00 lundi mercredi vendredi",
            speaker,
        )
        assert result.ok is True

        schedules = med_manager.list_schedules("testuser")
        assert set(schedules[0]["days"]) == {"mon", "wed", "fri"}


# ── C2.3: Test taken acknowledges ────────────────────────────────────────


class TestMedicationTaken:
    """skill_medication_taken acknowledges due medications."""

    def test_taken_specific_med(self, care_module, speaker, med_manager):
        """Acknowledging a specific medication by name."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)

        # Patch datetime.now to be within the due window
        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday 08:05
        with patch("skills.care.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
            result = care_module.skill_medication_taken("I took my metformin", speaker)

        assert result.ok is True
        assert "metformin" in result.message.lower()

    def test_taken_all_due(self, care_module, speaker, med_manager):
        """When no specific med is named, all due meds are acknowledged."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)
        med_manager.add_schedule("testuser", "aspirin", times=["08:00"], days=ALL_DAYS)

        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday 08:05
        with patch("skills.care.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
            result = care_module.skill_medication_taken("I took my pills", speaker)

        assert result.ok is True
        assert "taken" in result.message.lower() or "marked" in result.message.lower()

    def test_taken_no_schedules(self, care_module, speaker):
        """When user has no schedules, a helpful message is returned."""
        result = care_module.skill_medication_taken("I took my pills", speaker)
        assert result.ok is True
        assert "add medication" in result.message.lower() or "no medications" in result.message.lower()

    def test_taken_none_due(self, care_module, speaker, med_manager):
        """When no meds are due right now, user gets a reassuring message."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)

        # Time is well outside the due window
        now = datetime(2026, 4, 6, 15, 0, 0)  # Monday 15:00
        with patch("skills.care.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
            result = care_module.skill_medication_taken("I took my pills", speaker)

        assert result.ok is True


# ── C2.3: Test list returns formatted ────────────────────────────────────


class TestMedicationList:
    """skill_medication_list returns a formatted list of medications."""

    def test_list_returns_formatted(self, care_module, speaker, med_manager):
        """List shows all medications with times and days."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00", "20:00"], days=ALL_DAYS)
        med_manager.add_schedule(
            "testuser", "warfarin", times=["09:00"], days=ALL_DAYS, critical=True,
        )

        result = care_module.skill_medication_list("", speaker)
        assert result.ok is True
        assert "metformin" in result.message
        assert "warfarin" in result.message
        assert "08:00" in result.message
        assert "20:00" in result.message
        assert "critical" in result.message.lower() or "⚠️" in result.message

    def test_list_empty(self, care_module, speaker):
        """Empty schedule returns a helpful message."""
        result = care_module.skill_medication_list("", speaker)
        assert result.ok is True
        assert "no medications" in result.message.lower()

    def test_list_shows_count(self, care_module, speaker, med_manager):
        """List header includes the medication count."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)
        med_manager.add_schedule("testuser", "aspirin", times=["12:00"], days=ALL_DAYS)

        result = care_module.skill_medication_list("", speaker)
        assert result.ok is True
        assert "2" in result.message


# ── C2.3b: Test status shows compliance ──────────────────────────────────


class TestMedicationStatus:
    """skill_medication_status shows compliance report."""

    def test_status_shows_compliance(self, care_module, speaker, med_manager):
        """Status shows compliance percentage for the user."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)

        # Acknowledge one dose
        med_manager.acknowledge("testuser", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        result = care_module.skill_medication_status("", speaker)
        assert result.ok is True
        assert "metformin" in result.message
        # Should contain percentage info
        assert "%" in result.message

    def test_status_no_schedules(self, care_module, speaker):
        """Status for user with no schedules returns informative message."""
        result = care_module.skill_medication_status("", speaker)
        assert result.ok is True
        assert "no medication" in result.message.lower()

    def test_status_requires_admin_for_other_user(self, care_module, med_manager):
        """Viewing another user's status requires admin/family permission."""
        med_manager.add_schedule("mama", "metformin", times=["08:00"], days=ALL_DAYS)

        caller = _FakeSpeaker("testuser")

        # Mock the access guard to return "guest" role
        with patch("skills.care._check_care_permission", return_value=False):
            result = care_module.skill_medication_status(
                "did mama take her pills", caller,
            )

        assert result.ok is False
        assert "permission" in result.message.lower()

    def test_status_admin_can_view_other_user(self, care_module, med_manager):
        """Admin can view another user's medication status."""
        med_manager.add_schedule("mama", "metformin", times=["08:00"], days=ALL_DAYS)
        med_manager.acknowledge("mama", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        caller = _FakeSpeaker("admin")

        with patch("skills.care._check_care_permission", return_value=True):
            result = care_module.skill_medication_status(
                "did mama take her pills", caller,
            )

        assert result.ok is True
        assert "metformin" in result.message

    def test_status_own_user_no_permission_check(self, care_module, speaker, med_manager):
        """Viewing own status does not require special permissions."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)

        # Even with permission check returning False, own status should work
        with patch("skills.care._check_care_permission", return_value=False):
            result = care_module.skill_medication_status("medication status", speaker)

        assert result.ok is True
        assert "metformin" in result.message


# ── C2.3b: Test remove deletes schedule ──────────────────────────────────


class TestMedicationRemove:
    """skill_medication_remove deletes a medication schedule."""

    def test_remove_deletes_schedule(self, care_module, speaker, med_manager):
        """Removing a medication deletes it from the schedule."""
        med_manager.add_schedule("testuser", "metformin", times=["08:00"], days=ALL_DAYS)
        assert len(med_manager.list_schedules("testuser")) == 1

        result = care_module.skill_medication_remove(
            "remove metformin from my medications", speaker,
        )
        assert result.ok is True
        assert "metformin" in result.message
        assert "removed" in result.message.lower()

        # Verify it's gone
        assert len(med_manager.list_schedules("testuser")) == 0

    def test_remove_nonexistent_returns_error(self, care_module, speaker):
        """Removing a medication that doesn't exist returns an error."""
        result = care_module.skill_medication_remove(
            "remove aspirin from my medications", speaker,
        )
        assert result.ok is False
        assert "not found" in result.message.lower() or "no medication" in result.message.lower()

    def test_remove_no_name_returns_error(self, care_module, speaker):
        """Removing without specifying a name returns an error."""
        result = care_module.skill_medication_remove("remove medication", speaker)
        assert result.ok is False
        assert "specify" in result.message.lower() or "which" in result.message.lower()


# ── C2.3: Test auto_discover_skills() finds medication skills ────────────


class TestAutoDiscover:
    """Verify auto_discover_skills() picks up the medication care skills."""

    def test_auto_discover_finds_medication_skills(self, _patch_anora):
        """auto_discover_skills() registers all 5 medication skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        # Clear cached module so auto_discover re-imports cleanly.
        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        count = auto_discover_skills(registry, skills_dir)

        assert count > 0
        # All 5 medication skills should be registered
        assert "medication_add" in registry.skills
        assert "medication_taken" in registry.skills
        assert "medication_list" in registry.skills
        assert "medication_status" in registry.skills
        assert "medication_remove" in registry.skills

    def test_auto_discover_registers_aliases(self, _patch_anora):
        """auto_discover registers trilingual aliases for medication skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        # English aliases
        name, _ = registry.resolve("add medication")
        assert name == "medication_add"

        name, _ = registry.resolve("list medications")
        assert name == "medication_list"

        name, _ = registry.resolve("medication status")
        assert name == "medication_status"

        name, _ = registry.resolve("remove medication")
        assert name == "medication_remove"


# ── C2.3b: Test end-to-end trilingual alias routing ─────────────────────


class TestTrilingualAliasRouting:
    """Trilingual aliases route to the correct medication skills."""

    @pytest.fixture(autouse=True)
    def _setup_registry(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        self.registry = SkillRegistry()
        auto_discover_skills(self.registry, skills_dir)

    # ── English ──

    def test_en_add_medication(self):
        name, _ = self.registry.resolve("add medication")
        assert name == "medication_add"

    def test_en_took_pills(self):
        name, _ = self.registry.resolve("I took my pills")
        assert name == "medication_taken"

    def test_en_list_medications(self):
        name, _ = self.registry.resolve("list medications")
        assert name == "medication_list"

    def test_en_medication_status(self):
        name, _ = self.registry.resolve("medication status")
        assert name == "medication_status"

    def test_en_remove_medication(self):
        name, _ = self.registry.resolve("remove medication")
        assert name == "medication_remove"

    # ── Dutch ──

    def test_nl_medicijn_toevoegen(self):
        name, _ = self.registry.resolve("medicijn toevoegen")
        assert name == "medication_add"

    def test_nl_medicijnen_genomen(self):
        name, _ = self.registry.resolve("medicijnen genomen")
        assert name == "medication_taken"

    def test_nl_medicijnen_lijst(self):
        name, _ = self.registry.resolve("medicijnen lijst")
        assert name == "medication_list"

    def test_nl_medicijn_status(self):
        name, _ = self.registry.resolve("medicijn status")
        assert name == "medication_status"

    def test_nl_medicijn_verwijderen(self):
        name, _ = self.registry.resolve("medicijn verwijderen")
        assert name == "medication_remove"

    # ── French ──

    def test_fr_ajouter_medicament(self):
        name, _ = self.registry.resolve("ajouter médicament")
        assert name == "medication_add"

    def test_fr_jai_pris_mes_medicaments(self):
        name, _ = self.registry.resolve("j'ai pris mes médicaments")
        assert name == "medication_taken"

    def test_fr_liste_medicaments(self):
        name, _ = self.registry.resolve("liste médicaments")
        assert name == "medication_list"

    def test_fr_statut_medicament(self):
        name, _ = self.registry.resolve("statut médicament")
        assert name == "medication_status"

    def test_fr_supprimer_medicament(self):
        name, _ = self.registry.resolve("supprimer médicament")
        assert name == "medication_remove"


# ── Parsing unit tests ───────────────────────────────────────────────────


class TestParsingHelpers:
    """Unit tests for the natural-language parsing functions."""

    @pytest.fixture(autouse=True)
    def _import_care(self, _patch_anora):
        sys.modules.pop("skills.care", None)
        import skills.care as care_mod
        self.care = care_mod

    def test_parse_times_12h(self):
        assert self.care._parse_times("at 8am and 8pm") == ["08:00", "20:00"]

    def test_parse_times_24h(self):
        assert self.care._parse_times("at 08:00 and 20:00") == ["08:00", "20:00"]

    def test_parse_times_mixed(self):
        result = self.care._parse_times("at 8am and 20:00")
        assert "08:00" in result
        assert "20:00" in result

    def test_parse_times_with_minutes(self):
        assert self.care._parse_times("at 8:30am") == ["08:30"]

    def test_parse_times_noon(self):
        assert self.care._parse_times("at 12pm") == ["12:00"]

    def test_parse_times_midnight(self):
        assert self.care._parse_times("at 12am") == ["00:00"]

    def test_parse_days_every_day(self):
        result = self.care._parse_days("every day")
        assert set(result) == set(ALL_DAYS)

    def test_parse_days_daily(self):
        result = self.care._parse_days("daily")
        assert set(result) == set(ALL_DAYS)

    def test_parse_days_specific(self):
        result = self.care._parse_days("on monday and friday")
        assert set(result) == {"mon", "fri"}

    def test_parse_days_dutch(self):
        result = self.care._parse_days("op maandag en vrijdag")
        assert set(result) == {"mon", "fri"}

    def test_parse_days_french(self):
        result = self.care._parse_days("lundi et vendredi")
        assert set(result) == {"mon", "fri"}

    def test_parse_days_default_all(self):
        """No day info defaults to every day."""
        result = self.care._parse_days("at 8am")
        assert set(result) == set(ALL_DAYS)

    def test_parse_med_name(self):
        name = self.care._parse_med_name("add medication metformin at 8am and 8pm")
        assert name == "metformin"

    def test_parse_med_name_strips_filler(self):
        name = self.care._parse_med_name("set medication aspirin at 12pm every day")
        assert name == "aspirin"

    def test_parse_critical_true(self):
        assert self.care._parse_critical("metformin at 8am critical") is True

    def test_parse_critical_false(self):
        assert self.care._parse_critical("metformin at 8am") is False

    def test_parse_critical_dutch(self):
        assert self.care._parse_critical("metformin om 8:00 belangrijk") is True

    def test_parse_critical_french(self):
        assert self.care._parse_critical("metformin à 8h critique") is True


# ── Target user extraction tests ─────────────────────────────────────────


class TestTargetUserExtraction:
    """Tests for _extract_target_user helper."""

    @pytest.fixture(autouse=True)
    def _import_care(self, _patch_anora):
        sys.modules.pop("skills.care", None)
        import skills.care as care_mod
        self.care = care_mod

    def test_extract_mama(self):
        result = self.care._extract_target_user(
            "did mama take her pills", "default",
        )
        assert result == "mama"

    def test_extract_for_papa(self):
        result = self.care._extract_target_user(
            "medication status for papa", "default",
        )
        assert result == "papa"

    def test_extract_default_fallback(self):
        result = self.care._extract_target_user(
            "medication status", "testuser",
        )
        assert result == "testuser"

    def test_extract_my_pills_returns_default(self):
        """'my pills' should not extract 'my' as a user."""
        result = self.care._extract_target_user(
            "did I take my pills", "testuser",
        )
        assert result == "testuser"


# ── C3.2: Test skill_help_request calls handle_help_request ──────────────


class TestHelpRequestSkill:
    """skill_help_request delegates to handle_help_request."""

    def test_skill_calls_handle_help_request(self, care_module, speaker):
        """skill_help_request returns a reassuring message for fall phrases."""
        result = care_module.skill_help_request("I fell", speaker)
        assert result.ok is True
        assert "help" in result.message.lower() or "112" in result.message

    def test_skill_non_trigger_returns_help_offer(self, care_module, speaker):
        """Non-trigger input returns a generic help offer."""
        result = care_module.skill_help_request("", speaker)
        assert result.ok is True
        assert "help" in result.message.lower()


# ── C3.2: Test auto_discover finds help_request skill ────────────────────


class TestAutoDiscoverHelpRequest:
    """auto_discover_skills() picks up the help_request skill."""

    def test_auto_discover_finds_help_request(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert "help_request" in registry.skills

    def test_i_fell_routes_to_help_request(self, _patch_anora):
        """'I fell' routes to help_request (not emergency)."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("I fell")
        assert name == "help_request"

    def test_ik_ben_gevallen_routes_to_help_request(self, _patch_anora):
        """NL 'ik ben gevallen' routes to help_request."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("ik ben gevallen")
        assert name == "help_request"

    def test_je_suis_tombe_routes_to_help_request(self, _patch_anora):
        """FR 'je suis tombé' routes to help_request."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("je suis tombé")
        assert name == "help_request"


# ── C3.2b: Test no duplicate aliases between emergency.py + care.py ──────


class TestNoDuplicateAliases:
    """No alias appears in both emergency.py and care.py SKILLS lists."""

    def test_no_duplicate_aliases(self, _patch_anora):
        """Aliases in care.py and emergency.py must not overlap."""
        sys.modules.pop("skills.care", None)
        sys.modules.pop("skills.emergency", None)

        import skills.care as care_mod
        import skills.emergency as emergency_mod

        care_aliases = set()
        for entry in care_mod.SKILLS:
            for alias in entry.get("aliases", []):
                care_aliases.add(alias.strip().lower())

        emergency_aliases = set()
        for entry in emergency_mod.SKILLS:
            for alias in entry.get("aliases", []):
                emergency_aliases.add(alias.strip().lower())

        overlap = care_aliases & emergency_aliases
        assert overlap == set(), (
            f"Duplicate aliases found between care.py and emergency.py: {overlap}"
        )

    def test_help_me_routes_to_emergency(self, _patch_anora):
        """'help me' routes to emergency.py (not care.py)."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("help me")
        assert name == "emergency_medical"

    def test_i_fell_routes_to_care(self, _patch_anora):
        """'I fell' routes to care.py (not emergency.py)."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        skills_dir = os.path.normpath(skills_dir)

        sys.modules.pop("skills.care", None)
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("I fell")
        assert name == "help_request"


# ── C3.2b: Test SafetyAgent handles both help + fall phrases ─────────────


class TestSafetyAgentFallRouting:
    """SafetyAgent handles fall phrases via can_handle and plan."""

    def test_safety_agent_can_handle_i_fell(self):
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )
        ctx = AgentContext(user_text="I fell", language="en")
        assert agent.can_handle(ctx) is True

    def test_safety_agent_can_handle_ik_ben_gevallen(self):
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )
        ctx = AgentContext(user_text="ik ben gevallen", language="nl")
        assert agent.can_handle(ctx) is True

    def test_safety_agent_can_handle_je_suis_tombe(self):
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )
        ctx = AgentContext(user_text="je suis tombé", language="fr")
        assert agent.can_handle(ctx) is True

    def test_safety_agent_plans_fall_for_i_fell(self):
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )
        ctx = AgentContext(user_text="I fell down", language="en")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get("fall") is True

    def test_safety_agent_plans_emergency_for_help_me(self):
        """'help me' should plan as emergency (medical), not fall."""
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )
        ctx = AgentContext(user_text="help me", language="en")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get("emergency") == "medical"
        assert "fall" not in plan

    def test_safety_agent_handles_both_help_and_fall(self):
        """SafetyAgent handles both 'help me' and 'I fell' phrases."""
        from anora_core.agents.safety_agent import SafetyAgent
        from anora_core.agents.types import AgentContext

        agent = SafetyAgent(
            cfg={}, audit_fn=lambda *a, **kw: None,
        )

        # "help me" → emergency
        ctx_help = AgentContext(user_text="help me", language="en")
        assert agent.can_handle(ctx_help) is True

        # "I fell" → fall
        ctx_fall = AgentContext(user_text="I fell", language="en")
        assert agent.can_handle(ctx_fall) is True
