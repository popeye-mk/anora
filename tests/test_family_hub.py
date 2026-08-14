"""Tests for anora_core/care/family_hub.py — messages and shared lists.

Covers C4.1 (messages) and C4.2 (shared lists):
    • test leave_message persists
    • test get_messages returns for correct user
    • test mark_read sets read flag
    • test get_unread_count accurate
    • test messages between different users isolated
    • test empty inbox handled
    • test add item to shopping list
    • test remove item from list
    • test get list returns all items
    • test clear list empties it
    • test multiple lists independent
    • test tracks who added each item
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime

import pytest

from anora_core.care.family_hub import FamilyHub


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def hub(tmp_path):
    """Create a FamilyHub with temp file paths."""
    return FamilyHub(
        messages_path=str(tmp_path / "messages.json"),
        lists_path=str(tmp_path / "lists.json"),
        chores_path=str(tmp_path / "chores.json"),
    )


@pytest.fixture()
def hub_paths(tmp_path):
    """Return the temp paths used by the hub fixture."""
    return {
        "messages": str(tmp_path / "messages.json"),
        "lists": str(tmp_path / "lists.json"),
        "chores": str(tmp_path / "chores.json"),
    }


# ===========================================================================
# C4.1 — Messages
# ===========================================================================


class TestLeaveMessage:
    """C4.1: leave_message persists to JSON."""

    def test_leave_message_persists(self, hub, tmp_path):
        """leave_message writes to the messages JSON file."""
        ts = datetime(2026, 4, 8, 10, 0, 0)
        msg = hub.leave_message("lucas", "mama", "I'll be late", ts)

        assert msg["from_user"] == "lucas"
        assert msg["to_user"] == "mama"
        assert msg["text"] == "I'll be late"
        assert msg["read"] is False
        assert "id" in msg

        # Verify file was written
        path = str(tmp_path / "messages.json")
        assert os.path.exists(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert len(data) == 1
        assert data[0]["text"] == "I'll be late"

    def test_leave_message_default_timestamp(self, hub):
        """leave_message uses current time when no timestamp given."""
        msg = hub.leave_message("lucas", "mama", "hello")
        assert "timestamp" in msg
        # Should be a valid ISO timestamp
        datetime.fromisoformat(msg["timestamp"])

    def test_leave_message_normalizes_names(self, hub):
        """User names are lowercased and stripped."""
        msg = hub.leave_message("  Lucas  ", "  MAMA  ", "test")
        assert msg["from_user"] == "lucas"
        assert msg["to_user"] == "mama"


class TestGetMessages:
    """C4.1: get_messages returns unread messages for correct user."""

    def test_get_messages_returns_for_correct_user(self, hub):
        """get_messages only returns messages addressed to the given user."""
        hub.leave_message("lucas", "mama", "msg for mama")
        hub.leave_message("lucas", "papa", "msg for papa")

        mama_msgs = hub.get_messages("mama")
        assert len(mama_msgs) == 1
        assert mama_msgs[0]["text"] == "msg for mama"

        papa_msgs = hub.get_messages("papa")
        assert len(papa_msgs) == 1
        assert papa_msgs[0]["text"] == "msg for papa"

    def test_get_messages_only_unread(self, hub):
        """get_messages only returns unread messages."""
        msg = hub.leave_message("lucas", "mama", "hello")
        hub.mark_read(msg["id"])

        msgs = hub.get_messages("mama")
        assert len(msgs) == 0

    def test_messages_between_different_users_isolated(self, hub):
        """Messages between different user pairs don't leak."""
        hub.leave_message("lucas", "mama", "from lucas to mama")
        hub.leave_message("papa", "mama", "from papa to mama")
        hub.leave_message("mama", "lucas", "from mama to lucas")

        mama_msgs = hub.get_messages("mama")
        assert len(mama_msgs) == 2
        texts = {m["text"] for m in mama_msgs}
        assert "from lucas to mama" in texts
        assert "from papa to mama" in texts

        lucas_msgs = hub.get_messages("lucas")
        assert len(lucas_msgs) == 1
        assert lucas_msgs[0]["text"] == "from mama to lucas"

    def test_empty_inbox_handled(self, hub):
        """get_messages returns empty list for user with no messages."""
        msgs = hub.get_messages("nobody")
        assert msgs == []


