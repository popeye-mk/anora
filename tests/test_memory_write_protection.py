"""
Tests for Memory Write Protection (Step 3.3)
=============================================

10 tests covering:
- 3 tests: new fact (no conflict) → written without confirmation
- 3 tests: conflicting fact → confirmation requested → confirmed → written
- 2 tests: conflicting fact → confirmation requested → declined → not written
- 2 tests: diff log written correctly after update
"""

import json
import os
import tempfile

import pytest

from anora_core.memory.write_protection import (
    WriteConflict,
    MemoryDiffEntry,
    check_overwrite_conflict,
    get_confirmation_prompt,
    is_user_confirmation,
    log_memory_diff,
    read_diff_log,
    get_overwrite_threshold,
    _compute_text_similarity,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(**overrides):
    """Return a minimal config dict for testing."""
    base = {
        "memory_write_protection_enabled": True,
        "memory_overwrite_similarity_threshold": 0.85,
        "memory_diff_log_path": "",  # will be overridden per test
    }
    base.update(overrides)
    return base


def _cfg_with_tmp_log(tmp_path, **overrides):
    """Return a config dict with a temp diff log path."""
    log_path = str(tmp_path / "memory_diff_log.jsonl")
    return _cfg(memory_diff_log_path=log_path, **overrides)


# ============================================================================
# GROUP 1: New fact (no conflict) → written without confirmation (3 tests)
# ============================================================================

class TestWriteProtectionNoConflict:
    """New facts with no existing similar fact should pass through."""

    def test_write_protect_new_fact_empty_memory(self):
        """A new fact into empty memory should not trigger a conflict."""
        cfg = _cfg()
        memory = {}
        conflict = check_overwrite_conflict("favourite_color", "blue", memory, cfg)
        assert conflict is None

    def test_write_protect_new_fact_unrelated_memory(self):
        """A new fact unrelated to existing memory should not conflict."""
        cfg = _cfg()
        memory = {"name": "Stefan", "city": "Brussels"}
        conflict = check_overwrite_conflict("favourite_food", "pizza", memory, cfg)
        assert conflict is None

    def test_write_protect_same_value_no_conflict(self):
        """Writing the same value for the same key is not a conflict."""
        cfg = _cfg()
        memory = {"name": "Stefan"}
        conflict = check_overwrite_conflict("name", "Stefan", memory, cfg)
        assert conflict is None


# ============================================================================
# GROUP 2: Conflicting fact → confirmation requested → confirmed → written
#           (3 tests)
# ============================================================================

class TestWriteProtectionConflictConfirmed:
    """Conflicting facts should be detected and confirmable."""

    def test_write_protect_exact_key_conflict_detected(self):
        """Overwriting an existing key with a different value triggers conflict."""
        cfg = _cfg()
        memory = {"name": "Stefan"}
        conflict = check_overwrite_conflict("name", "Bob", memory, cfg)
        assert conflict is not None
        assert isinstance(conflict, WriteConflict)
        assert conflict.key == "name"
        assert conflict.existing_value == "Stefan"
        assert conflict.new_value == "Bob"
        assert conflict.exact_key_match is True
        assert conflict.similarity >= 0.85

    def test_write_protect_confirmation_yes_en(self):
        """English confirmation words are recognized as affirmative."""
        for word in ["yes", "y", "correct it", "update it", "confirm", "ok"]:
            result = is_user_confirmation(word)
            assert result is True, f"Expected True for '{word}'"

    def test_write_protect_confirmation_yes_trilingual(self):
        """Dutch and French confirmation words are recognized."""
        # Dutch
        assert is_user_confirmation("ja") is True
        assert is_user_confirmation("bevestig") is True
        assert is_user_confirmation("oké") is True
        # French
        assert is_user_confirmation("oui") is True
        assert is_user_confirmation("confirme") is True
        assert is_user_confirmation("d'accord") is True


# ============================================================================
# GROUP 3: Conflicting fact → confirmation requested → declined → not written
#           (2 tests)
# ============================================================================

class TestWriteProtectionConflictDeclined:
    """Declined confirmations should prevent the write."""

    def test_write_protect_confirmation_no_en(self):
        """English decline words are recognized as negative."""
        for word in ["no", "n", "cancel", "keep", "stop"]:
            result = is_user_confirmation(word)
            assert result is False, f"Expected False for '{word}'"

    def test_write_protect_confirmation_no_trilingual(self):
        """Dutch and French decline words are recognized."""
        # Dutch
        assert is_user_confirmation("nee") is False
        assert is_user_confirmation("annuleer") is False
        assert is_user_confirmation("laat maar") is False
        # French
        assert is_user_confirmation("non") is False
        assert is_user_confirmation("annule") is False
        assert is_user_confirmation("arrête") is False


# ============================================================================
# GROUP 4: Diff log written correctly after update (2 tests)
# ============================================================================

class TestMemoryDiffLog:
    """Memory diff log should record updates correctly."""

    def test_diff_log_written_on_update(self, tmp_path):
        """A diff entry is appended to the JSONL log after a memory update."""
        cfg = _cfg_with_tmp_log(tmp_path)
        log_path = cfg["memory_diff_log_path"]

        # Write a diff entry
        success = log_memory_diff(
            key="name",
            old_value="Stefan",
            new_value="Bob",
            user_confirmed=True,
            cfg=cfg,
        )
        assert success is True

        # Verify the log file exists and contains the entry
        assert os.path.exists(log_path)
        entries = read_diff_log(cfg)
        assert len(entries) == 1
        entry = entries[0]
        assert entry["key"] == "name"
        assert entry["old_fact"] == "Stefan"
        assert entry["new_fact"] == "Bob"
        assert entry["user_confirmed"] is True
        assert "timestamp" in entry

    def test_diff_log_multiple_entries(self, tmp_path):
        """Multiple diff entries are appended correctly in sequence."""
        cfg = _cfg_with_tmp_log(tmp_path)

        # Write first entry (new fact, no old value)
        log_memory_diff("city", None, "Brussels", user_confirmed=False, cfg=cfg)
        # Write second entry (update)
        log_memory_diff("city", "Brussels", "Antwerp", user_confirmed=True, cfg=cfg)
        # Write third entry (another new fact)
        log_memory_diff("age", None, "30", user_confirmed=False, cfg=cfg)

        entries = read_diff_log(cfg)
        assert len(entries) == 3

        # First entry: new fact
        assert entries[0]["key"] == "city"
        assert entries[0]["old_fact"] is None
        assert entries[0]["new_fact"] == "Brussels"
        assert entries[0]["user_confirmed"] is False

        # Second entry: update with confirmation
        assert entries[1]["key"] == "city"
        assert entries[1]["old_fact"] == "Brussels"
        assert entries[1]["new_fact"] == "Antwerp"
        assert entries[1]["user_confirmed"] is True

        # Third entry: new fact
        assert entries[2]["key"] == "age"
        assert entries[2]["old_fact"] is None
        assert entries[2]["new_fact"] == "30"
        assert entries[2]["user_confirmed"] is False


# ============================================================================
# Additional edge-case tests for confirmation prompts
# ============================================================================

class TestConfirmationPrompts:
    """Trilingual confirmation prompts are generated correctly."""

    def test_write_protect_prompt_english(self):
        """English confirmation prompt contains the existing value."""
        conflict = WriteConflict(
            key="favourite_color",
            existing_value="blue",
            new_value="red",
            similarity=0.90,
            exact_key_match=True,
        )
        prompt = get_confirmation_prompt(conflict, "en")
        assert "blue" in prompt
        assert "favourite color" in prompt
        assert "update" in prompt.lower()

    def test_write_protect_prompt_dutch(self):
        """Dutch confirmation prompt is generated correctly."""
        conflict = WriteConflict(
            key="naam",
            existing_value="Stefan",
            new_value="Bob",
            similarity=0.90,
            exact_key_match=True,
        )
        prompt = get_confirmation_prompt(conflict, "nl")
        assert "Stefan" in prompt
        assert "bijwerken" in prompt.lower()

    def test_write_protect_prompt_french(self):
        """French confirmation prompt is generated correctly."""
        conflict = WriteConflict(
            key="nom",
            existing_value="Stefan",
            new_value="Bob",
            similarity=0.90,
            exact_key_match=True,
        )
        prompt = get_confirmation_prompt(conflict, "fr")
        assert "Stefan" in prompt
        assert "mettre à jour" in prompt.lower()


class TestOverwriteThreshold:
    """Config threshold is read correctly."""

    def test_write_protect_default_threshold(self):
        """Default threshold is 0.85 when not in config."""
        assert get_overwrite_threshold({}) == 0.85

    def test_write_protect_custom_threshold(self):
        """Custom threshold from config is used."""
        cfg = {"memory_overwrite_similarity_threshold": 0.90}
        assert get_overwrite_threshold(cfg) == 0.90

    def test_write_protect_disabled(self):
        """When write protection is disabled, no conflict is returned."""
        cfg = _cfg(memory_write_protection_enabled=False)
        memory = {"name": "Stefan"}
        conflict = check_overwrite_conflict("name", "Bob", memory, cfg)
        assert conflict is None
