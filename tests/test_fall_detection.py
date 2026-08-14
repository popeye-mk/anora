"""Tests for anora_core/care/fall_detection.py — fall detection & help handler.

Covers C3.1:
    • test EN trigger phrase activates
    • test NL trigger phrase activates
    • test FR trigger phrase activates
    • test speak_cb called twice (start + end)
    • test alert_cb called with user info
    • test smart_home_cb called
    • test audit logged
    • test non-trigger phrase returns triggered=False
    • test partial match does NOT trigger ("I fell asleep")
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, call

import pytest

from anora_core.care.fall_detection import (
    ALL_HELP_PHRASES,
    FALL_TRIGGER_PHRASES,
    HelpResponse,
    handle_help_request,
    is_help_trigger,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def speak_cb():
    return MagicMock()


@pytest.fixture()
def alert_cb():
    return MagicMock()


@pytest.fixture()
def smart_home_cb():
    return MagicMock()


@pytest.fixture()
def audit_cb():
    return MagicMock()


NOW = datetime(2026, 4, 8, 10, 30, 0)


# ---------------------------------------------------------------------------
# C3.1: Trigger phrase tests
# ---------------------------------------------------------------------------


class TestENTriggerPhrase:
    """English trigger phrases activate the help handler."""

    @pytest.mark.parametrize("phrase", [
        "I fell",
        "I fell down",
        "I've fallen",
        "I have fallen",
        "I can't get up",
        "I cannot get up",
    ])
    def test_en_trigger_activates(self, phrase, speak_cb, alert_cb, smart_home_cb, audit_cb):
        result = handle_help_request(
            user="oma", utterance=phrase,
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert result.steps_executed == 5
        assert result.user == "oma"


class TestNLTriggerPhrase:
    """Dutch trigger phrases activate the help handler."""

    @pytest.mark.parametrize("phrase", [
        "ik ben gevallen",
        "ik kan niet opstaan",
        "ik kan niet overeind komen",
    ])
    def test_nl_trigger_activates(self, phrase, speak_cb, alert_cb, smart_home_cb, audit_cb):
        result = handle_help_request(
            user="oma", utterance=phrase,
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert result.steps_executed == 5


class TestFRTriggerPhrase:
    """French trigger phrases activate the help handler."""

    @pytest.mark.parametrize("phrase", [
        "je suis tombé",
        "je suis tombée",
        "je ne peux pas me lever",
    ])
    def test_fr_trigger_activates(self, phrase, speak_cb, alert_cb, smart_home_cb, audit_cb):
        result = handle_help_request(
            user="oma", utterance=phrase,
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert result.steps_executed == 5


# ---------------------------------------------------------------------------
# C3.1: Callback tests
# ---------------------------------------------------------------------------


class TestSpeakCbCalledTwice:
    """speak_cb is called twice: reassurance (step 1) + follow-up (step 4)."""

    def test_speak_cb_called_twice(self, speak_cb, alert_cb, smart_home_cb, audit_cb):
        handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert speak_cb.call_count == 2

        # First call: reassurance
        first_msg = speak_cb.call_args_list[0][0][0]
        assert "hear you" in first_msg.lower() or "hurt" in first_msg.lower()

        # Second call: follow-up
        second_msg = speak_cb.call_args_list[1][0][0]
        assert "help" in second_msg.lower() or "112" in second_msg.lower()


class TestAlertCbCalledWithUserInfo:
    """alert_cb is called with user info, utterance, and timestamp."""

    def test_alert_cb_called_with_user_info(self, speak_cb, alert_cb, smart_home_cb, audit_cb):
        handle_help_request(
            user="oma", utterance="I fell down",
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert alert_cb.call_count == 1

        event = alert_cb.call_args[0][0]
        assert event["user"] == "oma"
        assert event["utterance"] == "I fell down"
        assert event["type"] == "fall_help_request"
        assert "timestamp" in event


class TestSmartHomeCbCalled:
    """smart_home_cb is called for lights and door unlock."""

    def test_smart_home_cb_called(self, speak_cb, alert_cb, smart_home_cb, audit_cb):
        handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert smart_home_cb.call_count == 2
        actions = [c[0][0] for c in smart_home_cb.call_args_list]
        assert "lights_on" in actions
        assert "unlock_front_door" in actions


class TestAuditLogged:
    """audit_cb is called with the help request event."""

    def test_audit_logged(self, speak_cb, alert_cb, smart_home_cb, audit_cb):
        result = handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert audit_cb.call_count == 1
        assert result.audit_logged is True

        event = audit_cb.call_args[0][0]
        assert event["type"] == "fall_help_request_handled"
        assert event["user"] == "oma"


# ---------------------------------------------------------------------------
# C3.1: Non-trigger and false-positive tests
# ---------------------------------------------------------------------------


class TestNonTriggerPhrase:
    """Non-trigger phrases return triggered=False."""

    @pytest.mark.parametrize("phrase", [
        "what's the weather",
        "tell me a joke",
        "set a timer",
        "how are you",
        "good morning",
    ])
    def test_non_trigger_returns_false(self, phrase):
        result = handle_help_request(
            user="oma", utterance=phrase,
            now=NOW,
        )
        assert result.triggered is False
        assert result.steps_executed == 0


class TestPartialMatchDoesNotTrigger:
    """Partial matches like 'I fell asleep' do NOT trigger."""

    @pytest.mark.parametrize("phrase", [
        "I fell asleep",
        "I fell in love",
        "I fell for that trick",
    ])
    def test_partial_match_excluded(self, phrase):
        result = handle_help_request(
            user="oma", utterance=phrase,
            now=NOW,
        )
        assert result.triggered is False


# ---------------------------------------------------------------------------
# is_help_trigger unit tests
# ---------------------------------------------------------------------------


class TestIsHelpTrigger:
    """Unit tests for the is_help_trigger function."""

    def test_true_for_fall_phrase(self):
        assert is_help_trigger("I fell") is True

    def test_true_for_dutch_phrase(self):
        assert is_help_trigger("ik ben gevallen") is True

    def test_true_for_french_phrase(self):
        assert is_help_trigger("je suis tombé") is True

    def test_false_for_normal_text(self):
        assert is_help_trigger("what time is it") is False

    def test_false_for_empty(self):
        assert is_help_trigger("") is False

    def test_false_for_fell_asleep(self):
        assert is_help_trigger("I fell asleep on the couch") is False

    def test_true_case_insensitive(self):
        assert is_help_trigger("I FELL DOWN") is True

    def test_true_embedded_in_sentence(self):
        assert is_help_trigger("please help, I fell and I can't get up") is True


# ---------------------------------------------------------------------------
# Callback error handling
# ---------------------------------------------------------------------------


class TestCallbackErrorHandling:
    """Errors in callbacks are caught and logged, not propagated."""

    def test_speak_cb_error_does_not_crash(self, alert_cb, smart_home_cb, audit_cb):
        bad_speak = MagicMock(side_effect=RuntimeError("TTS failed"))
        result = handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=bad_speak, alert_cb=alert_cb,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert len(result.errors) > 0

    def test_alert_cb_error_does_not_crash(self, speak_cb, smart_home_cb, audit_cb):
        bad_alert = MagicMock(side_effect=RuntimeError("Email failed"))
        result = handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=speak_cb, alert_cb=bad_alert,
            smart_home_cb=smart_home_cb, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert len(result.errors) > 0

    def test_smart_home_cb_error_does_not_crash(self, speak_cb, alert_cb, audit_cb):
        bad_sh = MagicMock(side_effect=RuntimeError("HA offline"))
        result = handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=speak_cb, alert_cb=alert_cb,
            smart_home_cb=bad_sh, audit_cb=audit_cb,
            now=NOW,
        )
        assert result.triggered is True
        assert len(result.errors) > 0


# ---------------------------------------------------------------------------
# No-callback mode (all None)
# ---------------------------------------------------------------------------


class TestNoCallbacks:
    """Handler works even when all callbacks are None."""

    def test_no_callbacks_still_triggers(self):
        result = handle_help_request(
            user="oma", utterance="I fell",
            speak_cb=None, alert_cb=None,
            smart_home_cb=None, audit_cb=None,
            now=NOW,
        )
        assert result.triggered is True
        assert result.steps_executed == 5
        assert result.audit_logged is True
