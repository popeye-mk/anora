"""Tests for skills/scam_check.py — scam analysis and report skills."""

from __future__ import annotations

import json
import os
import sys
import types
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest

from anora_core.safety.scam_analyzer import ScamAnalyzer, ScamResult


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


# Fixture: a real ScamAnalyzer with the project's default patterns.
_PATTERNS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "data", "runtime", "scam_patterns.json")
)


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
def scam_module(_patch_anora):
    """Import skills.scam_check with the anora stub in place."""
    # Remove cached module so it re-imports with our stub.
    sys.modules.pop("skills.scam_check", None)
    import skills.scam_check as mod
    return mod


@pytest.fixture()
def real_analyzer():
    """Return a ScamAnalyzer loaded from the project's default patterns."""
    return ScamAnalyzer(_PATTERNS_PATH)


@pytest.fixture()
def tmp_reports(tmp_path):
    """Return a temporary scam_reports.json path."""
    return str(tmp_path / "scam_reports.json")


# ── Test: skill_is_this_a_scam ──────────────────────────────────────────


class TestSkillIsThisAScam:
    """Tests for skill_is_this_a_scam."""

    def test_returns_scam_for_known_phishing_text(self, scam_module):
        """Known phishing text (fake KBC domain + urgency) → flagged as scam."""
        text = "Urgent: your KBC account will be suspended. Verify at kbc-secure.com immediately"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "scam" in result.message.lower()
        assert "kbc" in result.message.lower() or "link" in result.message.lower()

    def test_returns_safe_for_normal_text(self, scam_module):
        """Normal text without scam indicators → safe verdict."""
        text = "Hi mom, I'll be home for dinner around 7pm. See you soon!"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "safe" in result.message.lower() or "appears safe" in result.message.lower()

    def test_handles_empty_args_gracefully(self, scam_module):
        """Empty args → helpful error message, not a crash."""
        result = scam_module.skill_is_this_a_scam("", speaker=None)
        assert not result.success
        assert "please" in result.message.lower() or "message" in result.message.lower()

    def test_handles_none_args(self, scam_module):
        """None args → same graceful handling as empty."""
        result = scam_module.skill_is_this_a_scam(None, speaker=None)
        assert not result.success

    def test_handles_whitespace_only_args(self, scam_module):
        """Whitespace-only args → treated as empty."""
        result = scam_module.skill_is_this_a_scam("   ", speaker=None)
        assert not result.success

    def test_scam_message_includes_confidence(self, scam_module):
        """Scam result should include confidence percentage."""
        text = "Urgent: verify your account at kbc-secure.com within 24 hours"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "%" in result.message

    def test_scam_message_includes_reason(self, scam_module):
        """Scam result should include a reason."""
        text = "Urgent action required: your belfius-secure.com account expires today"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "reason" in result.message.lower() or "Reason:" in result.message

    def test_safe_message_still_warns_vigilance(self, scam_module):
        """Safe result should still mention staying vigilant."""
        text = "Meeting tomorrow at 3pm in the conference room."
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "vigilant" in result.message.lower() or "safe" in result.message.lower()

    def test_prize_scam_detected(self, scam_module):
        """Prize/lottery scam text → flagged."""
        text = "Congratulations! You won 500000 euros! Click bit.ly/claim-prize now"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "scam" in result.message.lower()

    def test_fake_delivery_scam_detected(self, scam_module):
        """Fake bpost delivery notification → flagged."""
        text = "Urgent: your bpost package could not be delivered. Track at bpost-tracking.xyz"
        result = scam_module.skill_is_this_a_scam(text, speaker=None)
        assert result.success
        assert "scam" in result.message.lower()


# ── Test: skill_report_scam ─────────────────────────────────────────────


