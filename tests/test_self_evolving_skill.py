"""Tests for skills/self_evolving.py — self-evolving voice/text commands.

Validates that all self-evolving skills:
- Return CommandResult with correct structure
- Handle errors gracefully
- Route through correct aliases
- Work with mocked self-evolving components
"""

from unittest.mock import MagicMock, patch
import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_rt(monkeypatch):
    """Mock the anora runtime to avoid circular imports."""
    mock_anora = MagicMock()
    mock_anora.CommandResult = lambda ok, msg: type(
        "CommandResult", (), {"success": ok, "message": msg}
    )()
    monkeypatch.setitem(__import__("sys").modules, "anora", mock_anora)
    return mock_anora


# ---------------------------------------------------------------------------
# SKILLS list tests
# ---------------------------------------------------------------------------

class TestSkillsList:
    """Verify SKILLS list structure."""

    def test_skills_list_exists(self):
        from skills.self_evolving import SKILLS
        assert isinstance(SKILLS, list)
        assert len(SKILLS) >= 9

    def test_all_entries_have_required_keys(self):
        from skills.self_evolving import SKILLS
        for entry in SKILLS:
            assert "name" in entry, f"Missing 'name' in {entry}"
            assert "fn" in entry, f"Missing 'fn' in {entry}"
            assert "aliases" in entry, f"Missing 'aliases' in {entry}"
            assert callable(entry["fn"]), f"fn not callable in {entry['name']}"
            assert len(entry["aliases"]) >= 3, f"Too few aliases in {entry['name']}"

    def test_all_skills_have_trilingual_aliases(self):
        from skills.self_evolving import SKILLS
        for entry in SKILLS:
            assert len(entry["aliases"]) >= 4, (
                f"Skill '{entry['name']}' should have EN/NL/FR aliases"
            )

    def test_no_duplicate_skill_names(self):
        from skills.self_evolving import SKILLS
        names = [s["name"] for s in SKILLS]
        assert len(names) == len(set(names)), f"Duplicate names: {names}"

    def test_skill_count(self):
        from skills.self_evolving import SKILLS
        assert len(SKILLS) == 14  # 14 skills registered (10 original + 4 Stage K)

    def test_all_functions_exist(self):
        from skills.self_evolving import SKILLS
        for entry in SKILLS:
            fn = entry["fn"]
            assert fn.__name__.startswith("skill_"), (
                f"Function {fn.__name__} should start with 'skill_'"
            )


# ---------------------------------------------------------------------------
# skill_self_health tests
# ---------------------------------------------------------------------------

class TestSelfHealth:
    """Tests for skill_self_health."""

    def test_returns_health_report(self, mock_rt):
        from skills.self_evolving import skill_self_health
        mock_sa = MagicMock()
        mock_sa.get_health_report.return_value = {
            "index_fresh": True,
            "index_chunk_count": 500,
            "skill_count": 29,
            "agent_count": 16,
            "fix_stats": {"total_fixes": 3, "success_rate": 0.67},
        }
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_health("", None)
        assert result.success
        assert "29" in result.message
        assert "16" in result.message

    def test_handles_no_sa(self, mock_rt):
        from skills.self_evolving import skill_self_health
        with patch("skills.self_evolving._get_sa", return_value=None):
            result = skill_self_health("", None)
        assert not result.success
        assert "not available" in result.message

    def test_handles_exception(self, mock_rt):
        from skills.self_evolving import skill_self_health
        mock_sa = MagicMock()
        mock_sa.ensure_index.side_effect = RuntimeError("boom")
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_health("", None)
        assert not result.success

    def test_no_fixes_yet(self, mock_rt):
        from skills.self_evolving import skill_self_health
        mock_sa = MagicMock()
        mock_sa.get_health_report.return_value = {
            "index_fresh": False,
            "index_chunk_count": 0,
            "skill_count": 0,
            "agent_count": 0,
            "fix_stats": {"total_fixes": 0, "success_rate": 0},
        }
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_health("", None)
        assert result.success
        assert "No fixes" in result.message


# ---------------------------------------------------------------------------
# skill_self_diagnose tests
# ---------------------------------------------------------------------------

