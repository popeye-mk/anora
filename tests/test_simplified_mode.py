"""Tests for C1.3 — Simplified voice mode for elderly users.

Covers:
- TTS speech rate adjusted (rate_adjust = -30%)
- TTS volume increased (volume_adjust = +20%)
- "what?" / "huh?" / "wat?" / "quoi?" repeats last response
- Limited skill set enforced in simplified mode
- Normal (non-simplified) user is unaffected
- Vocabulary simplification (jargon → plain language)
- UserRecord.simplified_mode field persistence
"""

import pytest

from anora_core.voice.simplified_mode import (
    ALLOWED_SKILLS,
    RATE_ADJUST,
    VOLUME_ADJUST,
    apply_tts_params,
    get_allowed_skill_names,
    is_repeat_request,
    is_skill_allowed,
    simplify_text,
)
from anora_core.skill_registry import SkillRegistry


# ── TTS parameter adjustment ─────────────────────────────────────────────


class TestTTSParams:
    """Test that TTS rate and volume are adjusted correctly."""

    def test_speech_rate_reduced_30_percent(self):
        """Rate should be reduced by 30% when simplified mode is active."""
        result = apply_tts_params(1.0, 100.0, simplified=True)
        expected_rate = 1.0 * (1.0 + RATE_ADJUST)  # 0.70
        assert result["rate"] == pytest.approx(expected_rate, abs=0.01)

    def test_volume_increased_20_percent(self):
        """Volume should be increased by 20% when simplified mode is active."""
        result = apply_tts_params(1.0, 100.0, simplified=True)
        expected_volume = 100.0 * (1.0 + VOLUME_ADJUST)  # 120.0
        assert result["volume"] == pytest.approx(expected_volume, abs=0.01)

    def test_normal_user_rate_unchanged(self):
        """Rate should be unchanged when simplified mode is off."""
        result = apply_tts_params(1.0, 100.0, simplified=False)
        assert result["rate"] == 1.0

    def test_normal_user_volume_unchanged(self):
        """Volume should be unchanged when simplified mode is off."""
        result = apply_tts_params(1.0, 100.0, simplified=False)
        assert result["volume"] == 100.0

    def test_piper_speed_adjusted(self):
        """Piper speed (e.g. 0.9) should also be reduced by 30%."""
        result = apply_tts_params(0.9, 100.0, simplified=True)
        expected_rate = 0.9 * (1.0 + RATE_ADJUST)  # 0.63
        assert result["rate"] == pytest.approx(expected_rate, abs=0.01)

    def test_rate_adjust_is_negative_30(self):
        """RATE_ADJUST constant should be -0.30."""
        assert RATE_ADJUST == pytest.approx(-0.30)

    def test_volume_adjust_is_positive_20(self):
        """VOLUME_ADJUST constant should be +0.20."""
        assert VOLUME_ADJUST == pytest.approx(0.20)


# ── Repeat-last-response detection ───────────────────────────────────────


class TestRepeatRequest:
    """Test that 'what?', 'huh?', 'wat?', 'quoi?' trigger repeat."""

    @pytest.mark.parametrize("phrase", [
        "what?",
        "What?",
        "WHAT?",
        "what",
        "huh?",
        "huh",
        "Huh?",
        "wat?",
        "wat",
        "Wat?",
        "quoi?",
        "quoi",
        "Quoi?",
        "pardon?",
        "pardon",
    ])
    def test_repeat_triggers(self, phrase):
        """Each phrase should be recognised as a repeat request."""
        assert is_repeat_request(phrase) is True

    @pytest.mark.parametrize("phrase", [
        "what time is it",
        "what's the weather",
        "huh that's interesting",
        "tell me a joke",
        "help me",
        "",
        "hello",
        "set a timer",
    ])
    def test_non_repeat_phrases(self, phrase):
        """Normal phrases should NOT be repeat requests."""
        assert is_repeat_request(phrase) is False

    def test_repeat_with_whitespace(self):
        """Repeat triggers with leading/trailing whitespace should match."""
        assert is_repeat_request("  what?  ") is True
        assert is_repeat_request("\thuh?\n") is True