class TestSkillReportScam:
    """Tests for skill_report_scam."""

    def test_report_scam_persists_to_file(self, scam_module, tmp_reports):
        """Reported scam text should be saved to the reports JSON file."""
        with patch.object(scam_module, "_REPORTS_PATH", tmp_reports):
            result = scam_module.skill_report_scam(
                "Fake KBC login at kbc-secure.com urgent", speaker=None
            )
        assert result.success
        assert "saved" in result.message.lower() or "report" in result.message.lower()

        # Verify file content.
        with open(tmp_reports, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert "reports" in data
        assert len(data["reports"]) == 1
        entry = data["reports"][0]
        assert "timestamp" in entry
        assert entry["text"] == "Fake KBC login at kbc-secure.com urgent"
        assert "analysis" in entry

    def test_report_scam_appends_multiple(self, scam_module, tmp_reports):
        """Multiple reports should append, not overwrite."""
        with patch.object(scam_module, "_REPORTS_PATH", tmp_reports):
            scam_module.skill_report_scam("First scam text urgent kbc-secure.com", speaker=None)
            scam_module.skill_report_scam("Second scam text belfius-online.xyz", speaker=None)

        with open(tmp_reports, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["reports"]) == 2

    def test_report_scam_empty_args(self, scam_module):
        """Empty args → error, not a file write."""
        result = scam_module.skill_report_scam("", speaker=None)
        assert not result.success
        assert "provide" in result.message.lower() or "please" in result.message.lower()

    def test_report_scam_none_args(self, scam_module):
        """None args → error."""
        result = scam_module.skill_report_scam(None, speaker=None)
        assert not result.success

    def test_report_includes_analysis(self, scam_module, tmp_reports):
        """Persisted report should include the ScamAnalyzer analysis."""
        with patch.object(scam_module, "_REPORTS_PATH", tmp_reports):
            scam_module.skill_report_scam(
                "urgent verify your account at kbc-secure.com", speaker=None
            )

        with open(tmp_reports, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        analysis = data["reports"][0]["analysis"]
        assert "is_scam" in analysis
        assert "confidence" in analysis
        assert "reason" in analysis
        assert "matched_categories" in analysis


# ── Test: trilingual alias routing ──────────────────────────────────────


class TestTrilingualAliases:
    """Verify SKILLS list has correct trilingual aliases."""

    def test_skills_list_exported(self, scam_module):
        """SKILLS list must be a non-empty list."""
        assert hasattr(scam_module, "SKILLS")
        assert isinstance(scam_module.SKILLS, list)
        assert len(scam_module.SKILLS) >= 2  # at least is_this_a_scam + report_scam

    def test_english_aliases_present(self, scam_module):
        """English aliases for scam check must be present."""
        all_aliases = []
        for skill in scam_module.SKILLS:
            all_aliases.extend(skill.get("aliases", []))
        lower_aliases = [a.lower() for a in all_aliases]
        assert "is this a scam" in lower_aliases
        assert "check this message" in lower_aliases
        assert "scam check" in lower_aliases

    def test_dutch_aliases_present(self, scam_module):
        """Dutch aliases must be present."""
        all_aliases = []
        for skill in scam_module.SKILLS:
            all_aliases.extend(skill.get("aliases", []))
        lower_aliases = [a.lower() for a in all_aliases]
        assert "is dit oplichting" in lower_aliases
        assert "controleer dit bericht" in lower_aliases

    def test_french_aliases_present(self, scam_module):
        """French aliases must be present."""
        all_aliases = []
        for skill in scam_module.SKILLS:
            all_aliases.extend(skill.get("aliases", []))
        lower_aliases = [a.lower() for a in all_aliases]
        assert "est-ce une arnaque" in lower_aliases
        assert "vérifier ce message" in lower_aliases

    def test_each_skill_has_name_fn_aliases(self, scam_module):
        """Every SKILLS entry must have name, fn, and aliases keys."""
        for skill in scam_module.SKILLS:
            assert "name" in skill, f"Missing 'name' in {skill}"
            assert "fn" in skill, f"Missing 'fn' in {skill}"
            assert "aliases" in skill, f"Missing 'aliases' in {skill}"
            assert callable(skill["fn"]), f"'fn' not callable in {skill}"
            assert len(skill["aliases"]) > 0, f"No aliases in {skill}"

    def test_report_scam_aliases(self, scam_module):
        """Report scam skill should have trilingual aliases."""
        report_skill = None
        for skill in scam_module.SKILLS:
            if skill["name"] == "report_scam":
                report_skill = skill
                break
        assert report_skill is not None, "report_scam skill not found"
        lower_aliases = [a.lower() for a in report_skill["aliases"]]
        assert "report scam" in lower_aliases
        assert "meld oplichting" in lower_aliases
        assert "signaler arnaque" in lower_aliases


# ── Test: auto_discover_skills() finds scam_check skills ────────────────


class TestAutoDiscover:
    """Verify auto_discover_skills() picks up scam_check skills."""

    def test_auto_discover_finds_scam_check(self, _patch_anora):
        """auto_discover_skills should find and register scam_check skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        registry = SkillRegistry()
        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        count = auto_discover_skills(registry, skills_dir)
        assert count > 0

        # Verify our skills are registered via resolve().
        scam_name, _ = registry.resolve("is this a scam")
        assert scam_name is not None, "is_this_a_scam not found via alias"

        report_name, _ = registry.resolve("report scam")
        assert report_name is not None, "report_scam not found via alias"

    def test_auto_discover_finds_dutch_alias(self, _patch_anora):
        """Dutch alias 'is dit oplichting' should resolve."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        registry = SkillRegistry()
        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        auto_discover_skills(registry, skills_dir)
        name, _ = registry.resolve("is dit oplichting")
        assert name is not None


# ── Test: end-to-end (input text → ScamAnalyzer → response) ────────────


class TestEndToEnd:
    """End-to-end: user text → ScamAnalyzer → skill response."""

    def test_phishing_text_end_to_end(self, scam_module):
        """Full flow: phishing text → ScamAnalyzer → scam warning response."""
        phishing = (
            "Dear customer, your KBC account has been suspended. "
            "Verify your identity immediately at kbc-secure.com to avoid permanent closure."
        )
        result = scam_module.skill_is_this_a_scam(phishing, speaker=None)
        assert result.success
        assert "scam" in result.message.lower()
        # Should mention do NOT click
        assert "do not click" in result.message.lower() or "link" in result.message.lower()

    def test_safe_text_end_to_end(self, scam_module):
        """Full flow: safe text → ScamAnalyzer → safe response."""
        safe = "Hey Jan, pick up milk on the way home please. Thanks!"
        result = scam_module.skill_is_this_a_scam(safe, speaker=None)
        assert result.success
        assert "safe" in result.message.lower() or "appears safe" in result.message.lower()

    def test_report_then_check_persisted(self, scam_module, tmp_reports):
        """Report a scam, then verify the file has the analysis."""
        text = "Urgent: click kbc-login.xyz to verify your account within 24 hours"
        with patch.object(scam_module, "_REPORTS_PATH", tmp_reports):
            report_result = scam_module.skill_report_scam(text, speaker=None)
        assert report_result.success

        with open(tmp_reports, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["reports"]) == 1
        assert data["reports"][0]["analysis"]["is_scam"] is True
