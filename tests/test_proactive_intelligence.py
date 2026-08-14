"""Tests for Step 4.2 — Proactive intelligence hardening.

Covers:
- Deduplication: alert fires once, not twice within cooldown (3 tests)
- Mode filtering: essential user does not receive full-mode alerts (3 tests)
- Trilingual output: correct language for each locale (2 tests)
- Quiet hours: no alert during configured quiet window (2 tests)
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from anora_core.runtime.proactive import (
    DEFAULT_COOLDOWNS,
    ESSENTIAL_ALERT_TYPES,
    PROACTIVE_TEMPLATES,
    build_trilingual_greeting,
    get_template,
    is_allowed_for_user_mode,
    is_duplicate_alert,
    is_quiet_hours,
    load_proactive_state,
    record_alert_sent,
    save_proactive_state,
    should_deliver_alert,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tmp_state_file():
    """Create a temporary proactive state file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"last_sent": {}}, fh)
    return path


class _PatchStatePath:
    """Context manager that patches _state_path to use a temp file."""

    def __init__(self):
        self.path = _tmp_state_file()

    def __enter__(self):
        self._patcher = patch(
            "anora_core.runtime.proactive._state_path",
            return_value=self.path,
        )
        self._patcher.start()
        return self

    def __exit__(self, *args):
        self._patcher.stop()
        try:
            os.unlink(self.path)
        except OSError:
            pass


# ===========================================================================
# 1. Deduplication tests (3 tests)
# ===========================================================================

class TestDeduplication(unittest.TestCase):
    """Alert fires once, not twice within cooldown period."""

    def test_first_alert_is_not_duplicate(self):
        """First alert of a type should NOT be flagged as duplicate."""
        with _PatchStatePath():
            result = is_duplicate_alert("safety_alert", cooldown_seconds=300)
            self.assertFalse(result)

    def test_second_alert_within_cooldown_is_duplicate(self):
        """Same alert sent again within cooldown IS a duplicate."""
        with _PatchStatePath():
            record_alert_sent("safety_alert")
            now = datetime.now()
            result = is_duplicate_alert(
                "safety_alert", cooldown_seconds=300, now=now,
            )
            self.assertTrue(result)

    def test_alert_after_cooldown_is_not_duplicate(self):
        """Same alert sent after cooldown has expired is NOT a duplicate."""
        with _PatchStatePath():
            record_alert_sent("garbage_reminder")
            # Simulate time passing beyond the cooldown
            future = datetime.now() + timedelta(seconds=86401)
            result = is_duplicate_alert(
                "garbage_reminder", cooldown_seconds=86400, now=future,
            )
            self.assertFalse(result)


# ===========================================================================
# 2. Mode filtering tests (3 tests)
# ===========================================================================

class TestModeFiltering(unittest.TestCase):
    """Essential user does not receive full-mode alerts."""

    def test_full_mode_receives_all_alerts(self):
        """Full-mode user receives every alert type."""
        for alert_type in ("daily_brief", "safety_alert", "garbage_reminder",
                           "network_warning", "medication_reminder"):
            self.assertTrue(
                is_allowed_for_user_mode(alert_type, "full"),
                f"Full mode should allow {alert_type}",
            )

    def test_essential_mode_blocks_non_critical(self):
        """Essential-mode user does NOT receive non-critical alerts."""
        non_critical = [
            "daily_brief", "garbage_reminder", "tax_reminder",
            "energy_contract_reminder", "network_warning",
            "belgian_date_reminder",
        ]
        for alert_type in non_critical:
            self.assertFalse(
                is_allowed_for_user_mode(alert_type, "essential"),
                f"Essential mode should block {alert_type}",
            )

    def test_essential_mode_allows_critical(self):
        """Essential-mode user DOES receive critical alerts."""
        for alert_type in ESSENTIAL_ALERT_TYPES:
            self.assertTrue(
                is_allowed_for_user_mode(alert_type, "essential"),
                f"Essential mode should allow critical {alert_type}",
            )


# ===========================================================================
# 3. Trilingual output tests (2 tests)
# ===========================================================================

