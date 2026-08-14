"""Tests for skills/emergency.py — emergency trigger skills."""

from __future__ import annotations

import os
import sys
import types
from unittest.mock import MagicMock, patch

import pytest


# ── Helpers ──────────────────────────────────────────────────────────────


class _FakeResult:
    """Stand-in for anora.CommandResult."""

    def __init__(self, success: bool, message: str):
        self.success = success
        self.message = message


def _build_anora_stub():
    """Return a fake ``anora`` module with CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = {}
    mod.CommandResult = _FakeResult
    return mod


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
def emergency_module(_patch_anora, tmp_path):
    """Import skills.emergency with a temporary EmergencyManager."""
    # Create minimal protocol + contacts files for a real manager.
    import json

    protocols = {
        "protocols": [
            {
                "name": "gas_leak",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Gas leak!"}},
                    {"action": "log_event", "params": {"note": "gas_leak triggered"}},
                ],
            },
            {
                "name": "fire",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Fire!"}},
                    {"action": "log_event", "params": {"note": "fire triggered"}},
                ],
            },
            {
                "name": "intruder",
                "severity": "high",
                "steps": [
                    {"action": "log_event", "params": {"note": "intruder detected"}},
                    {"action": "send_alert", "params": {"detail": "Intruder"}},
                ],
            },
            {
                "name": "medical",
                "severity": "high",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Medical emergency."}},
                    {"action": "send_alert", "params": {"detail": "Medical emergency"}},
                ],
            },
            {
                "name": "flood",
                "severity": "high",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Water leak!"}},
                    {"action": "smart_home", "params": {"action": "shut_off_water_valve"}},
                ],
            },
        ]
    }
    contacts = {"contacts": [{"name": "Jan", "email": "jan@example.com", "phone": "", "relationship": "family"}]}

    proto_path = str(tmp_path / "emergency_protocols.json")
    contacts_path = str(tmp_path / "emergency_contacts.json")
    with open(proto_path, "w", encoding="utf-8") as f:
        json.dump(protocols, f)
    with open(contacts_path, "w", encoding="utf-8") as f:
        json.dump(contacts, f)

    # Remove cached module so it re-imports with our stub.
    sys.modules.pop("skills.emergency", None)
    import skills.emergency as mod

    # Replace the module-level manager with one using our temp files.
    from anora_core.safety.emergency import EmergencyManager

    mgr = EmergencyManager(proto_path, contacts_path)
    mod._manager = mgr
    return mod


# ── Test: each trigger skill calls EmergencyManager.trigger() ───────────


class TestTriggerSkills:
    """Test that each emergency skill delegates to EmergencyManager.trigger()."""

    def test_gas_trigger_calls_manager(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": True, "protocol": "gas_leak", "steps_executed": 2}) as mock_trigger:
            # Re-patch _get_manager to return the same manager
            emergency_module._manager = emergency_module._get_manager()
            result = emergency_module.skill_emergency_gas("", speaker=None)
        assert result.success
        assert "gas leak" in result.message.lower() or "protocol activated" in result.message.lower()

    def test_fire_trigger_calls_manager(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": True, "protocol": "fire", "steps_executed": 2}) as mock_trigger:
            result = emergency_module.skill_emergency_fire("", speaker=None)
        assert result.success
        assert "fire" in result.message.lower()

    def test_intruder_trigger_calls_manager(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": True, "protocol": "intruder", "steps_executed": 2}) as mock_trigger:
            result = emergency_module.skill_emergency_intruder("", speaker=None)
        assert result.success
        assert "intruder" in result.message.lower()

    def test_medical_trigger_calls_manager(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": True, "protocol": "medical", "steps_executed": 2}) as mock_trigger:
            result = emergency_module.skill_emergency_medical("", speaker=None)
        assert result.success
        assert "medical" in result.message.lower()

    def test_flood_trigger_calls_manager(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": True, "protocol": "flood", "steps_executed": 2}) as mock_trigger:
            result = emergency_module.skill_emergency_flood("", speaker=None)
        assert result.success
        assert "flood" in result.message.lower()

    def test_gas_trigger_returns_error_on_failure(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": False, "error": "Unknown protocol: gas_leak"}):
            result = emergency_module.skill_emergency_gas("", speaker=None)
        assert not result.success
        assert "failed" in result.message.lower()

    def test_fire_trigger_returns_error_on_failure(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": False, "error": "Unknown protocol: fire"}):
            result = emergency_module.skill_emergency_fire("", speaker=None)
        assert not result.success

    def test_intruder_trigger_returns_error_on_failure(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": False, "error": "Unknown protocol: intruder"}):
            result = emergency_module.skill_emergency_intruder("", speaker=None)
        assert not result.success

    def test_medical_trigger_returns_error_on_failure(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": False, "error": "Unknown protocol: medical"}):
            result = emergency_module.skill_emergency_medical("", speaker=None)
        assert not result.success

    def test_flood_trigger_returns_error_on_failure(self, emergency_module):
        with patch.object(emergency_module._get_manager(), "trigger", return_value={"ok": False, "error": "Unknown protocol: flood"}):
            result = emergency_module.skill_emergency_flood("", speaker=None)
        assert not result.success


# ── Test: real EmergencyManager integration (end-to-end) ────────────────


class TestEndToEnd:
    """End-to-end: skill → EmergencyManager.trigger() with real protocols."""

    def test_gas_triggers_real_protocol(self, emergency_module):
        """'I smell gas' → skill → EmergencyManager triggers gas_leak protocol."""
        result = emergency_module.skill_emergency_gas("", speaker=None)
        assert result.success
        assert "gas leak" in result.message.lower() or "protocol activated" in result.message.lower()

    def test_fire_triggers_real_protocol(self, emergency_module):
        result = emergency_module.skill_emergency_fire("", speaker=None)
        assert result.success
        assert "fire" in result.message.lower()

    def test_intruder_triggers_real_protocol(self, emergency_module):
        result = emergency_module.skill_emergency_intruder("", speaker=None)
        assert result.success
        assert "intruder" in result.message.lower()

    def test_medical_triggers_real_protocol(self, emergency_module):
        result = emergency_module.skill_emergency_medical("", speaker=None)
        assert result.success
        assert "medical" in result.message.lower()

    def test_flood_triggers_real_protocol(self, emergency_module):
        result = emergency_module.skill_emergency_flood("", speaker=None)
        assert result.success
        assert "flood" in result.message.lower()


# ── Test: trilingual alias routing ──────────────────────────────────────


class TestTrilingualAliases:
    """Verify SKILLS list has correct aliases for all three languages."""

    def test_skills_list_exported(self, emergency_module):
        assert hasattr(emergency_module, "SKILLS")
        assert isinstance(emergency_module.SKILLS, list)
        assert len(emergency_module.SKILLS) == 11

    def test_gas_aliases_en(self, emergency_module):
        gas_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_gas")
        aliases = [a.lower() for a in gas_skill["aliases"]]
        assert "i smell gas" in aliases

    def test_gas_aliases_nl(self, emergency_module):
        gas_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_gas")
        aliases = [a.lower() for a in gas_skill["aliases"]]
        assert "ik ruik gas" in aliases

    def test_gas_aliases_fr(self, emergency_module):
        gas_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_gas")
        aliases = [a.lower() for a in gas_skill["aliases"]]
        assert "je sens du gaz" in aliases

    def test_fire_aliases_en(self, emergency_module):
        fire_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_fire")
        aliases = [a.lower() for a in fire_skill["aliases"]]
        assert "there's a fire" in aliases or "there is a fire" in aliases

    def test_fire_aliases_nl(self, emergency_module):
        fire_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_fire")
        aliases = [a.lower() for a in fire_skill["aliases"]]
        assert "er is brand" in aliases

    def test_fire_aliases_fr(self, emergency_module):
        fire_skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_fire")
        aliases = [a.lower() for a in fire_skill["aliases"]]
        assert "il y a un incendie" in aliases

    def test_intruder_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_intruder")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "someone broke in" in aliases

    def test_intruder_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_intruder")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "er is ingebroken" in aliases

    def test_intruder_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_intruder")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "quelqu'un est entré" in aliases

    def test_medical_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_medical")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "call for help" in aliases

    def test_medical_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_medical")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "help me" in aliases

    def test_medical_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_medical")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "à l'aide" in aliases

    def test_flood_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_flood")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "water leak" in aliases

    def test_flood_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_flood")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "waterlek" in aliases

    def test_flood_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "emergency_flood")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "fuite d'eau" in aliases

    def test_all_skills_have_fn(self, emergency_module):
        """Every SKILLS entry must have a callable fn."""
        for entry in emergency_module.SKILLS:
            assert callable(entry["fn"]), f"{entry['name']} has no callable fn"

    def test_all_skills_have_aliases(self, emergency_module):
        """Every SKILLS entry must have at least one alias."""
        for entry in emergency_module.SKILLS:
            assert len(entry["aliases"]) >= 1, f"{entry['name']} has no aliases"


# ── Test: auto_discover_skills() finds emergency trigger skills ─────────


class TestAutoDiscover:
    """Verify auto_discover_skills() picks up the emergency skills."""

    def test_auto_discover_finds_emergency_skills(self, _patch_anora):
        """auto_discover_skills() registers all 5 emergency trigger skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )

        # Clear cached module so auto_discover re-imports cleanly.
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        count = auto_discover_skills(registry, skills_dir)

        # The emergency module should have registered 5 skills.
        assert "emergency_gas" in registry.skills
        assert "emergency_fire" in registry.skills
        assert "emergency_intruder" in registry.skills
        assert "emergency_medical" in registry.skills
        assert "emergency_flood" in registry.skills

    def test_auto_discover_registers_aliases(self, _patch_anora):
        """auto_discover registers trilingual aliases for emergency skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        # Check a representative set of aliases resolve correctly.
        name, _ = registry.resolve("i smell gas")
        assert name == "emergency_gas"

        name, _ = registry.resolve("er is brand")
        assert name == "emergency_fire"

        name, _ = registry.resolve("quelqu'un est entré")
        assert name == "emergency_intruder"

        name, _ = registry.resolve("help me")
        assert name == "emergency_medical"

        name, _ = registry.resolve("waterlek")
        assert name == "emergency_flood"

    def test_alias_routing_en_i_smell_gas(self, _patch_anora):
        """EN alias 'I smell gas' routes to emergency_gas."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("I smell gas")
        assert name == "emergency_gas"

    def test_alias_routing_nl_ik_ruik_gas(self, _patch_anora):
        """NL alias 'ik ruik gas' routes to emergency_gas."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("ik ruik gas")
        assert name == "emergency_gas"

    def test_alias_routing_fr_je_sens_du_gaz(self, _patch_anora):
        """FR alias 'je sens du gaz' routes to emergency_gas."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("je sens du gaz")
        assert name == "emergency_gas"

    def test_alias_routing_fr_fuite_deau(self, _patch_anora):
        """FR alias \"fuite d'eau\" routes to emergency_flood."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("fuite d'eau")
        assert name == "emergency_flood"


# ── Test: contact management skills (B2.3b) ────────────────────────────


class TestContactManagementSkills:
    """Test set / list / remove emergency contact skills."""

    def test_set_emergency_contact_parses_name_and_email(self, emergency_module):
        """Natural-language input with name + email is parsed correctly."""
        result = emergency_module.skill_set_emergency_contact(
            "my emergency contact is Peter, peter@example.com", speaker=None
        )
        assert result.success
        assert "Peter" in result.message
        assert "peter@example.com" in result.message

    def test_set_emergency_contact_simple_format(self, emergency_module):
        """Simple 'Name, email' format works."""
        result = emergency_module.skill_set_emergency_contact(
            "Marie, marie@test.be", speaker=None
        )
        assert result.success
        assert "Marie" in result.message

    def test_set_emergency_contact_rejects_missing_email(self, emergency_module):
        """Input without a valid email is rejected."""
        result = emergency_module.skill_set_emergency_contact(
            "just a name without email", speaker=None
        )
        assert not result.success
        assert "couldn't parse" in result.message.lower()

    def test_set_emergency_contact_rejects_empty_args(self, emergency_module):
        """Empty args are rejected."""
        result = emergency_module.skill_set_emergency_contact("", speaker=None)
        assert not result.success

    def test_set_emergency_contact_rejects_duplicate(self, emergency_module):
        """Adding a contact with same name twice is rejected."""
        emergency_module.skill_set_emergency_contact(
            "Pieter, pieter@example.com", speaker=None
        )
        result = emergency_module.skill_set_emergency_contact(
            "Pieter, pieter2@example.com", speaker=None
        )
        assert not result.success
        assert "already exists" in result.message.lower()

    def test_list_contacts_returns_formatted_list(self, emergency_module):
        """list_emergency_contacts returns a formatted list of contacts."""
        # The fixture pre-loads one contact (Jan, jan@example.com).
        result = emergency_module.skill_list_emergency_contacts("", speaker=None)
        assert result.success
        assert "Jan" in result.message
        assert "jan@example.com" in result.message

    def test_list_contacts_returns_error_when_no_contacts(self, emergency_module):
        """Returns error message when no contacts are configured."""
        # Clear all contacts.
        mgr = emergency_module._get_manager()
        mgr._contacts.clear()
        mgr._save_contacts()
        result = emergency_module.skill_list_emergency_contacts("", speaker=None)
        assert not result.success
        assert "no emergency contacts" in result.message.lower()

    def test_remove_contact_by_name(self, emergency_module):
        """Remove contact by name succeeds."""
        # Pre-loaded contact: Jan
        result = emergency_module.skill_remove_emergency_contact("Jan", speaker=None)
        assert result.success
        assert "Jan" in result.message

    def test_remove_contact_not_found(self, emergency_module):
        """Removing a non-existent contact returns error."""
        result = emergency_module.skill_remove_emergency_contact(
            "NonExistent", speaker=None
        )
        assert not result.success
        assert "not found" in result.message.lower()

    def test_remove_contact_empty_args(self, emergency_module):
        """Empty name is rejected."""
        result = emergency_module.skill_remove_emergency_contact("", speaker=None)
        assert not result.success

    def test_set_then_list_shows_new_contact(self, emergency_module):
        """After adding a contact, listing includes it."""
        emergency_module.skill_set_emergency_contact(
            "Sophie, sophie@mail.be", speaker=None
        )
        result = emergency_module.skill_list_emergency_contacts("", speaker=None)
        assert result.success
        assert "Sophie" in result.message
        assert "sophie@mail.be" in result.message

    def test_set_then_remove_then_list(self, emergency_module):
        """Add then remove means contact no longer appears in list."""
        emergency_module.skill_set_emergency_contact(
            "Luc, luc@mail.be", speaker=None
        )
        emergency_module.skill_remove_emergency_contact("Luc", speaker=None)
        result = emergency_module.skill_list_emergency_contacts("", speaker=None)
        # Should still have the fixture contact (Jan) but not Luc.
        assert "Luc" not in result.message


class TestContactManagementAliases:
    """Test contact management skill aliases in SKILLS list."""

    def test_set_contact_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "set emergency contact" in aliases

    def test_set_contact_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "noodcontact instellen" in aliases

    def test_set_contact_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "définir contact d'urgence" in aliases

    def test_list_contacts_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_emergency_contacts")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "list emergency contacts" in aliases

    def test_list_contacts_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_emergency_contacts")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "toon noodcontacten" in aliases

    def test_list_contacts_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_emergency_contacts")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "lister contacts d'urgence" in aliases

    def test_remove_contact_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "remove emergency contact" in aliases

    def test_remove_contact_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "noodcontact verwijderen" in aliases

    def test_remove_contact_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_emergency_contact")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "supprimer contact d'urgence" in aliases


class TestContactAutoDiscover:
    """Verify auto_discover_skills() finds contact management skills."""

    def test_auto_discover_finds_contact_skills(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert "set_emergency_contact" in registry.skills
        assert "list_emergency_contacts" in registry.skills
        assert "remove_emergency_contact" in registry.skills

    def test_auto_discover_contact_alias_routing(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("set emergency contact")
        assert name == "set_emergency_contact"

        name, _ = registry.resolve("toon noodcontacten")
        assert name == "list_emergency_contacts"

        name, _ = registry.resolve("supprimer contact d'urgence")
        assert name == "remove_emergency_contact"


# ── Test: panic management skills (B3.3) ────────────────────────────────


@pytest.fixture()
def panic_emergency_module(_patch_anora, tmp_path):
    """Import skills.emergency with a temporary panic config + EmergencyManager."""
    import json

    # Minimal protocols / contacts for the manager.
    protocols = {
        "protocols": [
            {"name": "medical", "severity": "high", "steps": [
                {"action": "voice_alert", "params": {"message": "Medical emergency."}},
            ]},
            {"name": "intruder", "severity": "high", "steps": [
                {"action": "log_event", "params": {"note": "intruder detected"}},
            ]},
        ]
    }
    contacts = {"contacts": []}

    proto_path = str(tmp_path / "emergency_protocols.json")
    contacts_path = str(tmp_path / "emergency_contacts.json")
    panic_path = str(tmp_path / "panic_config.json")
    with open(proto_path, "w", encoding="utf-8") as f:
        json.dump(protocols, f)
    with open(contacts_path, "w", encoding="utf-8") as f:
        json.dump(contacts, f)

    # Remove cached module so it re-imports with our stub.
    sys.modules.pop("skills.emergency", None)
    import skills.emergency as mod

    from anora_core.safety.emergency import EmergencyManager
    mgr = EmergencyManager(proto_path, contacts_path)
    mod._manager = mgr

    # Point the module-level panic config path to our temp file.
    mod._PANIC_CONFIG_PATH = panic_path
    return mod


class TestPanicManagementSkills:
    """Test set / list / remove panic word skills."""

    def test_set_panic_word_persists_to_config(self, panic_emergency_module, tmp_path):
        """Setting a panic word persists it to the config file."""
        result = panic_emergency_module.skill_set_panic_word(
            "set panic word 'help help help' to trigger medical", speaker=None
        )
        assert result.success
        assert "help help help" in result.message
        assert "medical" in result.message

        # Verify it was actually written to the config.
        import json
        cfg_path = panic_emergency_module._PANIC_CONFIG_PATH
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        assert "help help help" in cfg["words"]
        assert cfg["words"]["help help help"] == "medical"

    def test_set_panic_word_dutch_format(self, panic_emergency_module):
        """Dutch format for setting a panic word."""
        result = panic_emergency_module.skill_set_panic_word(
            "stel paniekwoord in 'noodgeval nu' voor intruder", speaker=None
        )
        assert result.success
        assert "noodgeval nu" in result.message

    def test_set_panic_word_french_format(self, panic_emergency_module):
        """French format for setting a panic word."""
        result = panic_emergency_module.skill_set_panic_word(
            "définir mot de panique 'alerte maximale' pour medical", speaker=None
        )
        assert result.success
        assert "alerte maximale" in result.message

    def test_set_panic_word_rejects_unparseable_input(self, panic_emergency_module):
        """Unparseable input is rejected."""
        result = panic_emergency_module.skill_set_panic_word(
            "just some random text", speaker=None
        )
        assert not result.success
        assert "couldn't parse" in result.message.lower()

    def test_set_panic_word_rejects_empty_args(self, panic_emergency_module):
        """Empty args are rejected."""
        result = panic_emergency_module.skill_set_panic_word("", speaker=None)
        assert not result.success

    def test_list_panic_words_shows_all_configured(self, panic_emergency_module):
        """Listing shows all configured panic words."""
        # Set two words first.
        panic_emergency_module.skill_set_panic_word(
            "set panic word 'alpha alert' to trigger intruder", speaker=None
        )
        panic_emergency_module.skill_set_panic_word(
            "set panic word 'bravo alert' to trigger medical", speaker=None
        )
        result = panic_emergency_module.skill_list_panic_words("", speaker=None)
        assert result.success
        assert "alpha alert" in result.message
        assert "bravo alert" in result.message
        assert "intruder" in result.message
        assert "medical" in result.message

    def test_list_panic_words_empty_config(self, panic_emergency_module):
        """Listing with no panic words returns an informative message."""
        import json
        # Write an empty config.
        with open(panic_emergency_module._PANIC_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"words": {}}, f)
        result = panic_emergency_module.skill_list_panic_words("", speaker=None)
        assert not result.success
        assert "no panic words" in result.message.lower()

    def test_remove_panic_word_deletes_word(self, panic_emergency_module, tmp_path):
        """Removing a panic word deletes it from the config."""
        import json
        # Set a word first.
        panic_emergency_module.skill_set_panic_word(
            "set panic word 'delete me' to trigger medical", speaker=None
        )
        # Verify it exists.
        cfg_path = panic_emergency_module._PANIC_CONFIG_PATH
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        assert "delete me" in cfg["words"]

        # Remove it.
        result = panic_emergency_module.skill_remove_panic_word("delete me", speaker=None)
        assert result.success
        assert "delete me" in result.message

        # Verify it's gone.
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        assert "delete me" not in cfg["words"]

    def test_remove_panic_word_not_found(self, panic_emergency_module):
        """Removing a non-existent word returns an error."""
        result = panic_emergency_module.skill_remove_panic_word("nonexistent", speaker=None)
        assert not result.success
        assert "not found" in result.message.lower()

    def test_remove_panic_word_empty_args(self, panic_emergency_module):
        """Empty args are rejected."""
        result = panic_emergency_module.skill_remove_panic_word("", speaker=None)
        assert not result.success

    def test_set_then_list_then_remove_roundtrip(self, panic_emergency_module):
        """Full roundtrip: set → list → remove → list again."""
        panic_emergency_module.skill_set_panic_word(
            "set panic word 'round trip' to trigger medical", speaker=None
        )
        result = panic_emergency_module.skill_list_panic_words("", speaker=None)
        assert result.success
        assert "round trip" in result.message

        panic_emergency_module.skill_remove_panic_word("round trip", speaker=None)
        result = panic_emergency_module.skill_list_panic_words("", speaker=None)
        # After removing the only word, list should be empty.
        assert not result.success or "round trip" not in result.message


class TestPanicManagementAliases:
    """Test panic management skill aliases in SKILLS list."""

    def test_set_panic_word_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "set panic word" in aliases

    def test_set_panic_word_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "stel paniekwoord in" in aliases

    def test_set_panic_word_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "set_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "définir mot de panique" in aliases

    def test_list_panic_words_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_panic_words")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "list panic words" in aliases

    def test_list_panic_words_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_panic_words")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "toon paniekwoorden" in aliases

    def test_list_panic_words_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "list_panic_words")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "lister mots de panique" in aliases

    def test_remove_panic_word_aliases_en(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "remove panic word" in aliases

    def test_remove_panic_word_aliases_nl(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "paniekwoord verwijderen" in aliases

    def test_remove_panic_word_aliases_fr(self, emergency_module):
        skill = next(s for s in emergency_module.SKILLS if s["name"] == "remove_panic_word")
        aliases = [a.lower() for a in skill["aliases"]]
        assert "supprimer mot de panique" in aliases


class TestPanicAutoDiscover:
    """Verify auto_discover_skills() finds panic management skills."""

    def test_auto_discover_finds_panic_skills(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert "set_panic_word" in registry.skills
        assert "list_panic_words" in registry.skills
        assert "remove_panic_word" in registry.skills

    def test_auto_discover_panic_alias_routing(self, _patch_anora):
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        sys.modules.pop("skills.emergency", None)

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("set panic word")
        assert name == "set_panic_word"

        name, _ = registry.resolve("toon paniekwoorden")
        assert name == "list_panic_words"

        name, _ = registry.resolve("supprimer mot de panique")
        assert name == "remove_panic_word"
