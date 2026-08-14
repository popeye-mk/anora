"""Tests for skills/family.py — family communication hub skills.

Covers C4.4 and C4.4b:
    • test leave_message parses recipient + text
    • test read_messages speaks and marks read
    • test shopping list CRUD
    • test auto_discover_skills() finds message + list skills
    • test end-to-end: "add milk to shopping list" → persists
    • test assign chore parses person + schedule
    • test chore_done marks complete
    • test family_today aggregates
    • test auto_discover finds chore + overview skills
"""

from __future__ import annotations

import os
import sys
import types
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from anora_core.care.family_hub import FamilyHub


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def anora_stub():
    stub = _build_anora_stub()
    with patch.dict("sys.modules", {"anora": stub}):
        yield stub


@pytest.fixture()
def hub(tmp_path):
    """Create a FamilyHub with temp file paths."""
    return FamilyHub(
        messages_path=str(tmp_path / "messages.json"),
        lists_path=str(tmp_path / "lists.json"),
        chores_path=str(tmp_path / "chores.json"),
    )


@pytest.fixture()
def _patch_anora():
    """Patch anora module for auto_discover tests."""
    stub = _build_anora_stub()
    with patch.dict("sys.modules", {"anora": stub}):
        yield stub


@pytest.fixture()
def family_skills(anora_stub, hub):
    """Import family skills with patched anora and hub."""
    import importlib
    # Force reimport to pick up the anora stub
    sys.modules.pop("skills.family", None)
    import skills.family as mod
    importlib.reload(mod)
    mod.set_family_hub(hub)
    return mod


# ===========================================================================
# C4.4 — Message skills
# ===========================================================================


class TestSkillLeaveMessage:
    """C4.4: skill_leave_message parses recipient + text."""

    def test_leave_message_parses_recipient_and_text(self, family_skills, hub):
        """'tell mama I'll be late' → message stored for mama."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_leave_message(
            "tell mama I'll be late", speaker
        )

        assert result.ok is True
        assert "mama" in result.message.lower()

        msgs = hub.get_messages("mama")
        assert len(msgs) == 1
        assert "late" in msgs[0]["text"]
        assert msgs[0]["from_user"] == "lucas"

    def test_leave_message_dutch(self, family_skills, hub):
        """Dutch: 'zeg tegen papa dat ik later kom'."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_leave_message(
            "zeg tegen papa dat ik later kom", speaker
        )

        assert result.ok is True
        msgs = hub.get_messages("papa")
        assert len(msgs) == 1

    def test_leave_message_fallback_parsing(self, family_skills, hub):
        """Fallback: first word as recipient, rest as text."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_leave_message(
            "mama dinner is ready", speaker
        )

        assert result.ok is True
        msgs = hub.get_messages("mama")
        assert len(msgs) == 1

    def test_leave_message_no_recipient_fails(self, family_skills):
        """Single word with no message fails gracefully."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_leave_message("", speaker)
        assert result.ok is False


class TestSkillReadMessages:
    """C4.4: skill_read_messages speaks and marks read."""

    def test_read_messages_speaks_and_marks_read(self, family_skills, hub):
        """read_messages returns message text and marks them read."""
        hub.leave_message("papa", "lucas", "dinner is ready")
        hub.leave_message("mama", "lucas", "don't forget homework")

        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_read_messages("", speaker)

        assert result.ok is True
        assert "2 messages" in result.message
        assert "dinner is ready" in result.message
        assert "homework" in result.message

        # Messages should now be marked read
        assert hub.get_unread_count("lucas") == 0

    def test_read_messages_empty_inbox(self, family_skills, hub):
        """read_messages handles empty inbox."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_read_messages("", speaker)

        assert result.ok is True
        assert "no new messages" in result.message.lower()


# ===========================================================================
# C4.4 — Shopping list skills
# ===========================================================================


class TestSkillShoppingListAdd:
    """C4.4: skill_shopping_list_add CRUD."""

    def test_add_to_shopping_list(self, family_skills, hub):
        """'add milk to the shopping list' → item persisted."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_add(
            "add milk to the shopping list", speaker
        )

        assert result.ok is True
        assert "milk" in result.message.lower()

        items = hub.get_list("shopping")
        assert len(items) == 1
        assert items[0]["item"] == "milk"
        assert items[0]["added_by"] == "lucas"

    def test_add_fallback_parsing(self, family_skills, hub):
        """Fallback: treat args as item name."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_add("bread", speaker)

        assert result.ok is True
        items = hub.get_list("shopping")
        assert len(items) == 1

    def test_add_empty_item_fails(self, family_skills):
        """Empty item fails gracefully."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_add("", speaker)
        assert result.ok is False


class TestSkillShoppingListShow:
    """C4.4: skill_shopping_list_show."""

    def test_show_shopping_list(self, family_skills, hub):
        """Show shopping list with items."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_show("", speaker)

        assert result.ok is True
        assert "milk" in result.message
        assert "bread" in result.message
        assert "2 items" in result.message

    def test_show_empty_list(self, family_skills, hub):
        """Show empty shopping list."""
        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_show("", speaker)

        assert result.ok is True
        assert "empty" in result.message.lower()


class TestSkillShoppingListClear:
    """C4.4: skill_shopping_list_clear."""

    def test_clear_shopping_list(self, family_skills, hub):
        """Clear the shopping list."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        speaker = _FakeSpeaker("lucas")
        result = family_skills.skill_shopping_list_clear("", speaker)

        assert result.ok is True
        assert "cleared" in result.message.lower()
        assert len(hub.get_list("shopping")) == 0