class TestMarkRead:
    """C4.1: mark_read sets the read flag."""

    def test_mark_read_sets_read_flag(self, hub):
        """mark_read sets read=True on the message."""
        msg = hub.leave_message("lucas", "mama", "hello")
        assert msg["read"] is False

        result = hub.mark_read(msg["id"])
        assert result is True

        # Message should no longer appear in unread
        msgs = hub.get_messages("mama")
        assert len(msgs) == 0

    def test_mark_read_nonexistent_returns_false(self, hub):
        """mark_read returns False for unknown message ID."""
        result = hub.mark_read("nonexistent-id")
        assert result is False

    def test_mark_read_persists(self, hub, tmp_path):
        """mark_read persists the change to disk."""
        msg = hub.leave_message("lucas", "mama", "hello")
        hub.mark_read(msg["id"])

        # Reload from disk
        path = str(tmp_path / "messages.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data[0]["read"] is True


class TestGetUnreadCount:
    """C4.1: get_unread_count returns accurate count."""

    def test_get_unread_count_accurate(self, hub):
        """get_unread_count returns correct number of unread messages."""
        hub.leave_message("lucas", "mama", "msg 1")
        hub.leave_message("papa", "mama", "msg 2")
        hub.leave_message("lucas", "papa", "msg for papa")

        assert hub.get_unread_count("mama") == 2
        assert hub.get_unread_count("papa") == 1
        assert hub.get_unread_count("lucas") == 0

    def test_get_unread_count_decreases_after_mark_read(self, hub):
        """get_unread_count decreases when messages are marked read."""
        msg1 = hub.leave_message("lucas", "mama", "msg 1")
        hub.leave_message("papa", "mama", "msg 2")

        assert hub.get_unread_count("mama") == 2
        hub.mark_read(msg1["id"])
        assert hub.get_unread_count("mama") == 1

    def test_get_unread_count_zero_for_empty(self, hub):
        """get_unread_count returns 0 for user with no messages."""
        assert hub.get_unread_count("nobody") == 0


class TestLoginAnnouncement:
    """C4.1: login announcement when unread > 0."""

    def test_announcement_with_messages(self, hub):
        """Announcement returned when user has unread messages."""
        hub.leave_message("lucas", "mama", "hello")
        hub.leave_message("papa", "mama", "hi")

        announcement = hub.get_login_announcement("mama")
        assert announcement is not None
        assert "2 messages" in announcement
        assert "read messages" in announcement.lower()

    def test_announcement_singular(self, hub):
        """Announcement uses singular 'message' for count=1."""
        hub.leave_message("lucas", "mama", "hello")

        announcement = hub.get_login_announcement("mama")
        assert "1 message." in announcement  # no trailing 's'

    def test_no_announcement_when_empty(self, hub):
        """No announcement when user has no unread messages."""
        announcement = hub.get_login_announcement("mama")
        assert announcement is None


# ===========================================================================
# C4.2 — Shared Lists
# ===========================================================================


class TestAddToList:
    """C4.2: add_to_list adds items to shared lists."""

    def test_add_item_to_shopping_list(self, hub):
        """add_to_list adds an item to the shopping list."""
        entry = hub.add_to_list("shopping", "milk", "lucas")
        assert entry["item"] == "milk"
        assert entry["added_by"] == "lucas"
        assert "timestamp" in entry

    def test_add_item_persists(self, hub, tmp_path):
        """add_to_list persists to the lists JSON file."""
        hub.add_to_list("shopping", "bread", "mama")

        path = str(tmp_path / "lists.json")
        assert os.path.exists(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "shopping" in data
        assert len(data["shopping"]) == 1
        assert data["shopping"][0]["item"] == "bread"

    def test_add_multiple_items(self, hub):
        """Multiple items can be added to the same list."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")
        hub.add_to_list("shopping", "eggs", "papa")

        items = hub.get_list("shopping")
        assert len(items) == 3

    def test_tracks_who_added_each_item(self, hub):
        """Each item tracks who added it."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        items = hub.get_list("shopping")
        added_by = {e["item"]: e["added_by"] for e in items}
        assert added_by["milk"] == "lucas"
        assert added_by["bread"] == "mama"

    def test_add_to_new_list(self, hub):
        """add_to_list creates a new list if it doesn't exist."""
        hub.add_to_list("custom_list", "item1", "lucas")
        items = hub.get_list("custom_list")
        assert len(items) == 1


class TestRemoveFromList:
    """C4.2: remove_from_list removes items."""

    def test_remove_item_from_list(self, hub):
        """remove_from_list removes the specified item."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        result = hub.remove_from_list("shopping", "milk")
        assert result is True

        items = hub.get_list("shopping")
        assert len(items) == 1
        assert items[0]["item"] == "bread"

    def test_remove_case_insensitive(self, hub):
        """remove_from_list is case-insensitive."""
        hub.add_to_list("shopping", "Milk", "lucas")
        result = hub.remove_from_list("shopping", "milk")
        assert result is True
        assert len(hub.get_list("shopping")) == 0

    def test_remove_nonexistent_returns_false(self, hub):
        """remove_from_list returns False for unknown item."""
        hub.add_to_list("shopping", "milk", "lucas")
        result = hub.remove_from_list("shopping", "cheese")
        assert result is False

    def test_remove_from_nonexistent_list(self, hub):
        """remove_from_list returns False for unknown list."""
        result = hub.remove_from_list("nonexistent", "item")
        assert result is False


class TestGetList:
    """C4.2: get_list returns all items."""

    def test_get_list_returns_all_items(self, hub):
        """get_list returns all items with metadata."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        items = hub.get_list("shopping")
        assert len(items) == 2
        for item in items:
            assert "item" in item
            assert "added_by" in item
            assert "timestamp" in item

    def test_get_list_empty(self, hub):
        """get_list returns empty list for unknown list."""
        items = hub.get_list("nonexistent")
        assert items == []


class TestClearList:
    """C4.2: clear_list empties a list."""

    def test_clear_list_empties_it(self, hub):
        """clear_list removes all items from the list."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("shopping", "bread", "mama")

        result = hub.clear_list("shopping")
        assert result is True

        items = hub.get_list("shopping")
        assert items == []

    def test_clear_nonexistent_list(self, hub):
        """clear_list returns False for unknown list."""
        result = hub.clear_list("nonexistent")
        assert result is False


class TestMultipleListsIndependent:
    """C4.2: multiple lists are independent."""

    def test_multiple_lists_independent(self, hub):
        """Items in different lists don't interfere."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("todo", "clean kitchen", "mama")
        hub.add_to_list("groceries", "apples", "papa")

        shopping = hub.get_list("shopping")
        todo = hub.get_list("todo")
        groceries = hub.get_list("groceries")

        assert len(shopping) == 1
        assert shopping[0]["item"] == "milk"

        assert len(todo) == 1
        assert todo[0]["item"] == "clean kitchen"

        assert len(groceries) == 1
        assert groceries[0]["item"] == "apples"

    def test_clear_one_list_doesnt_affect_others(self, hub):
        """Clearing one list doesn't affect other lists."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("todo", "clean kitchen", "mama")

        hub.clear_list("shopping")

        assert len(hub.get_list("shopping")) == 0
        assert len(hub.get_list("todo")) == 1


class TestListAllLists:
    """C4.2: list_all_lists returns all list names."""

    def test_list_all_lists(self, hub):
        """list_all_lists returns names of all lists."""
        hub.add_to_list("shopping", "milk", "lucas")
        hub.add_to_list("todo", "task", "mama")

        names = hub.list_all_lists()
        assert "shopping" in names
        assert "todo" in names

    def test_list_all_lists_includes_builtins(self, hub):
        """list_all_lists includes built-in list names after first access."""
        # Trigger list initialization
        hub.add_to_list("shopping", "milk", "lucas")
        names = hub.list_all_lists()
        assert "shopping" in names