# ── Repeat via SkillRegistry ─────────────────────────────────────────────


class TestRegistryRepeat:
    """Test that the SkillRegistry returns __repeat__ for repeat triggers."""

    def _make_registry(self):
        reg = SkillRegistry()
        reg.register("joke", lambda a, s: None, ["tell me a joke"])
        reg.register("weather", lambda a, s: None, ["what's the weather"])
        reg.register("time", lambda a, s: None, ["what time is it"])
        reg.register("help", lambda a, s: None, ["help me"])
        return reg

    def test_what_repeats_last_response(self):
        """'what?' in simplified mode should return __repeat__ with last response."""
        reg = self._make_registry()
        reg.set_last_response("The weather is sunny today.")
        skill, args = reg.resolve("what?", simplified_mode=True)
        assert skill == "__repeat__"
        assert args == "The weather is sunny today."

    def test_huh_repeats_last_response(self):
        """'huh?' in simplified mode should return __repeat__."""
        reg = self._make_registry()
        reg.set_last_response("It is 3 PM.")
        skill, args = reg.resolve("huh?", simplified_mode=True)
        assert skill == "__repeat__"
        assert args == "It is 3 PM."

    def test_wat_repeats_last_response(self):
        """'wat?' (Dutch) in simplified mode should return __repeat__."""
        reg = self._make_registry()
        reg.set_last_response("Het is mooi weer.")
        skill, args = reg.resolve("wat?", simplified_mode=True)
        assert skill == "__repeat__"
        assert args == "Het is mooi weer."

    def test_quoi_repeats_last_response(self):
        """'quoi?' (French) in simplified mode should return __repeat__."""
        reg = self._make_registry()
        reg.set_last_response("Il fait beau.")
        skill, args = reg.resolve("quoi?", simplified_mode=True)
        assert skill == "__repeat__"
        assert args == "Il fait beau."

    def test_what_does_not_repeat_when_not_simplified(self):
        """'what?' should NOT trigger repeat when simplified mode is off."""
        reg = self._make_registry()
        reg.set_last_response("Some previous response.")
        skill, args = reg.resolve("what?", simplified_mode=False)
        # Should not be __repeat__; it's just unrecognised input
        assert skill != "__repeat__"

    def test_last_response_stored_correctly(self):
        """set_last_response / get_last_response round-trip."""
        reg = self._make_registry()
        reg.set_last_response("Hello there!")
        assert reg.get_last_response() == "Hello there!"


# ── Limited skill set enforcement ─────────────────────────────────────────


class TestLimitedSkills:
    """Test that only allowed skills pass in simplified mode."""

    def test_allowed_skills_include_required(self):
        """The allowed set must include the 7 required skills."""
        required = {"help", "weather", "time", "timer", "joke"}
        assert required.issubset(ALLOWED_SKILLS)
        # check-in variants
        assert "checkin" in ALLOWED_SKILLS or "check-in" in ALLOWED_SKILLS or "check in" in ALLOWED_SKILLS

    @pytest.mark.parametrize("skill", [
        "help", "weather", "time", "timer", "joke", "checkin",
        "check-in", "check in", "medication",
    ])
    def test_allowed_skill_passes(self, skill):
        """Each allowed skill should be permitted in simplified mode."""
        assert is_skill_allowed(skill, simplified=True) is True

    @pytest.mark.parametrize("skill", [
        "network scan", "clipboard", "file search", "smart home",
        "system diagnostics", "web search", "notes", "macro_run",
        "create user", "delete user", "permissions",
    ])
    def test_disallowed_skill_blocked(self, skill):
        """Non-allowed skills should be blocked in simplified mode."""
        assert is_skill_allowed(skill, simplified=True) is False

    def test_all_skills_allowed_when_not_simplified(self):
        """Every skill should be allowed when simplified mode is off."""
        assert is_skill_allowed("network scan", simplified=False) is True
        assert is_skill_allowed("clipboard", simplified=False) is True
        assert is_skill_allowed("anything", simplified=False) is True

    def test_get_allowed_returns_none_when_not_simplified(self):
        """get_allowed_skill_names should return None (unrestricted)."""
        assert get_allowed_skill_names(simplified=False) is None

    def test_get_allowed_returns_set_when_simplified(self):
        """get_allowed_skill_names should return a set of allowed names."""
        result = get_allowed_skill_names(simplified=True)
        assert isinstance(result, set)
        assert "joke" in result
        assert "weather" in result