class TestSelfDiagnose:
    """Tests for skill_self_diagnose."""

    def test_healthy_system(self, mock_rt):
        from skills.self_evolving import skill_self_diagnose
        mock_report = MagicMock()
        mock_report.healthy = True
        mock_report.issues = []
        mock_engine = MagicMock()
        mock_engine.run_quick_check.return_value = mock_report
        with patch("anora_core.self_evolving.DiagnosisEngine",
                    return_value=mock_engine):
            result = skill_self_diagnose("", None)
        assert result.success
        assert "healthy" in result.message.lower()

    def test_issues_found(self, mock_rt):
        from skills.self_evolving import skill_self_diagnose
        mock_issue = MagicMock()
        mock_issue.severity = "critical"
        mock_issue.summary = "Test failed: test_foo.py"
        mock_issue.suggested_action = "Fix the test"
        mock_report = MagicMock()
        mock_report.healthy = False
        mock_report.issues = [mock_issue]
        mock_engine = MagicMock()
        mock_engine.run_quick_check.return_value = mock_report
        with patch("anora_core.self_evolving.DiagnosisEngine",
                    return_value=mock_engine):
            result = skill_self_diagnose("", None)
        assert result.success
        assert "1 issue" in result.message
        assert "CRITICAL" in result.message

    def test_handles_exception(self, mock_rt):
        from skills.self_evolving import skill_self_diagnose
        with patch("anora_core.self_evolving.DiagnosisEngine",
                    side_effect=RuntimeError("boom")):
            result = skill_self_diagnose("", None)
        assert not result.success


# ---------------------------------------------------------------------------
# skill_self_repair tests
# ---------------------------------------------------------------------------

class TestSelfRepair:
    """Tests for skill_self_repair."""

    def test_nothing_to_repair(self, mock_rt):
        from skills.self_evolving import skill_self_repair
        mock_report = MagicMock()
        mock_report.healthy = True
        mock_engine = MagicMock()
        mock_engine.run_quick_check.return_value = mock_report
        with patch("anora_core.self_evolving.DiagnosisEngine",
                    return_value=mock_engine):
            result = skill_self_repair("", None)
        assert result.success
        assert "healthy" in result.message.lower()

    def test_repairs_issues(self, mock_rt):
        from skills.self_evolving import skill_self_repair
        mock_report = MagicMock()
        mock_report.healthy = False
        mock_report.issues = [MagicMock()]
        mock_diag = MagicMock()
        mock_diag.run_quick_check.return_value = mock_report
        mock_batch = MagicMock()
        mock_batch.total_issues = 1
        mock_batch.repaired = 1
        mock_batch.failed = 0
        mock_batch.skipped = 0
        mock_batch.needs_human = 0
        mock_batch.success_rate = 1.0
        mock_batch.total_duration_seconds = 5.0
        mock_repair = MagicMock()
        mock_repair.repair_all.return_value = mock_batch
        with patch("anora_core.self_evolving.DiagnosisEngine",
                    return_value=mock_diag), \
             patch("anora_core.self_evolving.RepairEngine",
                    return_value=mock_repair):
            result = skill_self_repair("", None)
        assert result.success
        assert "Repaired: 1" in result.message


# ---------------------------------------------------------------------------
# skill_self_build tests
# ---------------------------------------------------------------------------

class TestSelfBuild:
    """Tests for skill_self_build."""

    def test_empty_args(self, mock_rt):
        from skills.self_evolving import skill_self_build
        result = skill_self_build("", None)
        assert not result.success
        assert "Tell me" in result.message

    def test_preview_success(self, mock_rt):
        from skills.self_evolving import skill_self_build
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.skill_name = "water_tracker"
        mock_result.similar_skills = []
        mock_coord = MagicMock()
        mock_coord.create_skill.return_value = mock_result
        with patch("anora_core.self_evolving.EvolutionCoordinator",
                    return_value=mock_coord):
            result = skill_self_build("track water intake", None)
        assert result.success
        assert "water_tracker" in result.message
        assert "preview" in result.message.lower()

    def test_preview_failure(self, mock_rt):
        from skills.self_evolving import skill_self_build
        mock_result = MagicMock()
        mock_result.success = False
        mock_result.error = "Generation failed"
        mock_coord = MagicMock()
        mock_coord.create_skill.return_value = mock_result
        with patch("anora_core.self_evolving.EvolutionCoordinator",
                    return_value=mock_coord):
            result = skill_self_build("track water intake", None)
        assert not result.success


# ---------------------------------------------------------------------------
# skill_self_scores tests
# ---------------------------------------------------------------------------

