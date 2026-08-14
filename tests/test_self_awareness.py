"""Tests for anora_core.self_evolving.self_awareness.

Validates that SelfAwareness provides a unified interface for:
- Querying skills, agents, test coverage
- Searching code by natural language
- Recording and searching past fixes
- Generating architecture summaries
- Health reporting
"""

import os
import textwrap

import pytest

from anora_core.self_evolving.codebase_indexer import (
    AgentInfo,
    SearchResult,
    SkillInfo,
)
from anora_core.self_evolving.fix_memory import (
    FixOutcome,
    FixRecord,
)
from anora_core.self_evolving.self_awareness import SelfAwareness


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal fake project for testing."""
    # skills/greeting.py
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "greeting.py").write_text(textwrap.dedent('''\
        """Greeting skills."""

        def skill_hello(args, speaker):
            """Say hello."""
            return "Hello!"

        def skill_goodbye(args, speaker):
            """Say goodbye."""
            return "Goodbye!"

        SKILLS = [
            {
                "name": "hello",
                "fn": skill_hello,
                "aliases": ["say hello", "hi", "zeg hallo", "bonjour"],
            },
            {
                "name": "goodbye",
                "fn": skill_goodbye,
                "aliases": ["bye", "tot ziens", "au revoir"],
            },
        ]
    '''), encoding="utf-8")

    # skills/weather.py
    (skills_dir / "weather.py").write_text(textwrap.dedent('''\
        """Weather skill."""

        def skill_weather(args, speaker):
            """Get weather."""
            return "Sunny"

        SKILLS = [
            {
                "name": "weather",
                "fn": skill_weather,
                "aliases": ["what is the weather", "weer", "météo"],
            },
        ]
    '''), encoding="utf-8")

    # anora_core/agents/knowledge_agent.py
    core_dir = tmp_path / "anora_core" / "agents"
    core_dir.mkdir(parents=True)
    (tmp_path / "anora_core" / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "knowledge_agent.py").write_text(textwrap.dedent('''\
        """Knowledge agent."""

        class KnowledgeAgent(AgentContract):
            """Handles knowledge queries."""

            @property
            def name(self):
                return "knowledge"

            @property
            def capability(self):
                return AgentCapability(
                    domains=("knowledge", "info", "facts"),
                    priority=10,
                )

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                return {"body": "answer"}
    '''), encoding="utf-8")

    # anora_core/agents/safety_agent.py
    (core_dir / "safety_agent.py").write_text(textwrap.dedent('''\
        """Safety agent."""

        class SafetyAgent(AgentContract):
            """Handles emergency and safety."""

            @property
            def name(self):
                return "safety"

            @property
            def capability(self):
                return AgentCapability(
                    domains=("emergency", "safety", "scam"),
                    priority=0,
                )
    '''), encoding="utf-8")

    # tests/test_greeting.py
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_greeting.py").write_text(textwrap.dedent('''\
        """Tests for greeting skills."""

        from skills.greeting import skill_hello

        def test_hello():
            assert skill_hello("", None) == "Hello!"

        def test_goodbye():
            pass
    '''), encoding="utf-8")

    # tests/test_weather.py
    (tests_dir / "test_weather.py").write_text(textwrap.dedent('''\
        """Tests for weather skill."""

        from skills.weather import skill_weather

        def test_weather():
            assert skill_weather("", None) == "Sunny"
    '''), encoding="utf-8")

    return tmp_path


@pytest.fixture
def sa(tmp_project, tmp_path):
    """Create a SelfAwareness instance for the fake project."""
    data_dir = str(tmp_path / "sa_data")
    awareness = SelfAwareness(
        project_root=str(tmp_project),
        data_dir=data_dir,
    )
    # Pre-scan and build index for most tests
    awareness._indexer.scan_codebase()
    awareness._indexer.build_index()
    return awareness


# ---------------------------------------------------------------------------
# Index management tests
# ---------------------------------------------------------------------------

class TestIndexManagement:
    """Tests for index building and freshness."""

    def test_ensure_index_builds_on_first_call(self, tmp_project, tmp_path):
        data_dir = str(tmp_path / "fresh_data")
        sa = SelfAwareness(
            project_root=str(tmp_project),
            data_dir=data_dir,
        )
        result = sa.ensure_index()
        assert result is True
        assert os.path.exists(os.path.join(data_dir, "codebase_index_metadata.json"))

    def test_ensure_index_skips_when_fresh(self, sa):
        # Index already built in fixture
        result = sa.ensure_index()
        assert result is True

    def test_force_rebuild(self, sa):
        result = sa.force_rebuild()
        assert result is True


# ---------------------------------------------------------------------------
# Skill query tests
# ---------------------------------------------------------------------------

class TestSkillQueries:
    """Tests for skill-related queries."""

    def test_what_skills_exist_returns_all(self, sa):
        skills = sa.what_skills_exist()
        assert "hello" in skills
        assert "goodbye" in skills
        assert "weather" in skills
        assert len(skills) == 3

    def test_skill_info_has_metadata(self, sa):
        skills = sa.what_skills_exist()
        hello = skills["hello"]
        assert isinstance(hello, SkillInfo)
        assert hello.function_name == "skill_hello"
        assert "say hello" in hello.aliases
        assert hello.file_path.endswith("greeting.py")

    def test_find_skill_by_name(self, sa):
        skill = sa.find_skill("hello")
        assert skill is not None
        assert skill.name == "hello"

    def test_find_skill_by_alias(self, sa):
        skill = sa.find_skill("say hello")
        assert skill is not None
        assert skill.name == "hello"

    def test_find_skill_not_found(self, sa):
        skill = sa.find_skill("nonexistent_skill")
        assert skill is None


# ---------------------------------------------------------------------------
# Agent query tests
# ---------------------------------------------------------------------------

class TestAgentQueries:
    """Tests for agent-related queries."""

    def test_what_agents_exist_returns_all(self, sa):
        agents = sa.what_agents_exist()
        assert len(agents) >= 2
        # Should find knowledge and safety agents
        agent_names = list(agents.keys())
        assert any("knowledge" in n.lower() for n in agent_names)
        assert any("safety" in n.lower() for n in agent_names)

    def test_agent_info_has_metadata(self, sa):
        agents = sa.what_agents_exist()
        # Find the safety agent
        safety = None
        for name, info in agents.items():
            if "safety" in name.lower():
                safety = info
                break
        assert safety is not None
        assert isinstance(safety, AgentInfo)
        assert "emergency" in safety.domains or "safety" in safety.domains
        assert safety.priority == 0

    def test_find_agent_for_domain(self, sa):
        agent = sa.find_agent_for_domain("emergency")
        assert agent is not None
        assert "safety" in agent.name.lower() or "Safety" in agent.class_name

    def test_find_agent_for_unknown_domain(self, sa):
        agent = sa.find_agent_for_domain("quantum_physics")
        assert agent is None


# ---------------------------------------------------------------------------
# Test coverage query tests
# ---------------------------------------------------------------------------

class TestCoverageQueries:
    """Tests for test coverage queries."""

    def test_what_tests_cover_returns_test_files(self, sa):
        tests = sa.what_tests_cover("greeting")
        # test_greeting.py should cover greeting.py
        assert len(tests) >= 1

    def test_get_untested_modules(self, sa):
        untested = sa.get_untested_modules()
        # Should be a list of strings
        assert isinstance(untested, list)


# ---------------------------------------------------------------------------
# Code search tests
# ---------------------------------------------------------------------------

class TestCodeSearch:
    """Tests for natural language code search."""

    def test_find_code_returns_relevant_results(self, sa):
        results = sa.find_code("hello greeting skill")
        assert len(results) > 0
        assert isinstance(results[0], SearchResult)

    def test_find_code_with_chunk_type_filter(self, sa):
        results = sa.find_code("test", chunk_types=["test"])
        for r in results:
            assert r.chunk.chunk_type == "test"

    def test_find_code_empty_query(self, sa):
        results = sa.find_code("")
        assert results == []


# ---------------------------------------------------------------------------
# Fix memory tests
# ---------------------------------------------------------------------------

class TestFixMemoryIntegration:
    """Tests for fix memory through SelfAwareness."""

    def test_record_and_retrieve_fix(self, sa):
        fix = FixRecord(
            category="test_fix",
            description="Fixed import in test_greeting.py",
            file_path="tests/test_greeting.py",
            model_used="qwen2.5-coder:7b",
            triggered_by="auto_diagnosis",
        )
        fix_id = sa.record_fix(fix)
        assert fix_id

        # Retrieve via fix_memory
        loaded = sa.fix_memory.get_fix(fix_id)
        assert loaded is not None
        assert loaded.description == fix.description

    def test_update_fix_outcome(self, sa):
        fix = FixRecord(category="test_fix", description="Test fix")
        fix_id = sa.record_fix(fix)

        outcome = FixOutcome(success=True, tests_before=100, tests_after=101)
        result = sa.update_fix_outcome(fix_id, outcome)
        assert result is True

        loaded = sa.fix_memory.get_fix(fix_id)
        assert loaded.outcome.success is True

    def test_find_similar_past_fixes(self, sa):
        sa.record_fix(FixRecord(
            category="test_fix",
            description="Fixed import error in test_greeting.py",
        ))
        sa.record_fix(FixRecord(
            category="skill_fix",
            description="Fixed routing bug in weather skill",
        ))

        results = sa.find_similar_past_fixes("import error in test file")
        assert len(results) >= 1
        assert "import" in results[0].description.lower()


# ---------------------------------------------------------------------------
# Architecture tests
# ---------------------------------------------------------------------------

class TestArchitecture:
    """Tests for architecture summary."""

    def test_get_architecture_returns_summary(self, sa):
        summary = sa.get_architecture()
        assert "Anora Architecture Summary" in summary
        assert "Skills" in summary
        assert "Agents" in summary
        assert "hello" in summary


# ---------------------------------------------------------------------------
# Health report tests
# ---------------------------------------------------------------------------

class TestHealthReport:
    """Tests for self-awareness health reporting."""

    def test_get_health_report(self, sa):
        report = sa.get_health_report()
        assert "index_fresh" in report
        assert "index_chunk_count" in report
        assert "skill_count" in report
        assert "agent_count" in report
        assert "fix_stats" in report
        assert report["skill_count"] == 3
        assert report["agent_count"] >= 2
        assert report["index_chunk_count"] > 0


# ---------------------------------------------------------------------------
# Natural language query tests
# ---------------------------------------------------------------------------

class TestQuery:
    """Tests for the natural language query interface."""

    def test_query_skills(self, sa):
        result = sa.query("what skills do you have?")
        assert "answer" in result
        assert "sources" in result
        assert "hello" in result["answer"]

    def test_query_skill_count(self, sa):
        result = sa.query("how many skills do you have?")
        assert "3" in result["answer"]

    def test_query_agents(self, sa):
        result = sa.query("what agents do you have?")
        assert "answer" in result
        assert "agent" in result["answer"].lower()

    def test_query_architecture(self, sa):
        result = sa.query("show me your architecture overview")
        assert "Architecture" in result["answer"]

    def test_query_fixes_empty(self, sa):
        result = sa.query("what fixes have you made?")
        assert "No fixes" in result["answer"]

    def test_query_fixes_with_history(self, sa):
        sa.record_fix(FixRecord(category="test_fix", description="A fix"))
        fix_id = sa.fix_memory.get_all()[0].fix_id
        sa.update_fix_outcome(fix_id, FixOutcome(success=True))

        result = sa.query("what fixes have you made?")
        assert "1" in result["answer"]

    def test_query_health(self, sa):
        result = sa.query("what is your health status?")
        assert "Index fresh" in result["answer"] or "index_fresh" in result["answer"].lower()

    def test_query_tests(self, sa):
        result = sa.query("how many modules have test coverage?")
        assert "answer" in result

    def test_query_untested(self, sa):
        result = sa.query("what modules are untested?")
        assert "answer" in result

    def test_query_fallback_code_search(self, sa):
        result = sa.query("how does the weather function work?")
        assert "answer" in result
        # Should find something via code search
        assert "sources" in result
