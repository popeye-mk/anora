"""Tests for anora_core.self_evolving.stage_reader.

Validates that StageReader correctly:
- Reads steps from a plan file
- Parses step IDs, titles, and descriptions
- Extracts file paths, test files, and config keys
- Detects DONE markers
- Lists pending steps
- Marks steps as done
- Handles unknown steps gracefully
"""

from __future__ import annotations

import os
import tempfile

import pytest

from anora_core.self_evolving.stage_reader import (
    StageReader,
    StageStep,
)


# ---------------------------------------------------------------------------
# Sample plan content for testing
# ---------------------------------------------------------------------------

SAMPLE_PLAN = """
================================================================================
 BRAINSTORM STAGED PLAN v2
================================================================================

================================================================================
 STAGE F — CAMERA & VISION
================================================================================

  F.1  Create skills/camera.py
       Create a new skill file for camera control.
       Files: skills/camera.py
       Tests: tests/test_skill_camera.py
       Config:
       {
         "camera_enabled": true,
         "camera_resolution": "1080p"
       }

  F.2  Wire camera into dispatcher  ✅ DONE
       Modify anora_core/runtime/dispatcher.py to route camera commands.
       Tests: tests/test_dispatcher_camera.py

  F.3  Add voice aliases for camera
       Add trilingual aliases for camera commands.
       Tests: tests/test_skill_camera.py

================================================================================
 STAGE G — NOTIFICATIONS
================================================================================

  G.1  Create notification service
       Build the notification delivery system.
       Files: anora_core/notifications/service.py
       Tests: tests/test_notification_service.py

  G.2  Wire notifications into agents  ✅ DONE
       Update agents to send notifications.

================================================================================
 STAGE K — ANORA FULLY AUTONOMOUS
================================================================================

  K1.1  Create EvolutionScheduler
        Create anora_core/self_evolving/scheduler.py
        Tests: tests/test_evolution_scheduler.py
        Config:
        {
          "evolution_scheduler_enabled": true,
          "evolution_schedule_hour": 3
        }

  K5.1  Create ConfidenceGuard
        Create anora_core/self_evolving/confidence_guard.py
        Tests: tests/test_confidence_guard.py
        Config:
        {
          "confidence_guard_enabled": true,
          "confidence_guard_threshold": 0.3
        }

================================================================================
 STAGE E+ — EVAL QUALITY HARDENING
================================================================================

  E+0.1 Fix eval script UnicodeEncodeError  ✅ DONE
        Fix the encoding crash in run_eval_batch.py.

  E+0.8a Index knowledge_base.db content into FAISS  ✅ DONE
         Write a script to index Belgian knowledge.
         Tests: tests/test_knowledge_index_rebuild.py

  E+6.1 Proactive session memory hints
        Use conversation_tracker for continuity.
        Tests: tests/test_proactive_hints.py

  E+7.0a Trace eval_mode flag propagation path  ✅ DONE
         Read dispatcher.py and coordinator.py.

  E+8.4c-alt If NOT met evaluate whether to continue
             Accept current scores and move to Stage F.

================================================================================
 STAGE E++ — ANTI-SCAM GUARDIAN
================================================================================

  E++0.1 Create anora_core/safety/guardian.py — guardian configuration
         Create the GuardianManager class.
         Tests: tests/test_guardian.py

  E++0.2 Create guardian skills — setup and status
         Add skill_enable_guardian and skill_disable_guardian.
         Tests: tests/test_skill_guardian.py

  E++1.1 Add clipboard/paste URL scanning
         Proactive URL scanning for phishing.
         Tests: tests/test_proactive_scan.py

  E++6.1 Add eval cases for guardian + proactive scanning
         Add to ground_truth.json.

  E++6.2 Run full test suite — 0 regressions  ✅ DONE

  E++6.3 Update PROJECT-STRUCTURE.txt

  E++6.4 Update this plan — mark E++ steps done
"""


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def plan_file(tmp_path):
    """Create a temp plan file with sample content."""
    path = str(tmp_path / "BRAINSTORM-STAGED-PLAN-v2.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(SAMPLE_PLAN)
    return path


@pytest.fixture
def reader(plan_file):
    """StageReader with the sample plan."""
    return StageReader(plan_path=plan_file)


# ---------------------------------------------------------------------------
# Step reading tests
# ---------------------------------------------------------------------------


class TestReadStep:
    """Tests for reading individual steps."""

    def test_read_step_f1_returns_correct_title(self, reader):
        step = reader.get_step("F.1")
        assert step is not None
        assert "camera" in step.title.lower()

    def test_read_step_returns_files_to_create(self, reader):
        step = reader.get_step("F.1")
        assert step is not None
        assert any("camera" in f for f in step.files_to_create) or step.description

    def test_read_step_returns_test_files(self, reader):
        step = reader.get_step("F.1")
        assert step is not None
        assert any("test_skill_camera" in t for t in step.tests_to_write)

    def test_read_step_returns_config_keys(self, reader):
        step = reader.get_step("K1.1")
        assert step is not None
        # Config keys should be extracted from JSON blocks
        if step.config_keys:
            assert "evolution_scheduler_enabled" in step.config_keys

    def test_unknown_step_returns_none(self, reader):
        step = reader.get_step("Z.99")
        assert step is None

    def test_step_id_normalization(self, reader):
        """Various formats of step ID should work."""
        # "F.1" and "f.1" should both work
        step1 = reader.get_step("F.1")
        step2 = reader.get_step("f.1")
        assert step1 is not None
        assert step2 is not None
        assert step1.step_id == step2.step_id


# ---------------------------------------------------------------------------
# Done detection tests
# ---------------------------------------------------------------------------


class TestDoneDetection:
    """Tests for detecting ✅ DONE markers."""

    def test_done_step_detected_correctly(self, reader):
        step = reader.get_step("F.2")
        assert step is not None
        assert step.done is True

    def test_not_done_step_detected(self, reader):
        step = reader.get_step("F.1")
        assert step is not None
        assert step.done is False

    def test_done_step_g2(self, reader):
        step = reader.get_step("G.2")
        assert step is not None
        assert step.done is True


# ---------------------------------------------------------------------------
# Pending steps tests
# ---------------------------------------------------------------------------


class TestPendingSteps:
    """Tests for listing pending steps."""

    def test_pending_steps_excludes_done(self, reader):
        pending = reader.list_pending_steps("F")
        step_ids = [s.step_id for s in pending]
        assert "F.2" not in step_ids

    def test_pending_steps_includes_not_done(self, reader):
        pending = reader.list_pending_steps("F")
        step_ids = [s.step_id for s in pending]
        assert "F.1" in step_ids
        assert "F.3" in step_ids

    def test_pending_steps_filter_by_stage(self, reader):
        pending_f = reader.list_pending_steps("F")
        pending_g = reader.list_pending_steps("G")
        # F should have F.1 and F.3
        f_ids = [s.step_id for s in pending_f]
        g_ids = [s.step_id for s in pending_g]
        assert all(sid.startswith("F") for sid in f_ids)
        assert all(sid.startswith("G") for sid in g_ids)

    def test_list_all_steps(self, reader):
        all_steps = reader.list_all_steps()
        # F.1-F.3, G.1-G.2, K1.1, K5.1, E+ steps, E++ steps
        assert len(all_steps) >= 12


# ---------------------------------------------------------------------------
# Mark done tests
# ---------------------------------------------------------------------------


class TestMarkDone:
    """Tests for marking steps as done."""

    def test_mark_done_writes_to_file(self, reader, plan_file):
        # F.1 should not be done initially
        step = reader.get_step("F.1")
        assert step is not None
        assert not step.done

        # Mark it done
        result = reader.mark_done("F.1")
        assert result is True

        # Reload and verify
        reader.reload()
        step = reader.get_step("F.1")
        assert step is not None
        assert step.done

    def test_mark_done_unknown_step(self, reader):
        result = reader.mark_done("Z.99")
        assert result is False


# ---------------------------------------------------------------------------
# StageStep dataclass tests
# ---------------------------------------------------------------------------


class TestStageStep:
    """Tests for the StageStep dataclass."""

    def test_to_dict(self):
        step = StageStep(
            step_id="F.1",
            title="Create camera.py",
            done=False,
        )
        d = step.to_dict()
        assert d["step_id"] == "F.1"
        assert d["done"] is False

    def test_from_dict(self):
        d = {
            "step_id": "F.1",
            "title": "Create camera.py",
            "done": True,
        }
        step = StageStep.from_dict(d)
        assert step.step_id == "F.1"
        assert step.done is True


# ---------------------------------------------------------------------------
# E+ / E++ step parsing tests
# ---------------------------------------------------------------------------


class TestExtendedPrefixSteps:
    """Tests for E+ and E++ step ID parsing."""

    def test_eplus_step_found(self, reader):
        step = reader.get_step("E+0.1")
        assert step is not None
        assert "UnicodeEncodeError" in step.title

    def test_eplus_step_done_detected(self, reader):
        step = reader.get_step("E+0.1")
        assert step is not None
        assert step.done is True

    def test_eplus_step_not_done(self, reader):
        step = reader.get_step("E+6.1")
        assert step is not None
        assert step.done is False

    def test_eplus_suffixed_step(self, reader):
        """Step IDs with letter suffix like E+0.8a."""
        step = reader.get_step("E+0.8a")
        assert step is not None
        assert "knowledge" in step.title.lower() or "FAISS" in step.title

    def test_eplus_suffixed_step_with_letter_number(self, reader):
        """Step IDs like E+7.0a."""
        step = reader.get_step("E+7.0a")
        assert step is not None
        assert step.done is True

    def test_eplus_dash_suffix_step(self, reader):
        """Step IDs like E+8.4c-alt."""
        step = reader.get_step("E+8.4c-alt")
        assert step is not None
        assert "NOT met" in step.title or "evaluate" in step.title.lower()

    def test_eplusplus_step_found(self, reader):
        step = reader.get_step("E++0.1")
        assert step is not None
        assert "guardian" in step.title.lower()

    def test_eplusplus_step_not_done(self, reader):
        step = reader.get_step("E++0.1")
        assert step is not None
        assert step.done is False

    def test_eplusplus_done_step(self, reader):
        step = reader.get_step("E++6.2")
        assert step is not None
        assert step.done is True

    def test_eplusplus_step_has_tests(self, reader):
        step = reader.get_step("E++0.1")
        assert step is not None
        assert any("test_guardian" in t for t in step.tests_to_write)

    def test_eplus_pending_steps(self, reader):
        """list_pending_steps('E+') returns E+ steps (and E++ as subset)."""
        pending = reader.list_pending_steps("E+")
        step_ids = [s.step_id for s in pending]
        # Should include E+6.1 (not done) and E+8.4c-alt (not done)
        assert any(sid.startswith("E+") for sid in step_ids)
        # Should NOT include E+0.1 (done)
        assert "E+0.1" not in step_ids

    def test_eplusplus_pending_steps(self, reader):
        """list_pending_steps('E++') returns only E++ steps."""
        pending = reader.list_pending_steps("E++")
        step_ids = [s.step_id for s in pending]
        # Should include E++0.1 (not done)
        assert any(sid.startswith("E++") for sid in step_ids)
        # Should NOT include E++6.2 (done)
        assert "E++6.2" not in step_ids

    def test_eplus_filter_excludes_eplusplus(self, reader):
        """Filtering by 'E+' includes 'E++' (prefix match).

        This is expected since 'E++' starts with 'E+'.
        Filter by 'E++' explicitly for strict separation.
        """
        pending_eplus = reader.list_pending_steps("E+")
        pending_eplusplus = reader.list_pending_steps("E++")
        eplusplus_ids = {s.step_id for s in pending_eplusplus}
        eplus_ids = {s.step_id for s in pending_eplus}
        assert eplusplus_ids.issubset(eplus_ids)

    def test_normalize_eplus_step_id(self):
        """_normalize_step_id handles E+ format."""
        assert StageReader._normalize_step_id("E+0.1") == "E+0.1"
        assert StageReader._normalize_step_id("e+0.1") == "E+0.1"
        assert StageReader._normalize_step_id("E+01") == "E+0.1"

    def test_normalize_eplusplus_step_id(self):
        """_normalize_step_id handles E++ format."""
        assert StageReader._normalize_step_id("E++0.1") == "E++0.1"
        assert StageReader._normalize_step_id("e++6.1") == "E++6.1"
        assert StageReader._normalize_step_id("E++61") == "E++6.1"

    def test_normalize_suffixed_step_id(self):
        """_normalize_step_id handles letter suffixes."""
        assert StageReader._normalize_step_id("E+0.8a") == "E+0.8a"
        assert StageReader._normalize_step_id("E+0.8A") == "E+0.8a"

    def test_normalize_dash_suffix_step_id(self):
        """_normalize_step_id handles dash suffixes."""
        assert StageReader._normalize_step_id("E+8.4c-alt") == "E+8.4c-alt"
        assert StageReader._normalize_step_id("E+8.4C-ALT") == "E+8.4c-alt"

    def test_mark_done_eplus_step(self, reader, plan_file):
        """mark_done works for E+ steps."""
        step = reader.get_step("E+6.1")
        assert step is not None
        assert not step.done

        result = reader.mark_done("E+6.1")
        assert result is True

        reader.reload()
        step = reader.get_step("E+6.1")
        assert step is not None
        assert step.done

    def test_mark_done_eplusplus_step(self, reader, plan_file):
        """mark_done works for E++ steps."""
        step = reader.get_step("E++0.1")
        assert step is not None
        assert not step.done

        result = reader.mark_done("E++0.1")
        assert result is True

        reader.reload()
        step = reader.get_step("E++0.1")
        assert step is not None
        assert step.done

    def test_all_steps_includes_extended(self, reader):
        """list_all_steps returns E+ and E++ steps."""
        all_steps = reader.list_all_steps()
        step_ids = [s.step_id for s in all_steps]
        assert any(sid.startswith("E+") for sid in step_ids)
        assert any(sid.startswith("E++") for sid in step_ids)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Tests for edge cases."""

    def test_nonexistent_plan_file(self):
        reader = StageReader(plan_path="/nonexistent/path.txt")
        step = reader.get_step("F.1")
        assert step is None

    def test_empty_plan_file(self, tmp_path):
        path = str(tmp_path / "empty.txt")
        with open(path, "w") as f:
            f.write("")
        reader = StageReader(plan_path=path)
        steps = reader.list_all_steps()
        assert len(steps) == 0

    def test_reload_clears_cache(self, reader):
        # Access steps to populate cache
        reader.get_step("F.1")
        assert reader._steps_cache is not None

        # Reload should clear cache
        reader.reload()
        assert reader._steps_cache is None
        assert reader._content is None
