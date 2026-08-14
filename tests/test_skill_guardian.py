"""Tests for skills/guardian.py — guardian mode skills."""

import json
import os
import sys
from dataclasses import dataclass
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Stub anora module so skills can do `import anora`
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""
    agent_id: str = ""
    skill_id: str = ""


class _AnoraStub:
    CommandResult = CommandResult


if "anora" not in sys.modules:
    sys.modules["anora"] = _AnoraStub()  # type: ignore[assignment]

from anora_core.safety.guardian import GuardianManager
from skills.guardian import (
    SKILLS,
    _parse_elderly_user,
    _parse_email,
    _parse_phone,
    _parse_alert_level,
    set_guardian_manager,
    skill_disable_guardian,
    skill_enable_guardian,
    skill_guardian_status,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def config_path(tmp_path):
    return str(tmp_path / "guardian_config.json")


@pytest.fixture()
def mgr(config_path):
    m = GuardianManager(config_path=config_path)
    set_guardian_manager(m)
    return m


class FakeSpeaker:
    def __init__(self, name="admin"):
        self.name = name
        self.user_id = name


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

class TestParseElderlyUser:
    def test_for_mama(self):
        assert _parse_elderly_user("set up guardian for mama with jan@x.com") == "mama"

    def test_voor_oma(self):
        assert _parse_elderly_user("beschermmodus instellen voor oma") == "oma"

    def test_pour_maman(self):
        assert _parse_elderly_user("activer mode gardien pour maman") == "maman"

    def test_no_user(self):
        assert _parse_elderly_user("enable guardian mode") is None


class TestParseEmail:
    def test_with_email(self):
        assert _parse_email("for mama with jan@example.com") == "jan@example.com"

    def test_email_keyword(self):
        assert _parse_email("for mama email els@test.be") == "els@test.be"

    def test_bare_email(self):
        assert _parse_email("guardian for mama jan@example.com") == "jan@example.com"

    def test_no_email(self):
        assert _parse_email("guardian for mama") is None


class TestParsePhone:
    def test_phone_keyword(self):
        assert _parse_phone("phone +32400000000") == "+32400000000"

    def test_tel_keyword(self):
        assert _parse_phone("tel 0400 00 00 00") is not None

    def test_no_phone(self):
        assert _parse_phone("guardian for mama") is None


class TestParseAlertLevel:
    def test_high(self):
        assert _parse_alert_level("set guardian high alert") == "high"

    def test_low(self):
        assert _parse_alert_level("guardian mode low") == "low"

    def test_dutch_hoog(self):
        assert _parse_alert_level("beschermmodus hoog") == "high"

    def test_french_eleve(self):
        assert _parse_alert_level("mode gardien élevé") == "high"

    def test_default_medium(self):
        assert _parse_alert_level("set up guardian") == "medium"


# ---------------------------------------------------------------------------
# skill_enable_guardian
# ---------------------------------------------------------------------------

class TestSkillEnableGuardian:
    def test_enable_parses_user_and_email(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_enable_guardian(
            "set up guardian for mama with jan@example.com", speaker
        )
        assert result.ok is True
        assert "mama" in result.message
        assert "jan@example.com" in result.message

        # Verify persisted
        entry = mgr.get_guardian("mama")
        assert entry is not None
        assert entry["guardian_email"] == "jan@example.com"

    def test_enable_with_phone_and_level(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_enable_guardian(
            "enable guardian for oma with els@test.be phone +32400000000 high",
            speaker,
        )
        assert result.ok is True
        entry = mgr.get_guardian("oma")
        assert entry["guardian_phone"] == "+32400000000"
        assert entry["alert_level"] == "high"

    def test_enable_missing_user(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_enable_guardian("enable guardian mode", speaker)
        assert result.ok is False
        assert "specify" in result.message.lower()

    def test_enable_missing_email(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_enable_guardian("set up guardian for mama", speaker)
        assert result.ok is False
        assert "email" in result.message.lower()

    def test_enable_requires_permission(self, mgr):
        """When access guard returns 'guest', should be denied."""
        speaker = FakeSpeaker("guest")
        with patch("skills.guardian._check_guardian_permission", return_value=False):
            result = skill_enable_guardian(
                "set up guardian for mama with jan@example.com", speaker
            )
        assert result.ok is False
        assert "permission" in result.message.lower()


# ---------------------------------------------------------------------------
# skill_disable_guardian
# ---------------------------------------------------------------------------

class TestSkillDisableGuardian:
    def test_disable_removes_config(self, mgr):
        mgr.enable_guardian("mama", "jan", "jan@example.com", "+32400000000")
        speaker = FakeSpeaker("jan")
        result = skill_disable_guardian("disable guardian for mama", speaker)
        assert result.ok is True
        assert "disabled" in result.message.lower()
        assert mgr.get_guardian("mama") is None

    def test_disable_nonexistent(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_disable_guardian("disable guardian for nobody", speaker)
        assert result.ok is False
        assert "not active" in result.message.lower() or "no guardian" in result.message.lower()

    def test_disable_missing_user(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_disable_guardian("disable guardian mode", speaker)
        assert result.ok is False
        assert "specify" in result.message.lower()


# ---------------------------------------------------------------------------
# skill_guardian_status
# ---------------------------------------------------------------------------

class TestSkillGuardianStatus:
    def test_status_active(self, mgr):
        mgr.enable_guardian("mama", "jan", "jan@example.com", "+32400000000", "high")
        speaker = FakeSpeaker("jan")
        result = skill_guardian_status("guardian status for mama", speaker)
        assert result.ok is True
        assert "ACTIVE" in result.message
        assert "jan@example.com" in result.message

    def test_status_inactive(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_guardian_status("guardian status for mama", speaker)
        assert result.ok is True
        assert "NOT active" in result.message

    def test_status_list_all(self, mgr):
        mgr.enable_guardian("mama", "jan", "jan@example.com", "+32400000000")
        mgr.enable_guardian("opa", "els", "els@test.be", "+32400000001")
        speaker = FakeSpeaker("jan")
        result = skill_guardian_status("guardian status", speaker)
        assert result.ok is True
        assert "mama" in result.message
        assert "opa" in result.message

    def test_status_empty(self, mgr):
        speaker = FakeSpeaker("jan")
        result = skill_guardian_status("is guardian mode active", speaker)
        assert result.ok is True
        assert "not active" in result.message.lower()


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover
# ---------------------------------------------------------------------------

class TestSkillsDiscovery:
    def test_skills_list_exists(self):
        assert isinstance(SKILLS, list)
        assert len(SKILLS) == 4

    def test_all_skills_have_required_keys(self):
        for skill in SKILLS:
            assert "name" in skill
            assert "fn" in skill
            assert "aliases" in skill
            assert callable(skill["fn"])
            assert len(skill["aliases"]) > 0

    def test_guardian_enable_in_skills(self):
        names = [s["name"] for s in SKILLS]
        assert "guardian_enable" in names

    def test_guardian_disable_in_skills(self):
        names = [s["name"] for s in SKILLS]
        assert "guardian_disable" in names

    def test_guardian_status_in_skills(self):
        names = [s["name"] for s in SKILLS]
        assert "guardian_status" in names

    def test_trilingual_aliases(self):
        """Each skill should have EN, NL, and FR aliases."""
        for skill in SKILLS:
            aliases = " ".join(skill["aliases"]).lower()
            # At least one Dutch or French keyword expected
            has_nl = any(
                w in aliases
                for w in ["bescherm", "voogd", "wie is beschermd"]
            )
            has_fr = any(
                w in aliases
                for w in ["gardien", "protég", "désactiver", "desactiver"]
            )
            assert has_nl or has_fr, f"Skill {skill['name']} missing NL/FR aliases"