class TestSelfScores:
    """Tests for skill_self_scores."""

    def test_no_data(self, mock_rt):
        from skills.self_evolving import skill_self_scores
        mock_mon = MagicMock()
        mock_mon.get_current_summary.return_value = None
        with patch("anora_core.self_evolving.RAGASMonitor",
                    return_value=mock_mon):
            result = skill_self_scores("", None)
        assert result.success
        assert "No evaluation data" in result.message

    def test_with_scores(self, mock_rt):
        from skills.self_evolving import skill_self_scores
        mock_summary = MagicMock()
        mock_summary.mean_faithfulness = 0.65
        mock_summary.mean_relevancy = 0.72
        mock_summary.ragas_combined = 0.685
        mock_summary.retrieval_hit_rate_pct = 45.0
        mock_summary.mean_latency_ms = 1200.0
        mock_summary.passed = False
        mock_mon = MagicMock()
        mock_mon.get_current_summary.return_value = mock_summary
        mock_mon.find_weak_spots.return_value = []
        with patch("anora_core.self_evolving.RAGASMonitor",
                    return_value=mock_mon):
            result = skill_self_scores("", None)
        assert result.success
        assert "0.650" in result.message
        assert "0.720" in result.message


# ---------------------------------------------------------------------------
# skill_self_skills tests
# ---------------------------------------------------------------------------

class TestSelfSkills:
    """Tests for skill_self_skills."""

    def test_lists_skills(self, mock_rt):
        from skills.self_evolving import skill_self_skills
        mock_sa = MagicMock()
        mock_skill = MagicMock()
        mock_skill.aliases = ["a", "b", "c"]
        mock_skill.languages = ["en", "nl"]
        mock_sa.what_skills_exist.return_value = {"joke": mock_skill}
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_skills("", None)
        assert result.success
        assert "1 skills" in result.message
        assert "joke" in result.message

    def test_no_skills(self, mock_rt):
        from skills.self_evolving import skill_self_skills
        mock_sa = MagicMock()
        mock_sa.what_skills_exist.return_value = {}
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_skills("", None)
        assert result.success
        assert "No skills" in result.message


# ---------------------------------------------------------------------------
# skill_self_agents tests
# ---------------------------------------------------------------------------

class TestSelfAgents:
    """Tests for skill_self_agents."""

    def test_lists_agents(self, mock_rt):
        from skills.self_evolving import skill_self_agents
        mock_sa = MagicMock()
        mock_agent = MagicMock()
        mock_agent.class_name = "SafetyAgent"
        mock_agent.domains = ["emergency", "safety"]
        mock_agent.priority = 0
        mock_sa.what_agents_exist.return_value = {"safety": mock_agent}
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_agents("", None)
        assert result.success
        assert "1 agents" in result.message
        assert "SafetyAgent" in result.message


# ---------------------------------------------------------------------------
# skill_self_fixes tests
# ---------------------------------------------------------------------------

class TestSelfFixes:
    """Tests for skill_self_fixes."""

    def test_no_fixes(self, mock_rt):
        from skills.self_evolving import skill_self_fixes
        mock_fm = MagicMock()
        mock_fm.get_recent.return_value = []
        with patch("anora_core.self_evolving.FixMemory",
                    return_value=mock_fm):
            result = skill_self_fixes("", None)
        assert result.success
        assert "No fixes" in result.message

    def test_with_fixes(self, mock_rt):
        from skills.self_evolving import skill_self_fixes
        mock_fix = MagicMock()
        mock_fix.succeeded = True
        mock_fix.model_used = "llama3.2:3b"
        mock_fix.description = "Fixed import error"
        mock_fix.outcome = MagicMock()
        mock_fix.outcome.success = True
        mock_fm = MagicMock()
        mock_fm.get_recent.return_value = [mock_fix]
        mock_fm.get_stats.return_value = {
            "total_fixes": 1, "successful": 1, "failed": 0,
        }
        with patch("anora_core.self_evolving.FixMemory",
                    return_value=mock_fm):
            result = skill_self_fixes("", None)
        assert result.success
        assert "1 total" in result.message


# ---------------------------------------------------------------------------
# skill_self_index tests
# ---------------------------------------------------------------------------

class TestSelfIndex:
    """Tests for skill_self_index."""

    def test_rebuild_success(self, mock_rt):
        from skills.self_evolving import skill_self_index
        mock_sa = MagicMock()
        mock_sa.force_rebuild.return_value = True
        mock_sa.get_health_report.return_value = {
            "index_chunk_count": 500,
            "skill_count": 29,
            "agent_count": 16,
        }
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_index("", None)
        assert result.success
        assert "rebuilt" in result.message.lower()

    def test_rebuild_failure(self, mock_rt):
        from skills.self_evolving import skill_self_index
        mock_sa = MagicMock()
        mock_sa.force_rebuild.return_value = False
        with patch("skills.self_evolving._get_sa", return_value=mock_sa):
            result = skill_self_index("", None)
        assert not result.success
