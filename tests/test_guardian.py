"""Tests for anora_core.safety.guardian — GuardianManager."""

import json
import os
import pytest

from anora_core.safety.guardian import GuardianManager, VALID_ALERT_LEVELS


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def config_path(tmp_path):
    """Return a temporary config file path (does not exist yet)."""
    return str(tmp_path / "guardian_config.json")


@pytest.fixture()
def mgr(config_path):
    """Return a fresh GuardianManager backed by a temp file."""
    return GuardianManager(config_path=config_path)


# ---------------------------------------------------------------------------
# enable_guardian
# ---------------------------------------------------------------------------

class TestEnableGuardian:
    """Tests for GuardianManager.enable_guardian."""

    def test_enable_persists_config(self, mgr, config_path):
        """Enabling a guardian must write the entry to disk."""
        mgr.enable_guardian(
            elderly_user="oma",
            guardian_user="jan",
            guardian_email="jan@example.com",
            guardian_phone="+32400000000",
            alert_level="medium",
        )

        # Verify in-memory
        entry = mgr.get_guardian("oma")
        assert entry is not None
        assert entry["guardian_user"] == "jan"
        assert entry["guardian_email"] == "jan@example.com"
        assert entry["guardian_phone"] == "+32400000000"
        assert entry["alert_level"] == "medium"
        assert "enabled_at" in entry

        # Verify on disk
        assert os.path.isfile(config_path)
        with open(config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert "oma" in data["guardians"]
        assert data["guardians"]["oma"]["guardian_user"] == "jan"

    def test_enable_default_alert_level(self, mgr):
        """Default alert_level should be 'medium'."""
        result = mgr.enable_guardian(
            elderly_user="opa",
            guardian_user="els",
            guardian_email="els@example.com",
            guardian_phone="+32400000001",
        )
        assert result["alert_level"] == "medium"

    def test_enable_invalid_alert_level(self, mgr):
        """Invalid alert_level must raise ValueError."""
        with pytest.raises(ValueError, match="Invalid alert_level"):
            mgr.enable_guardian(
                elderly_user="oma",
                guardian_user="jan",
                guardian_email="jan@example.com",
                guardian_phone="+32400000000",
                alert_level="extreme",
            )

    def test_enable_overwrites_existing(self, mgr):
        """Re-enabling for the same elderly_user overwrites the old entry."""
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "low")
        mgr.enable_guardian("oma", "els", "els@example.com", "+32400000001", "high")

        entry = mgr.get_guardian("oma")
        assert entry["guardian_user"] == "els"
        assert entry["alert_level"] == "high"


# ---------------------------------------------------------------------------
# disable_guardian
# ---------------------------------------------------------------------------

class TestDisableGuardian:
    """Tests for GuardianManager.disable_guardian."""

    def test_disable_removes_config(self, mgr, config_path):
        """Disabling a guardian must remove the entry from disk."""
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000")
        assert mgr.get_guardian("oma") is not None

        result = mgr.disable_guardian("oma")
        assert result is True

        # In-memory
        assert mgr.get_guardian("oma") is None

        # On disk
        with open(config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert "oma" not in data["guardians"]

    def test_disable_nonexistent_returns_false(self, mgr):
        """Disabling a non-existent guardian returns False."""
        assert mgr.disable_guardian("nobody") is False


# ---------------------------------------------------------------------------
# list_guardians
# ---------------------------------------------------------------------------

class TestListGuardians:
    """Tests for GuardianManager.list_guardians."""

    def test_list_empty(self, mgr):
        """Empty config returns empty list."""
        assert mgr.list_guardians() == []

    def test_list_multiple(self, mgr):
        """All active guardians are returned."""
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "low")
        mgr.enable_guardian("opa", "els", "els@example.com", "+32400000001", "high")

        items = mgr.list_guardians()
        assert len(items) == 2
        names = {item["elderly_user"] for item in items}
        assert names == {"oma", "opa"}


# ---------------------------------------------------------------------------
# get_guardian
# ---------------------------------------------------------------------------

class TestGetGuardian:
    """Tests for GuardianManager.get_guardian."""

    def test_get_existing(self, mgr):
        """Returns config dict for existing guardian."""
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000")
        result = mgr.get_guardian("oma")
        assert result is not None
        assert result["elderly_user"] == "oma"

    def test_get_nonexistent(self, mgr):
        """Returns None for unknown elderly_user."""
        assert mgr.get_guardian("nobody") is None


# ---------------------------------------------------------------------------
# should_alert
# ---------------------------------------------------------------------------

class TestShouldAlert:
    """Tests for GuardianManager.should_alert."""

    @pytest.mark.parametrize(
        "alert_level, risk_level, expected",
        [
            # high threshold → alert on everything
            ("high", "low", True),
            ("high", "medium", True),
            ("high", "high", True),
            # medium threshold → alert on medium + high risk
            ("medium", "low", False),
            ("medium", "medium", True),
            ("medium", "high", True),
            # low threshold → alert only on high risk
            ("low", "low", False),
            ("low", "medium", False),
            ("low", "high", True),
        ],
    )
    def test_threshold_comparison(self, mgr, alert_level, risk_level, expected):
        """should_alert respects the configured threshold."""
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", alert_level)
        assert mgr.should_alert("oma", risk_level) is expected

    def test_no_guardian_returns_false(self, mgr):
        """No guardian configured → never alert."""
        assert mgr.should_alert("nobody", "high") is False


# ---------------------------------------------------------------------------
# Persistence across instances
# ---------------------------------------------------------------------------

class TestPersistenceReload:
    """Verify that a new GuardianManager instance picks up saved data."""

    def test_reload_from_disk(self, config_path):
        """Data written by one instance is readable by another."""
        mgr1 = GuardianManager(config_path=config_path)
        mgr1.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "high")

        mgr2 = GuardianManager(config_path=config_path)
        entry = mgr2.get_guardian("oma")
        assert entry is not None
        assert entry["guardian_user"] == "jan"
        assert entry["alert_level"] == "high"
