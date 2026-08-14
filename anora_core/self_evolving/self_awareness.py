"""Self-Awareness — unified interface for Anora's self-knowledge.

Combines the codebase index and fix memory into a single query interface
that other components (diagnosis, repair, user queries) can use.

Example::

    sa = SelfAwareness("/path/to/anora")
    sa.ensure_index()
    skills = sa.what_skills_exist()
    agents = sa.what_agents_exist()
    results = sa.find_code("how does the coordinator route requests?")
    fixes = sa.find_similar_past_fixes("import error in test_skill_care")
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.codebase_indexer import (
    AgentInfo,
    CodebaseIndexer,
    SearchResult,
    SkillInfo,
)
from anora_core.self_evolving.fix_memory import (
    FixMemory,
    FixOutcome,
    FixRecord,
)

_log = logging.getLogger(__name__)


class SelfAwareness:
    """Unified interface for Anora's self-knowledge.

    Combines codebase index + fix memory into a single query interface
    that other components (diagnosis, repair) can use.
    """

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        model_name: str = "paraphrase-multilingual-MiniLM-L12-v2",
    ):
        self._project_root = project_root
        self._data_dir = data_dir
        self._indexer = CodebaseIndexer(
            project_root=project_root,
            index_dir=data_dir,
            model_name=model_name,
        )
        self._fix_memory = FixMemory(
            history_path=os.path.join(data_dir, "fix_history.json"),
        )

    # ------------------------------------------------------------------
    # Index management
    # ------------------------------------------------------------------

    def ensure_index(self) -> bool:
        """Build or refresh the codebase index if needed.

        Returns True if the index is now available and fresh.
        """
        return self._indexer.rebuild_if_stale()

    def force_rebuild(self) -> bool:
        """Force a full index rebuild regardless of freshness."""
        chunks = self._indexer.scan_codebase()
        return self._indexer.build_index(chunks)

    # ------------------------------------------------------------------
    # Skill queries
    # ------------------------------------------------------------------

    def what_skills_exist(self) -> Dict[str, SkillInfo]:
        """List all registered skills with metadata.

        Returns a dict mapping skill name to SkillInfo with:
        function name, file path, line number, aliases, languages.
        """
        return self._indexer.get_skill_map()

    def find_skill(self, name_or_alias: str) -> Optional[SkillInfo]:
        """Find a skill by name or alias."""
        skills = self.what_skills_exist()
        # Direct name match
        if name_or_alias in skills:
            return skills[name_or_alias]
        # Alias search
        lower = name_or_alias.lower().strip()
        for skill in skills.values():
            if lower in [a.lower() for a in skill.aliases]:
                return skill
        return None

    # ------------------------------------------------------------------
    # Agent queries
    # ------------------------------------------------------------------

    def what_agents_exist(self) -> Dict[str, AgentInfo]:
        """List all agents with domains and priorities.

        Returns a dict mapping agent name to AgentInfo with:
        class name, file path, domains, priority, collaborations.
        """
        return self._indexer.get_agent_map()

    def find_agent_for_domain(self, domain: str) -> Optional[AgentInfo]:
        """Find the agent responsible for a given domain."""
        agents = self.what_agents_exist()
        lower = domain.lower().strip()
        for agent in agents.values():
            if lower in [d.lower() for d in agent.domains]:
                return agent
        return None

    # ------------------------------------------------------------------
    # Test coverage queries
    # ------------------------------------------------------------------

    def what_tests_cover(self, module_path: str) -> List[str]:
        """Find tests that cover a given module.

        Args:
            module_path: Relative path like "anora_core/agents/coordinator.py"

        Returns:
            List of test file paths that reference this module.
        """
        coverage = self._indexer.get_test_coverage_map()
        # Try exact match first
        if module_path in coverage:
            return coverage[module_path]
        # Try partial match
        for src, tests in coverage.items():
            if module_path in src or src.endswith(module_path):
                return tests
        return []

    def get_untested_modules(self) -> List[str]:
        """Find modules that have no test coverage."""
        coverage = self._indexer.get_test_coverage_map()
        chunks = self._indexer._chunks or self._indexer._load_chunks()

        # All source files (excluding tests themselves)
        source_files = set(
            c.file_path for c in chunks
            if c.chunk_type in ("class", "function", "module_doc")
            and "tests/" not in c.file_path
            and "scripts/" not in c.file_path
        )

        covered = set(coverage.keys())
        return sorted(source_files - covered)

    # ------------------------------------------------------------------
    # Code search
    # ------------------------------------------------------------------

    def find_code(
        self,
        description: str,
        top_k: int = 5,
        chunk_types: Optional[List[str]] = None,
    ) -> List[SearchResult]:
        """Find code matching a natural language description.

        Args:
            description: What you're looking for, e.g.
                "how does the coordinator route requests?"
            top_k: Number of results.
            chunk_types: Optional filter (e.g. ["function", "class"]).

        Returns:
            List of SearchResult with chunk and score.
        """
        return self._indexer.search(description, top_k=top_k, chunk_types=chunk_types)

    # ------------------------------------------------------------------
    # Fix memory queries
    # ------------------------------------------------------------------

    @property
    def fix_memory(self) -> FixMemory:
        """Direct access to the fix memory for recording/updating fixes."""
        return self._fix_memory

    def find_similar_past_fixes(
        self,
        problem: str,
        top_k: int = 5,
    ) -> List[FixRecord]:
        """Find past fixes for similar problems."""
        return self._fix_memory.search_similar_fixes(problem, top_k=top_k)

    def record_fix(self, fix: FixRecord) -> str:
        """Record a new fix attempt. Returns fix_id."""
        return self._fix_memory.record_fix(fix)

    def update_fix_outcome(self, fix_id: str, outcome: FixOutcome) -> bool:
        """Update a fix with its validation outcome."""
        return self._fix_memory.update_outcome(fix_id, outcome)

    # ------------------------------------------------------------------
    # Architecture overview
    # ------------------------------------------------------------------

    def get_architecture(self) -> str:
        """Return a text summary of Anora's architecture."""
        return self._indexer.get_architecture_summary()

    # ------------------------------------------------------------------
    # Health report
    # ------------------------------------------------------------------

    def get_health_report(self) -> Dict[str, Any]:
        """Return self-awareness health: index freshness, fix stats, etc."""
        index_fresh = self._indexer.is_fresh()
        fix_stats = self._fix_memory.get_stats()

        # Count indexed items
        chunks = self._indexer._chunks or self._indexer._load_chunks()
        chunk_count = len(chunks)
        skill_count = len(self.what_skills_exist())
        agent_count = len(self.what_agents_exist())

        return {
            "index_fresh": index_fresh,
            "index_chunk_count": chunk_count,
            "skill_count": skill_count,
            "agent_count": agent_count,
            "fix_stats": fix_stats,
            "data_dir": self._data_dir,
            "project_root": self._project_root,
        }

    # ------------------------------------------------------------------
    # Natural language query (convenience)
    # ------------------------------------------------------------------

    def query(self, question: str) -> Dict[str, Any]:
        """Answer a question about Anora's own codebase/history.

        This is a convenience method that tries to classify the question
        and route it to the appropriate sub-query. For Phase 1, it uses
        simple keyword matching. Phase 2+ can use LLM classification.

        Returns a dict with 'answer' (str) and 'sources' (list).
        """
        q = question.lower().strip()

        # Skill queries
        if any(kw in q for kw in ["skill", "skills", "what can you do"]):
            skills = self.what_skills_exist()
            if "how many" in q or "count" in q:
                return {
                    "answer": f"I have {len(skills)} registered skills.",
                    "sources": ["codebase_index"],
                }
            lines = [f"I have {len(skills)} skills:"]
            for name, info in sorted(skills.items()):
                lines.append(f"  - {name} in {info.file_path}")
            return {
                "answer": "\n".join(lines),
                "sources": ["codebase_index"],
            }

        # Agent queries
        if any(kw in q for kw in ["agent", "agents", "who handles"]):
            agents = self.what_agents_exist()
            if "how many" in q or "count" in q:
                return {
                    "answer": f"I have {len(agents)} agents.",
                    "sources": ["codebase_index"],
                }
            lines = [f"I have {len(agents)} agents:"]
            for name, info in sorted(agents.items()):
                domains = ", ".join(info.domains) if info.domains else "general"
                lines.append(f"  - {name} [{domains}] priority={info.priority}")
            return {
                "answer": "\n".join(lines),
                "sources": ["codebase_index"],
            }

        # Test coverage queries
        if any(kw in q for kw in ["test", "tests", "coverage", "tested"]):
            if "untested" in q or "not tested" in q or "no test" in q:
                untested = self.get_untested_modules()
                return {
                    "answer": f"{len(untested)} modules without tests:\n"
                              + "\n".join(f"  - {m}" for m in untested[:20]),
                    "sources": ["codebase_index"],
                }
            coverage = self._indexer.get_test_coverage_map()
            return {
                "answer": f"{len(coverage)} modules have test coverage.",
                "sources": ["codebase_index"],
            }

        # Architecture queries
        if any(kw in q for kw in ["architecture", "structure", "overview", "how do you work"]):
            return {
                "answer": self.get_architecture(),
                "sources": ["codebase_index"],
            }

        # Fix history queries
        if any(kw in q for kw in ["fix", "fixes", "repair", "fixed"]):
            stats = self._fix_memory.get_stats()
            total = stats["total_fixes"]
            if total == 0:
                return {
                    "answer": "No fixes recorded yet.",
                    "sources": ["fix_memory"],
                }
            return {
                "answer": (
                    f"Fix history: {total} total fixes, "
                    f"{stats['successful']} successful, "
                    f"{stats['failed']} failed, "
                    f"success rate: {stats['success_rate']:.0%}"
                ),
                "sources": ["fix_memory"],
            }

        # Health queries
        if any(kw in q for kw in ["health", "status", "how are you"]):
            report = self.get_health_report()
            return {
                "answer": (
                    f"Self-awareness status:\n"
                    f"  Index fresh: {report['index_fresh']}\n"
                    f"  Indexed chunks: {report['index_chunk_count']}\n"
                    f"  Skills: {report['skill_count']}\n"
                    f"  Agents: {report['agent_count']}\n"
                    f"  Total fixes: {report['fix_stats']['total_fixes']}"
                ),
                "sources": ["self_awareness"],
            }

        # Default: semantic code search
        results = self.find_code(question, top_k=3)
        if results:
            lines = [f"Found {len(results)} relevant code sections:"]
            for r in results:
                lines.append(
                    f"  - [{r.chunk.chunk_type}] {r.chunk.name} "
                    f"in {r.chunk.file_path}:{r.chunk.line_start} "
                    f"(score: {r.score:.3f})"
                )
            return {
                "answer": "\n".join(lines),
                "sources": ["codebase_index"],
            }

        return {
            "answer": "I couldn't find relevant information about that in my codebase.",
            "sources": [],
        }