class TestTrilingualOutput(unittest.TestCase):
    """Trilingual output correct for each language."""

    def test_templates_exist_for_all_three_languages(self):
        """Every template key has EN, NL, and FR variants."""
        for key, langs in PROACTIVE_TEMPLATES.items():
            for lang_code in ("en", "nl", "fr"):
                self.assertIn(
                    lang_code, langs,
                    f"Template '{key}' missing '{lang_code}' variant",
                )
                self.assertTrue(
                    len(langs[lang_code]) > 0,
                    f"Template '{key}' has empty '{lang_code}' variant",
                )

    def test_brief_body_renders_in_each_language(self):
        """The brief_tasks_reminders template renders correctly in EN/NL/FR."""
        for lang, expected_fragment in [
            ("en", "pending"),
            ("nl", "openstaande"),
            ("fr", "en attente"),
        ]:
            result = get_template(
                "brief_tasks_reminders", lang,
                greeting="Hello", task_count=3, task_label="tasks",
                reminder_count=1, reminder_label="reminder",
            )
            self.assertIn(
                expected_fragment, result,
                f"Language '{lang}' brief should contain '{expected_fragment}', got: {result}",
            )


# ===========================================================================
# 4. Quiet hours tests (2 tests)
# ===========================================================================

class TestQuietHours(unittest.TestCase):
    """No alert during configured quiet window."""

    def test_quiet_hours_blocks_during_night(self):
        """Alert at 23:00 with quiet hours 22:00-07:00 should be blocked."""
        night = datetime(2026, 5, 18, 23, 0, 0)
        self.assertTrue(
            is_quiet_hours(now=night, start_hour=22, end_hour=7),
        )

    def test_quiet_hours_allows_during_day(self):
        """Alert at 14:00 with quiet hours 22:00-07:00 should be allowed."""
        afternoon = datetime(2026, 5, 18, 14, 0, 0)
        self.assertFalse(
            is_quiet_hours(now=afternoon, start_hour=22, end_hour=7),
        )


# ===========================================================================
# 5. Unified gate integration test
# ===========================================================================

class TestUnifiedGate(unittest.TestCase):
    """should_deliver_alert combines all checks."""

    def test_gate_allows_fresh_alert_in_full_mode_daytime(self):
        """Fresh alert, full mode, daytime → deliver."""
        with _PatchStatePath():
            daytime = datetime(2026, 5, 18, 14, 0, 0)
            result = should_deliver_alert(
                "daily_brief",
                user_mode="full",
                now=daytime,
                quiet_start=22,
                quiet_end=7,
            )
            self.assertTrue(result["deliver"])
            self.assertEqual(result["reason"], "ok")

    def test_gate_blocks_essential_non_critical_alert(self):
        """Non-critical alert in essential mode → blocked."""
        with _PatchStatePath():
            result = should_deliver_alert(
                "garbage_reminder",
                user_mode="essential",
            )
            self.assertFalse(result["deliver"])
            self.assertEqual(result["reason"], "mode_filtered")

    def test_gate_blocks_during_quiet_hours_non_critical(self):
        """Non-critical alert during quiet hours → blocked."""
        with _PatchStatePath():
            night = datetime(2026, 5, 18, 23, 30, 0)
            result = should_deliver_alert(
                "daily_brief",
                user_mode="full",
                now=night,
                quiet_start=22,
                quiet_end=7,
            )
            self.assertFalse(result["deliver"])
            self.assertEqual(result["reason"], "quiet_hours")

    def test_gate_allows_critical_during_quiet_hours(self):
        """Critical alert during quiet hours → still delivered."""
        with _PatchStatePath():
            night = datetime(2026, 5, 18, 23, 30, 0)
            result = should_deliver_alert(
                "emergency",
                user_mode="full",
                is_critical=True,
                now=night,
                quiet_start=22,
                quiet_end=7,
            )
            self.assertTrue(result["deliver"])
            self.assertEqual(result["reason"], "ok")

    def test_gate_blocks_duplicate_alert(self):
        """Duplicate alert within cooldown → blocked."""
        with _PatchStatePath():
            record_alert_sent("safety_alert")
            now = datetime.now()
            result = should_deliver_alert(
                "safety_alert",
                user_mode="full",
                cooldown_seconds=300,
                now=now,
                quiet_start=22,
                quiet_end=7,
            )
            self.assertFalse(result["deliver"])
            self.assertEqual(result["reason"], "duplicate")


# ===========================================================================
# 6. Greeting trilingual test
# ===========================================================================

class TestTrilingualGreeting(unittest.TestCase):
    """build_trilingual_greeting returns correct language."""

    def test_dutch_morning_greeting(self):
        with patch("anora_core.runtime.proactive.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 5, 18, 9, 0, 0)
            result = build_trilingual_greeting("nl")
            self.assertEqual(result, "Goedemorgen")

    def test_french_evening_greeting(self):
        with patch("anora_core.runtime.proactive.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 5, 18, 20, 0, 0)
            result = build_trilingual_greeting("fr")
            self.assertEqual(result, "Bonsoir")


if __name__ == "__main__":
    unittest.main()