class TestRegistrySkillFiltering:
    """Test that SkillRegistry.resolve blocks disallowed skills."""

    def _make_registry(self):
        reg = SkillRegistry()
        reg.register("joke", lambda a, s: None, ["tell me a joke"])
        reg.register("weather", lambda a, s: None, ["what's the weather"])
        reg.register("time", lambda a, s: None, ["what time is it"])
        reg.register("help", lambda a, s: None, ["help me"])
        reg.register("timer", lambda a, s: None, ["set a timer"])
        reg.register("clipboard", lambda a, s: None, ["copy to clipboard"])
        reg.register("network scan", lambda a, s: None, ["scan network"])
        reg.register("notes", lambda a, s: None, ["take a note"])
        return reg

    def test_allowed_skill_resolves_in_simplified(self):
        """Allowed skills should resolve normally in simplified mode."""
        reg = self._make_registry()
        skill, _ = reg.resolve("tell me a joke", simplified_mode=True)
        assert skill == "joke"

    def test_weather_resolves_in_simplified(self):
        """Weather should resolve in simplified mode."""
        reg = self._make_registry()
        skill, _ = reg.resolve("weather", simplified_mode=True)
        assert skill == "weather"

    def test_disallowed_skill_blocked_in_simplified(self):
        """Disallowed skills should return None in simplified mode."""
        reg = self._make_registry()
        skill, _ = reg.resolve("clipboard", simplified_mode=True)
        assert skill is None

    def test_notes_blocked_in_simplified(self):
        """Notes skill should be blocked in simplified mode."""
        reg = self._make_registry()
        skill, _ = reg.resolve("take a note", simplified_mode=True)
        assert skill is None

    def test_disallowed_skill_resolves_normally(self):
        """Disallowed skills should resolve when simplified mode is off."""
        reg = self._make_registry()
        skill, _ = reg.resolve("clipboard", simplified_mode=False)
        assert skill == "clipboard"

    def test_notes_resolves_normally(self):
        """Notes should resolve when simplified mode is off."""
        reg = self._make_registry()
        skill, _ = reg.resolve("take a note", simplified_mode=False)
        assert skill == "notes"


# ── Normal user unaffected ────────────────────────────────────────────────


class TestNormalUserUnaffected:
    """Verify that a non-simplified user sees no changes."""

    def test_tts_params_unchanged(self):
        """TTS params should be identity when simplified=False."""
        result = apply_tts_params(1.0, 100.0, simplified=False)
        assert result == {"rate": 1.0, "volume": 100.0}

    def test_all_skills_allowed(self):
        """Every skill name should pass when simplified=False."""
        for name in ["clipboard", "network scan", "notes", "joke", "weather"]:
            assert is_skill_allowed(name, simplified=False) is True

    def test_repeat_not_triggered(self):
        """'what?' should not trigger repeat in normal mode registry."""
        reg = SkillRegistry()
        reg.register("help", lambda a, s: None, ["help me"])
        reg.set_last_response("Previous response.")
        skill, _ = reg.resolve("what?", simplified_mode=False)
        assert skill != "__repeat__"

    def test_text_not_simplified(self):
        """Text should pass through unchanged when simplified=False."""
        text = "Please authenticate your credentials for the endpoint."
        assert simplify_text(text, simplified=False) == text