class TestShoppingListEndToEnd:
    """C4.4: end-to-end shopping list test."""

    def test_end_to_end_add_milk_to_shopping_list(self, family_skills, hub):
        """'add milk to shopping list' → persists in shopping list."""
        speaker = _FakeSpeaker("lucas")

        # Add
        result = family_skills.skill_shopping_list_add(
            "add milk to the shopping list", speaker
        )
        assert result.ok is True

        # Verify persisted
        items = hub.get_list("shopping")
        assert len(items) == 1
        assert items[0]["item"] == "milk"
        assert items[0]["added_by"] == "lucas"

        # Show
        result = family_skills.skill_shopping_list_show("", speaker)
        assert "milk" in result.message

        # Clear
        result = family_skills.skill_shopping_list_clear("", speaker)
        assert result.ok is True
        assert len(hub.get_list("shopping")) == 0


# ===========================================================================
# C4.4b — Chore skills
# ===========================================================================


class TestSkillAssignChore:
    """C4.4b: skill_assign_chore parses person + schedule."""

    def test_assign_chore_parses_person_and_schedule(self, family_skills, hub):
        """'remind Lucas to take out the trash every Thursday' → assigned."""
        speaker = _FakeSpeaker("papa")
        result = family_skills.skill_assign_chore(
            "remind Lucas to take out the trash every Thursday", speaker
        )

        assert result.ok is True
        assert "lucas" in result.message.lower() or "Lucas" in result.message

        chores = hub.get_chores("lucas")
        assert len(chores) == 1
        assert 3 in chores[0]["schedule"]["days"]  # Thursday

    def test_assign_chore_fallback_parsing(self, family_skills, hub):
        """Fallback parsing for simpler chore assignment."""
        speaker = _FakeSpeaker("mama")
        result = family_skills.skill_assign_chore(
            "Lucas dishes daily", speaker
        )

        assert result.ok is True

    def test_assign_chore_empty_fails(self, family_skills):
        """Empty chore assignment fails gracefully."""
        speaker = _FakeSpeaker("papa")
        result = family_skills.skill_assign_chore("", speaker)
        assert result.ok is False


class TestSkillChoreDone:
    """C4.4b: skill_chore_done marks complete."""

    def test_chore_done_marks_complete(self, family_skills, hub):
        """'I took out the trash' → marks chore as done."""
        # First assign the chore
        hub.assign_chore("the trash", "testuser", "daily", "papa")

        speaker = _FakeSpeaker("testuser")
        result = family_skills.skill_chore_done(
            "I took out the trash", speaker
        )

        assert result.ok is True
        assert "done" in result.message.lower() or "good job" in result.message.lower()

    def test_chore_done_no_pending(self, family_skills, hub):
        """chore_done with no pending chores."""
        speaker = _FakeSpeaker("testuser")
        # Use input that won't match the "I did <chore>" regex pattern
        result = family_skills.skill_chore_done("all done for today", speaker)

        assert result.ok is True
        assert "caught up" in result.message.lower() or "no pending" in result.message.lower()


# ===========================================================================
# C4.4b — Family overview skill
# ===========================================================================


class TestSkillFamilyToday:
    """C4.4b: skill_family_today aggregates."""

    def test_family_today_aggregates(self, family_skills, hub):
        """'who has something today?' → aggregated view."""
        now = datetime.now()
        # Assign daily chores
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.assign_chore("vacuum", "emma", "daily", "mama")
        # Leave a message
        hub.leave_message("papa", "lucas", "don't forget your homework")

        speaker = _FakeSpeaker("papa")
        result = family_skills.skill_family_today("", speaker)

        assert result.ok is True
        assert "lucas" in result.message.lower()
        assert "emma" in result.message.lower()

    def test_family_today_empty(self, family_skills, hub):
        """family_today with nothing scheduled."""
        speaker = _FakeSpeaker("papa")
        result = family_skills.skill_family_today("", speaker)

        assert result.ok is True


# ===========================================================================
# Auto-discover tests
# ===========================================================================


class TestAutoDiscover:
    """Verify auto_discover_skills() picks up family skills."""

    def test_auto_discover_finds_message_and_list_skills(self, _patch_anora):
        """auto_discover_skills() registers message + list skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        count = auto_discover_skills(registry, skills_dir)

        assert count > 0
        # Check message skills
        assert "leave_message" in registry.skills
        assert "read_messages" in registry.skills
        # Check list skills
        assert "shopping_list_add" in registry.skills
        assert "shopping_list_show" in registry.skills
        assert "shopping_list_clear" in registry.skills

    def test_auto_discover_finds_chore_and_overview_skills(self, _patch_anora):
        """auto_discover_skills() registers chore + overview skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert "assign_chore" in registry.skills
        assert "chore_done" in registry.skills
        assert "family_today" in registry.skills

    def test_auto_discover_trilingual_aliases(self, _patch_anora):
        """auto_discover registers trilingual aliases for family skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        # English
        name, _ = registry.resolve("read my messages")
        assert name == "read_messages"

        # Dutch
        name, _ = registry.resolve("lees mijn berichten")
        assert name == "read_messages"

        # French
        name, _ = registry.resolve("lire mes messages")
        assert name == "read_messages"

    def test_auto_discover_shopping_alias(self, _patch_anora):
        """'add to shopping list' routes to shopping_list_add."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("add to shopping list")
        assert name == "shopping_list_add"

    def test_auto_discover_chore_alias(self, _patch_anora):
        """'chore done' routes to chore_done."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("chore done")
        assert name == "chore_done"

    def test_auto_discover_family_today_alias(self, _patch_anora):
        """'family today' routes to family_today."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "skills"
        )
        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        name, _ = registry.resolve("family today")
        assert name == "family_today"
