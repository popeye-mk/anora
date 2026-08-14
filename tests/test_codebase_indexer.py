"""Tests for anora_core.self_evolving.codebase_indexer.

Validates that the CodebaseIndexer can:
- Scan the real Anora codebase and extract meaningful chunks
- Parse skill definitions, class definitions, function definitions
- Build a searchable index (hash-based fallback, no ML model needed)
- Search the index and return relevant results
- Generate skill maps, agent maps, test coverage maps
- Detect codebase freshness changes
"""

import json
import os
import tempfile
import textwrap

import pytest

from anora_core.self_evolving.codebase_indexer import (
    AgentInfo,
    CodeChunk,
    CodebaseIndexer,
    SearchResult,
    SkillInfo,
    _SourceParser,
    _codebase_fingerprint,
    _detect_languages,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal fake project for testing."""
    # skills/example.py
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "example.py").write_text(textwrap.dedent('''\
        """Example skill module for testing."""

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
                "aliases": ["say hello", "hi there", "zeg hallo", "dis bonjour"],
            },
            {
                "name": "goodbye",
                "fn": skill_goodbye,
                "aliases": ["say goodbye", "bye", "tot ziens", "au revoir"],
            },
        ]
    '''), encoding="utf-8")

    # anora_core/agents/test_agent.py
    core_dir = tmp_path / "anora_core" / "agents"
    core_dir.mkdir(parents=True)
    (tmp_path / "anora_core" / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "test_agent.py").write_text(textwrap.dedent('''\
        """Test agent for unit testing."""

        from dataclasses import dataclass

        class FakeAgentContract:
            pass

        class TestAgent(FakeAgentContract):
            """A test agent that handles testing domain."""

            @property
            def name(self):
                return "test_agent"

            @property
            def capability(self):
                return type("Cap", (), {
                    "domains": ("testing", "validation"),
                    "priority": 5,
                })()

            def can_handle(self, ctx):
                return "test" in ctx.query.lower()

            def execute(self, ctx, plan=None):
                return {"body": "test result"}
    '''), encoding="utf-8")

    # tests/test_example.py
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_example.py").write_text(textwrap.dedent('''\
        """Tests for example skill."""

        from skills.example import skill_hello, skill_goodbye

        def test_hello_returns_greeting():
            result = skill_hello("", None)
            assert "Hello" in result

        def test_goodbye_returns_farewell():
            result = skill_goodbye("", None)
            assert "Goodbye" in result
    '''), encoding="utf-8")

    # Top-level file
    (tmp_path / "anora.py").write_text(textwrap.dedent('''\
        """Main Anora entry point."""

        import os
        import sys

        def main():
            """Start Anora."""
            print("Starting Anora...")
    '''), encoding="utf-8")

    return tmp_path


@pytest.fixture
def indexer(tmp_project, tmp_path):
    """Create a CodebaseIndexer for the fake project."""
    index_dir = str(tmp_path / "index_output")
    return CodebaseIndexer(
        project_root=str(tmp_project),
        index_dir=index_dir,
    )


# ---------------------------------------------------------------------------
# Source parser tests
# ---------------------------------------------------------------------------

class TestSourceParser:
    """Tests for the AST-based source parser."""

    def test_parse_module_docstring(self):
        source = '"""Module docstring."""\n\nimport os\n'
        parser = _SourceParser("test.py", source, "test.py")
        chunks = parser.parse()
        docs = [c for c in chunks if c.chunk_type == "module_doc"]
        assert len(docs) == 1
        assert "Module docstring" in docs[0].content

    def test_parse_function_definition(self):
        source = textwrap.dedent('''\
            def my_function(x, y):
                """Add two numbers."""
                return x + y
        ''')
        parser = _SourceParser("test.py", source, "test.py")
        chunks = parser.parse()
        funcs = [c for c in chunks if c.chunk_type == "function"]
        assert len(funcs) == 1
        assert funcs[0].name == "my_function"

    def test_parse_class_definition(self):
        source = textwrap.dedent('''\
            class MyClass:
                """A test class."""
                def method_one(self):
                    pass
                def method_two(self):
                    pass
        ''')
        parser = _SourceParser("test.py", source, "test.py")
        chunks = parser.parse()
        classes = [c for c in chunks if c.chunk_type == "class"]
        assert len(classes) == 1
        assert classes[0].name == "MyClass"
        methods = [c for c in chunks if c.chunk_type == "function" and c.parent == "MyClass"]
        assert len(methods) == 2

    def test_parse_test_function(self):
        source = textwrap.dedent('''\
            def test_something():
                assert True
        ''')
        parser = _SourceParser("tests/test_x.py", source, "tests/test_x.py")
        chunks = parser.parse()
        tests = [c for c in chunks if c.chunk_type == "test"]
        assert len(tests) == 1
        assert tests[0].name == "test_something"

    def test_parse_skills_list(self):
        source = textwrap.dedent('''\
            SKILLS = [
                {
                    "name": "joke",
                    "fn": skill_joke,
                    "aliases": ["tell me a joke", "vertel een mop"],
                },
            ]
        ''')
        parser = _SourceParser("skills/fun.py", source, "skills/fun.py")
        chunks = parser.parse()
        skill_defs = [c for c in chunks if c.chunk_type == "skill_def"]
        assert len(skill_defs) == 1
        skills = skill_defs[0].metadata.get("skills", [])
        assert len(skills) == 1
        assert skills[0]["name"] == "joke"
        assert "tell me a joke" in skills[0]["aliases"]

    def test_parse_imports(self):
        source = textwrap.dedent('''\
            import os
            import sys
            from pathlib import Path

            def func():
                pass
        ''')
        parser = _SourceParser("test.py", source, "test.py")
        chunks = parser.parse()
        imports = [c for c in chunks if c.chunk_type == "imports"]
        assert len(imports) == 1
        assert "import os" in imports[0].content

    def test_parse_syntax_error_skipped(self):
        source = "def broken(\n"
        parser = _SourceParser("bad.py", source, "bad.py")
        chunks = parser.parse()
        assert chunks == []

    def test_parse_agent_class(self):
        source = textwrap.dedent('''\
            class SafetyAgent(AgentContract):
                """Safety agent."""

                @property
                def name(self):
                    return "safety"

                @property
                def capability(self):
                    return AgentCapability(
                        domains=("emergency", "safety"),
                        priority=0,
                    )
        ''')
        parser = _SourceParser("agents/safety.py", source, "agents/safety.py")
        chunks = parser.parse()
        classes = [c for c in chunks if c.chunk_type == "class"]
        assert len(classes) == 1
        meta = classes[0].metadata
        assert meta.get("is_agent") is True
        assert meta.get("agent_name") == "safety"
        assert meta.get("domains") == ["emergency", "safety"]
        assert meta.get("priority") == 0


# ---------------------------------------------------------------------------
# Scanning tests
# ---------------------------------------------------------------------------

class TestCodebaseScanning:
    """Tests for scanning the fake project."""

    def test_scan_finds_skill_files(self, indexer):
        chunks = indexer.scan_codebase()
        skill_files = set(c.file_path for c in chunks if "skills/" in c.file_path)
        assert len(skill_files) >= 1
        assert any("example.py" in f for f in skill_files)

    def test_scan_finds_agent_files(self, indexer):
        chunks = indexer.scan_codebase()
        agent_files = set(c.file_path for c in chunks if "agents/" in c.file_path)
        assert len(agent_files) >= 1

    def test_scan_finds_test_files(self, indexer):
        chunks = indexer.scan_codebase()
        test_chunks = [c for c in chunks if c.chunk_type == "test"]
        assert len(test_chunks) >= 2  # test_hello + test_goodbye

    def test_scan_extracts_skill_definitions(self, indexer):
        chunks = indexer.scan_codebase()
        skill_defs = [c for c in chunks if c.chunk_type == "skill_def"]
        assert len(skill_defs) >= 1
        skills = skill_defs[0].metadata.get("skills", [])
        names = [s["name"] for s in skills]
        assert "hello" in names
        assert "goodbye" in names

    def test_scan_extracts_class_definitions(self, indexer):
        chunks = indexer.scan_codebase()
        classes = [c for c in chunks if c.chunk_type == "class"]
        class_names = [c.name for c in classes]
        assert "TestAgent" in class_names

    def test_scan_extracts_function_definitions(self, indexer):
        chunks = indexer.scan_codebase()
        funcs = [c for c in chunks if c.chunk_type == "function"]
        func_names = [c.name for c in funcs]
        assert "skill_hello" in func_names
        assert "skill_goodbye" in func_names

    def test_scan_finds_top_level_files(self, indexer):
        chunks = indexer.scan_codebase()
        top_files = set(c.file_path for c in chunks if "/" not in c.file_path)
        assert any("anora.py" in f for f in top_files)

    def test_scan_returns_nonempty(self, indexer):
        chunks = indexer.scan_codebase()
        assert len(chunks) > 0


# ---------------------------------------------------------------------------
# Indexing tests
# ---------------------------------------------------------------------------

class TestCodebaseIndexing:
    """Tests for building the FAISS/numpy index."""

    def test_build_index_creates_metadata_file(self, indexer):
        chunks = indexer.scan_codebase()
        result = indexer.build_index(chunks)
        assert result is True
        assert os.path.exists(indexer._meta_path)

    def test_build_index_creates_state_file(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        assert os.path.exists(indexer._state_path)
        with open(indexer._state_path, "r") as f:
            state = json.load(f)
        assert "fingerprint" in state
        assert state["chunk_count"] == len(chunks)

    def test_build_index_creates_index_file(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        # Either .faiss or .npy should exist
        has_faiss = os.path.exists(indexer._index_path)
        has_npy = os.path.exists(indexer._index_path.replace(".faiss", ".npy"))
        assert has_faiss or has_npy

    def test_build_index_empty_chunks_returns_false(self, indexer):
        result = indexer.build_index([])
        assert result is False

    def test_metadata_round_trip(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        with open(indexer._meta_path, "r") as f:
            metadata = json.load(f)
        assert len(metadata) == len(chunks)
        # Verify round-trip
        restored = CodeChunk.from_dict(metadata[0])
        assert restored.file_path == chunks[0].file_path
        assert restored.chunk_type == chunks[0].chunk_type


# ---------------------------------------------------------------------------
# Search tests
# ---------------------------------------------------------------------------

class TestCodebaseSearch:
    """Tests for searching the indexed codebase."""

    def test_search_finds_relevant_code(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("hello greeting skill")
        assert len(results) > 0
        # At least one result should be from the example skill
        found = any("example" in r.chunk.file_path for r in results)
        assert found, f"Expected example.py in results: {[r.chunk.file_path for r in results]}"

    def test_search_filter_by_chunk_type(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("test", chunk_types=["test"])
        assert len(results) > 0
        for r in results:
            assert r.chunk.chunk_type == "test"

    def test_search_empty_query_returns_empty(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("")
        assert results == []

    def test_search_no_index_returns_empty(self, indexer):
        results = indexer.search("anything")
        assert results == []

    def test_search_results_have_scores(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("function")
        for r in results:
            assert isinstance(r.score, float)

    def test_search_respects_top_k(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("skill", top_k=2)
        assert len(results) <= 2


# ---------------------------------------------------------------------------
# Structured query tests
# ---------------------------------------------------------------------------

class TestStructuredQueries:
    """Tests for skill map, agent map, test coverage."""

    def test_get_skill_map_complete(self, indexer):
        indexer.scan_codebase()
        skill_map = indexer.get_skill_map()
        assert "hello" in skill_map
        assert "goodbye" in skill_map
        hello = skill_map["hello"]
        assert hello.function_name == "skill_hello"
        assert "say hello" in hello.aliases

    def test_get_skill_map_detects_languages(self, indexer):
        indexer.scan_codebase()
        skill_map = indexer.get_skill_map()
        hello = skill_map["hello"]
        # Should detect nl (zeg hallo) and fr (dis bonjour)
        assert "nl" in hello.languages or "en" in hello.languages

    def test_get_agent_map_complete(self, indexer):
        indexer.scan_codebase()
        agent_map = indexer.get_agent_map()
        # TestAgent should be detected (has "Agent" in name)
        assert len(agent_map) >= 1

    def test_get_test_coverage_map(self, indexer):
        indexer.scan_codebase()
        coverage = indexer.get_test_coverage_map()
        # test_example.py should cover skills/example.py
        assert len(coverage) >= 1

    def test_get_architecture_summary(self, indexer):
        indexer.scan_codebase()
        summary = indexer.get_architecture_summary()
        assert "Anora Architecture Summary" in summary
        assert "Skills" in summary
        assert "Agents" in summary
        assert "File Counts" in summary


# ---------------------------------------------------------------------------
# Freshness tests
# ---------------------------------------------------------------------------

class TestFreshness:
    """Tests for codebase change detection."""

    def test_is_fresh_no_index(self, indexer):
        assert indexer.is_fresh() is False

    def test_is_fresh_after_build(self, indexer):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        assert indexer.is_fresh() is True

    def test_is_fresh_detects_changes(self, indexer, tmp_project):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        assert indexer.is_fresh() is True

        # Modify a file
        new_file = tmp_project / "skills" / "new_skill.py"
        new_file.write_text("def skill_new(args, speaker): return 'new'", encoding="utf-8")

        assert indexer.is_fresh() is False

    def test_rebuild_if_stale(self, indexer, tmp_project):
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)

        # Modify a file
        new_file = tmp_project / "skills" / "another.py"
        new_file.write_text("def skill_another(args, speaker): return 'x'", encoding="utf-8")

        result = indexer.rebuild_if_stale()
        assert result is True
        assert indexer.is_fresh() is True


# ---------------------------------------------------------------------------
# Data structure tests
# ---------------------------------------------------------------------------

class TestDataStructures:
    """Tests for CodeChunk, SkillInfo, AgentInfo."""

    def test_code_chunk_to_dict_round_trip(self):
        chunk = CodeChunk(
            file_path="test.py",
            chunk_type="function",
            name="my_func",
            content="def my_func(): pass",
            line_start=1,
            line_end=1,
            parent="MyClass",
            metadata={"key": "value"},
        )
        d = chunk.to_dict()
        restored = CodeChunk.from_dict(d)
        assert restored.file_path == chunk.file_path
        assert restored.name == chunk.name
        assert restored.parent == chunk.parent

    def test_code_chunk_embedding_text(self):
        chunk = CodeChunk(
            file_path="skills/hello.py",
            chunk_type="function",
            name="skill_hello",
            content="def skill_hello(): return 'hi'",
            line_start=1,
            line_end=1,
        )
        text = chunk.embedding_text
        assert "[function]" in text
        assert "skill_hello" in text
        assert "skills/hello.py" in text

    def test_skill_info_to_dict(self):
        info = SkillInfo(
            name="hello",
            function_name="skill_hello",
            file_path="skills/hello.py",
            line_number=10,
            aliases=["hi", "hello"],
            languages=["en"],
        )
        d = info.to_dict()
        assert d["name"] == "hello"
        assert d["aliases"] == ["hi", "hello"]

    def test_agent_info_to_dict(self):
        info = AgentInfo(
            name="safety",
            class_name="SafetyAgent",
            file_path="agents/safety.py",
            domains=["emergency", "safety"],
            priority=0,
        )
        d = info.to_dict()
        assert d["priority"] == 0
        assert "emergency" in d["domains"]


# ---------------------------------------------------------------------------
# Language detection tests
# ---------------------------------------------------------------------------

class TestLanguageDetection:
    """Tests for alias language detection."""

    def test_detect_english(self):
        langs = _detect_languages(["say hello", "tell me a joke"])
        assert "en" in langs

    def test_detect_dutch(self):
        langs = _detect_languages(["zeg hallo", "toon mijn medicijn"])
        assert "nl" in langs

    def test_detect_french(self):
        langs = _detect_languages(["dis bonjour", "ajouter médicament"])
        assert "fr" in langs

    def test_detect_multilingual(self):
        langs = _detect_languages(["say hello", "toon mijn lijst", "ajouter médicament"])
        assert len(langs) >= 2  # At least en + one other


# ---------------------------------------------------------------------------
# Fingerprint tests
# ---------------------------------------------------------------------------

class TestFingerprint:
    """Tests for codebase fingerprinting."""

    def test_fingerprint_deterministic(self, tmp_project):
        fp1 = _codebase_fingerprint(str(tmp_project))
        fp2 = _codebase_fingerprint(str(tmp_project))
        assert fp1 == fp2

    def test_fingerprint_changes_on_file_add(self, tmp_project):
        fp1 = _codebase_fingerprint(str(tmp_project))
        (tmp_project / "new_file.py").write_text("x = 1", encoding="utf-8")
        fp2 = _codebase_fingerprint(str(tmp_project))
        assert fp1 != fp2