# ── Vocabulary simplification ─────────────────────────────────────────────


class TestVocabularySimplification:
    """Test jargon replacement in simplified mode."""

    def test_authenticate_replaced(self):
        result = simplify_text("Please authenticate first.", simplified=True)
        assert "log in" in result
        assert "authenticate" not in result.lower()

    def test_configuration_replaced(self):
        result = simplify_text("Check the configuration.", simplified=True)
        assert "settings" in result
        assert "configuration" not in result.lower()

    def test_reboot_replaced(self):
        result = simplify_text("You need to reboot the device.", simplified=True)
        assert "restart" in result
        assert "reboot" not in result.lower()

    def test_capitalisation_preserved(self):
        result = simplify_text("Reboot the server.", simplified=True)
        assert result.startswith("Restart")

    def test_empty_text_unchanged(self):
        assert simplify_text("", simplified=True) == ""

    def test_no_jargon_unchanged(self):
        text = "Hello, how are you today?"
        assert simplify_text(text, simplified=True) == text

    def test_multiple_replacements(self):
        text = "Synchronize the database and reboot the server."
        result = simplify_text(text, simplified=True)
        assert "update" in result.lower()
        assert "stored information" in result.lower()
        assert "restart" in result.lower()
        assert "computer" in result.lower()


# ── UserRecord field ──────────────────────────────────────────────────────


class TestUserRecordSimplifiedMode:
    """Test that simplified_mode field exists and defaults correctly."""

    def test_default_is_false(self):
        from anora_core.users.user_manager import UserRecord
        rec = UserRecord(user_id="test_user")
        assert rec.simplified_mode is False

    def test_can_set_to_true(self):
        from anora_core.users.user_manager import UserRecord
        rec = UserRecord(user_id="elderly_user", simplified_mode=True)
        assert rec.simplified_mode is True

    def test_field_in_dataclass_fields(self):
        from anora_core.users.user_manager import UserRecord
        field_names = {f.name for f in UserRecord.__dataclass_fields__.values()}
        assert "simplified_mode" in field_names

    def test_serialization_round_trip(self):
        """simplified_mode should survive JSON serialization."""
        from dataclasses import asdict
        from anora_core.users.user_manager import UserRecord
        rec = UserRecord(user_id="elder", simplified_mode=True)
        data = asdict(rec)
        assert data["simplified_mode"] is True
        restored = UserRecord(**{k: v for k, v in data.items()
                                  if k in {f.name for f in UserRecord.__dataclass_fields__.values()}})
        assert restored.simplified_mode is True


# ── UserManager update_user integration ───────────────────────────────────


class TestUserManagerSimplifiedMode:
    """Test that UserManager.update_user supports simplified_mode toggle."""

    def test_update_user_sets_simplified_mode(self, tmp_path):
        from anora_core.users.user_manager import UserManager
        mgr = UserManager(users_dir=str(tmp_path / "users"))
        # Default user exists after bootstrap
        rec = mgr.get("default")
        assert rec is not None
        assert rec.simplified_mode is False

        updated = mgr.update_user("default", simplified_mode=True)
        assert updated is not None
        assert updated.simplified_mode is True

        # Verify persistence: reload from disk
        mgr2 = UserManager(users_dir=str(tmp_path / "users"))
        reloaded = mgr2.get("default")
        assert reloaded is not None
        assert reloaded.simplified_mode is True

    def test_update_user_simplified_mode_false(self, tmp_path):
        from anora_core.users.user_manager import UserManager
        mgr = UserManager(users_dir=str(tmp_path / "users"))
        mgr.update_user("default", simplified_mode=True)
        mgr.update_user("default", simplified_mode=False)
        rec = mgr.get("default")
        assert rec is not None
        assert rec.simplified_mode is False
