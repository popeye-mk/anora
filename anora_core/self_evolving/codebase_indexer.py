"""Codebase Indexer — parses Anora's own source code into a FAISS index.

Scans Python files across the project, extracts meaningful code chunks
(functions, classes, skill definitions, tests, docstrings), embeds them
with the same sentence-transformers model used for memory, and stores
them in a dedicated FAISS index for semantic search.

This gives Anora *self-awareness*: she can answer questions about her
own architecture, skills, agents, and test coverage.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class CodeChunk:
    """A meaningful fragment of source code extracted from the codebase."""

    file_path: str
    chunk_type: str  # module_doc, class, function, skill_def, test, imports
    name: str
    content: str
    line_start: int
    line_end: int
    parent: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CodeChunk":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def embedding_text(self) -> str:
        """Text used for embedding — combines type, name, path, and content."""
        parts = [f"[{self.chunk_type}]"]
        if self.parent:
            parts.append(f"{self.parent}.{self.name}")
        else:
            parts.append(self.name)
        parts.append(f"in {self.file_path}")
        content_preview = self.content[:1500]
        parts.append(content_preview)
        return " ".join(parts)


@dataclass
class SearchResult:
    """A search hit from the codebase index."""

    chunk: CodeChunk
    score: float


@dataclass
class SkillInfo:
    """Structured information about a registered skill."""

    name: str
    function_name: str
    file_path: str
    line_number: int
    aliases: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentInfo:
    """Structured information about a registered agent."""

    name: str
    class_name: str
    file_path: str
    domains: List[str] = field(default_factory=list)
    priority: int = 100
    collaborations: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_SKIP_DIRS = frozenset({
    "__pycache__", ".git", ".github", ".vscode", "node_modules",
    "OllamaApp", "OllamaData", "assets", "desktop", "data",
    "ollama", "plans", "docs", "languages",
})

_SKIP_FILES = frozenset({
    "__init__.py",
})

_MAX_CHUNK_CHARS = 2000

# Dutch / French indicator words for language detection in aliases
_NL_INDICATORS = frozenset({
    "wat", "wie", "waar", "wanneer", "hoe", "mijn", "toon", "verwijder",
    "voeg", "stel", "controleer", "lijst", "zoek", "is", "de", "het",
    "een", "van", "voor", "medicijn", "noodcontact", "vuilnis",
})
_FR_INDICATORS = frozenset({
    "quel", "qui", "quoi", "quand", "comment", "mon", "ma", "mes",
    "ajouter", "supprimer", "lister", "vérifier", "chercher", "est",
    "le", "la", "les", "un", "une", "de", "pour", "médicament",
    "urgence", "poubelle",
})


def _detect_languages(aliases: List[str]) -> List[str]:
    """Detect which languages are represented in a list of aliases."""
    langs = set()
    for alias in aliases:
        tokens = set(alias.lower().split())
        if tokens & _NL_INDICATORS:
            langs.add("nl")
        if tokens & _FR_INDICATORS:
            langs.add("fr")
        # Default: if it has ASCII-only words, assume English
        if all(ord(c) < 128 for c in alias):
            langs.add("en")
    return sorted(langs) if langs else ["en"]


# ---------------------------------------------------------------------------
# AST-based code parser
# ---------------------------------------------------------------------------


class _SourceParser:
    """Extract meaningful code chunks from a Python source file using AST."""

    def __init__(self, file_path: str, source: str, rel_path: str):
        self._file_path = file_path
        self._source = source
        self._rel_path = rel_path
        self._lines = source.splitlines()

    def parse(self) -> List[CodeChunk]:
        chunks: List[CodeChunk] = []

        try:
            tree = ast.parse(self._source, filename=self._file_path)
        except SyntaxError:
            _log.debug("Syntax error parsing %s, skipping", self._rel_path)
            return chunks

        # Module docstring
        doc = ast.get_docstring(tree)
        if doc:
            chunks.append(CodeChunk(
                file_path=self._rel_path,
                chunk_type="module_doc",
                name=Path(self._rel_path).stem,
                content=doc,
                line_start=1,
                line_end=min(len(self._lines), doc.count("\n") + 3),
            ))

        # Top-level imports block
        import_lines = self._extract_imports(tree)
        if import_lines:
            chunks.append(CodeChunk(
                file_path=self._rel_path,
                chunk_type="imports",
                name=f"{Path(self._rel_path).stem}_imports",
                content="\n".join(import_lines),
                line_start=1,
                line_end=len(import_lines),
            ))

        # Walk top-level nodes
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef):
                chunks.extend(self._parse_class(node))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                chunks.append(self._parse_function(node, parent=""))
            elif isinstance(node, ast.Assign):
                skill_chunk = self._parse_skills_assignment(node)
                if skill_chunk:
                    chunks.append(skill_chunk)

        return chunks

    def _extract_imports(self, tree: ast.Module) -> List[str]:
        lines: List[str] = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                start = node.lineno - 1
                end = getattr(node, "end_lineno", node.lineno)
                for i in range(start, min(end, len(self._lines))):
                    lines.append(self._lines[i])
        return lines

    def _parse_class(self, node: ast.ClassDef) -> List[CodeChunk]:
        chunks: List[CodeChunk] = []
        class_name = node.name
        start = node.lineno
        end = getattr(node, "end_lineno", start)

        doc = ast.get_docstring(node) or ""
        bases = []
        for b in node.bases:
            if hasattr(b, "lineno"):
                bases.append(self._get_source_range(
                    b.lineno, getattr(b, "end_lineno", b.lineno)
                ))
        base_str = ", ".join(b.strip() for b in bases) if bases else ""

        summary_parts = [f"class {class_name}"]
        if base_str:
            summary_parts[0] += f"({base_str})"
        if doc:
            summary_parts.append(doc[:500])

        metadata: Dict[str, Any] = {"bases": base_str}
        if "AgentContract" in base_str or "Agent" in class_name:
            metadata["is_agent"] = True
            metadata.update(self._extract_agent_metadata(node))

        chunks.append(CodeChunk(
            file_path=self._rel_path,
            chunk_type="class",
            name=class_name,
            content="\n".join(summary_parts)[:_MAX_CHUNK_CHARS],
            line_start=start,
            line_end=end,
            metadata=metadata,
        ))

        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                chunks.append(self._parse_function(child, parent=class_name))

        return chunks

    def _parse_function(self, node: ast.FunctionDef, parent: str) -> CodeChunk:
        start = node.lineno
        end = getattr(node, "end_lineno", start)
        source = self._get_source_range(start, end)
        name = node.name

        chunk_type = "function"
        metadata: Dict[str, Any] = {}

        if name.startswith("test_"):
            chunk_type = "test"
            metadata["test_name"] = name
        elif name.startswith("skill_"):
            metadata["is_skill_fn"] = True

        content = source[:_MAX_CHUNK_CHARS]

        return CodeChunk(
            file_path=self._rel_path,
            chunk_type=chunk_type,
            name=name,
            content=content,
            line_start=start,
            line_end=end,
            parent=parent,
            metadata=metadata,
        )

    def _parse_skills_assignment(self, node: ast.Assign) -> Optional[CodeChunk]:
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "SKILLS":
                start = node.lineno
                end = getattr(node, "end_lineno", start)
                source = self._get_source_range(start, end)
                skills_info = self._extract_skills_list(node.value)

                return CodeChunk(
                    file_path=self._rel_path,
                    chunk_type="skill_def",
                    name="SKILLS",
                    content=source[:_MAX_CHUNK_CHARS],
                    line_start=start,
                    line_end=end,
                    metadata={"skills": skills_info},
                )
        return None

    def _extract_skills_list(self, node: ast.expr) -> List[Dict[str, Any]]:
        skills: List[Dict[str, Any]] = []
        if not isinstance(node, ast.List):
            return skills

        for elt in node.elts:
            if not isinstance(elt, ast.Dict):
                continue
            info: Dict[str, Any] = {}
            for key_node, val_node in zip(elt.keys, elt.values):
                if not isinstance(key_node, ast.Constant):
                    continue
                key_str = str(key_node.value)
                if key_str == "name" and isinstance(val_node, ast.Constant):
                    info["name"] = str(val_node.value)
                elif key_str == "fn" and isinstance(val_node, ast.Name):
                    info["fn"] = val_node.id
                elif key_str == "aliases" and isinstance(val_node, ast.List):
                    aliases = []
                    for a in val_node.elts:
                        if isinstance(a, ast.Constant):
                            aliases.append(str(a.value))
                    info["aliases"] = aliases
            if info.get("name"):
                skills.append(info)

        return skills

    def _extract_agent_metadata(self, node: ast.ClassDef) -> Dict[str, Any]:
        meta: Dict[str, Any] = {}
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if child.name == "capability":
                for sub in ast.walk(child):
                    if isinstance(sub, ast.keyword):
                        if sub.arg == "domains" and isinstance(sub.value, ast.Tuple):
                            domains = []
                            for elt in sub.value.elts:
                                if isinstance(elt, ast.Constant):
                                    domains.append(str(elt.value))
                            meta["domains"] = domains
                        elif sub.arg == "priority" and isinstance(sub.value, ast.Constant):
                            meta["priority"] = int(sub.value.value)
            elif child.name == "name":
                for sub in ast.walk(child):
                    if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Constant):
                        meta["agent_name"] = str(sub.value.value)
        return meta

    def _get_source_range(self, start: int, end: int) -> str:
        s = max(0, start - 1)
        e = min(len(self._lines), end)
        return "\n".join(self._lines[s:e])


# ---------------------------------------------------------------------------
# Codebase fingerprinting
# ---------------------------------------------------------------------------


def _codebase_fingerprint(project_root: str) -> str:
    """Compute a stable fingerprint of all Python files in the project."""
    entries: List[str] = []
    root = Path(project_root)

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        rel_dir = Path(dirpath).relative_to(root)

        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            fpath = Path(dirpath) / fname
            try:
                mtime = os.path.getmtime(fpath)
                rel = str(rel_dir / fname).replace("\\", "/")
                entries.append(f"{rel}:{mtime:.6f}")
            except OSError:
                continue

    payload = "\n".join(entries)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# CodebaseIndexer
# ---------------------------------------------------------------------------


class CodebaseIndexer:
    """Parses Anora's own codebase and indexes it into FAISS for self-awareness.

    Usage::

        indexer = CodebaseIndexer("/path/to/anora", "data/self_evolving")
        chunks = indexer.scan_codebase()
        indexer.build_index(chunks)
        results = indexer.search("how does the coordinator route requests?")
    """

    def __init__(
        self,
        project_root: str,
        index_dir: str = "data/self_evolving",
        model_name: str = "paraphrase-multilingual-MiniLM-L12-v2",
    ):
        self._project_root = str(project_root)
        self._index_dir = str(index_dir)
        self._model_name = model_name
        self._index_path = os.path.join(self._index_dir, "codebase_index.faiss")
        self._meta_path = os.path.join(self._index_dir, "codebase_index_metadata.json")
        self._state_path = os.path.join(self._index_dir, "codebase_index_state.json")

        self._chunks: Optional[List[CodeChunk]] = None
        self._skill_map: Optional[Dict[str, SkillInfo]] = None
        self._agent_map: Optional[Dict[str, AgentInfo]] = None

    # ------------------------------------------------------------------
    # Scanning
    # ------------------------------------------------------------------

    def scan_codebase(self) -> List[CodeChunk]:
        """Walk the project tree and extract meaningful code chunks."""
        chunks: List[CodeChunk] = []
        root = Path(self._project_root)

        scan_dirs = ["skills", "anora_core", "tests", "scripts", "anora_services"]

        # Top-level .py files
        for fname in sorted(os.listdir(root)):
            if fname.endswith(".py") and fname not in _SKIP_FILES:
                fpath = root / fname
                if fpath.is_file():
                    chunks.extend(self._scan_file(fpath, fname))

        for scan_dir in scan_dirs:
            dir_path = root / scan_dir
            if not dir_path.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(dir_path):
                dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
                for fname in sorted(filenames):
                    if not fname.endswith(".py"):
                        continue
                    fpath = Path(dirpath) / fname
                    rel = str(fpath.relative_to(root)).replace("\\", "/")
                    chunks.extend(self._scan_file(fpath, rel))

        self._chunks = chunks
        # Reset cached maps since chunks changed
        self._skill_map = None
        self._agent_map = None
        _log.info(
            "Scanned codebase: %d chunks from %d files",
            len(chunks),
            len(set(c.file_path for c in chunks)),
        )
        return chunks

    def _scan_file(self, fpath: Path, rel_path: str) -> List[CodeChunk]:
        try:
            source = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []

        if source.startswith("\ufeff"):
            source = source[1:]

        parser = _SourceParser(str(fpath), source, rel_path)
        return parser.parse()

    # ------------------------------------------------------------------
    # Indexing
    # ------------------------------------------------------------------

    def build_index(self, chunks: Optional[List[CodeChunk]] = None) -> bool:
        """Embed all chunks and save to FAISS index.

        Returns True on success, False on failure.
        """
        if chunks is None:
            chunks = self._chunks or self.scan_codebase()

        if not chunks:
            _log.warning("No code chunks to index")
            return False

        try:
            import numpy as np
        except ImportError:
            _log.error("numpy not available for indexing")
            return False

        try:
            import faiss as _faiss
        except ImportError:
            _faiss = None

        model = self._get_model()
        if model is None:
            _log.warning("Embedding model not available, using hash fallback")
            return self._build_hash_index(chunks)

        try:
            os.makedirs(self._index_dir, exist_ok=True)

            texts = [c.embedding_text for c in chunks]

            _log.info("Encoding %d code chunks...", len(texts))
            t0 = time.perf_counter()
            vectors = model.encode(
                texts,
                convert_to_numpy=True,
                normalize_embeddings=True,
                batch_size=64,
                show_progress_bar=False,
            )
            elapsed = time.perf_counter() - t0
            _log.info("Encoded %d chunks in %.1fs", len(texts), elapsed)

            if _faiss is not None:
                embed_dim = vectors.shape[1]
                index = _faiss.IndexFlatIP(embed_dim)
                index.add(vectors.astype("float32"))
                _faiss.write_index(index, self._index_path)
            else:
                np.save(self._index_path.replace(".faiss", ".npy"), vectors)

            metadata = [c.to_dict() for c in chunks]
            with open(self._meta_path, "w", encoding="utf-8") as f:
                json.dump(metadata, f, ensure_ascii=False, indent=2)

            fingerprint = _codebase_fingerprint(self._project_root)
            state = {
                "fingerprint": fingerprint,
                "model_name": self._model_name,
                "chunk_count": len(chunks),
                "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "faiss_available": _faiss is not None,
            }
            with open(self._state_path, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2)

            self._chunks = chunks
            _log.info(
                "Codebase index built: %d chunks, saved to %s",
                len(chunks), self._index_path,
            )
            return True

        except Exception as exc:
            _log.error("Failed to build codebase index: %s", exc)
            return False

    def _build_hash_index(self, chunks: List[CodeChunk]) -> bool:
        """Fallback index using hash-based embeddings (no ML model needed)."""
        try:
            import numpy as np
        except ImportError:
            return False

        os.makedirs(self._index_dir, exist_ok=True)
        dim = 256
        vectors = []
        for c in chunks:
            vec = self._hash_embedding(c.embedding_text, dim)
            vectors.append(vec)

        matrix = np.vstack(vectors).astype("float32")
        np.save(self._index_path.replace(".faiss", ".npy"), matrix)

        metadata = [c.to_dict() for c in chunks]
        with open(self._meta_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)

        fingerprint = _codebase_fingerprint(self._project_root)
        state = {
            "fingerprint": fingerprint,
            "model_name": "hash-fallback",
            "chunk_count": len(chunks),
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "faiss_available": False,
        }
        with open(self._state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

        self._chunks = chunks
        return True

    @staticmethod
    def _hash_embedding(text: str, dim: int = 256):
        """Deterministic bag-of-words embedding fallback.

        Splits snake_case identifiers into their parts so code tokens
        match natural-language queries: "skill_hello" also counts as
        "skill" and "hello" — otherwise a query like "hello greeting
        skill" can't rank a file full of skill_hello/skill_goodbye.
        """
        import numpy as np

        vec = np.zeros(dim, dtype="float32")
        tokens = re.findall(r"[a-z0-9_]+", text.lower())
        expanded = []
        for token in tokens:
            expanded.append(token)
            if "_" in token:
                expanded.extend(p for p in token.split("_") if len(p) > 1)
        for token in expanded:
            idx = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim
            vec[idx] += 1.0
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        top_k: int = 5,
        chunk_types: Optional[List[str]] = None,
    ) -> List[SearchResult]:
        """Semantic search over the indexed codebase.

        Args:
            query: Natural language query about the codebase.
            top_k: Number of results to return.
            chunk_types: Optional filter by chunk type.

        Returns:
            List of SearchResult sorted by relevance (highest first).
        """
        if not query or not query.strip():
            return []

        metadata = self._load_metadata()
        if not metadata:
            _log.warning("No codebase index metadata found. Run build_index() first.")
            return []

        try:
            import numpy as np
        except ImportError:
            return []

        model = self._get_model()

        try:
            import faiss as _faiss
        except ImportError:
            _faiss = None

        # Determine how many raw results to fetch (over-fetch if filtering)
        fetch_k = top_k * 3 if chunk_types else top_k

        if _faiss is not None and os.path.exists(self._index_path):
            index = _faiss.read_index(self._index_path)
            # The query embedder MUST match the backend that BUILT the
            # index: a hash-built (256-dim) index queried with a 384-dim
            # sentence-transformer vector crashes ("shapes not aligned").
            expected_dim = int(index.d)
            qvec = None
            if model is not None:
                qvec = model.encode(
                    [query], convert_to_numpy=True, normalize_embeddings=True,
                ).astype("float32")
                if qvec.shape[-1] != expected_dim:
                    qvec = None  # index was built by a different backend
            if qvec is None:
                qvec = self._hash_embedding(query, dim=expected_dim).reshape(1, -1).astype("float32")

            k = min(fetch_k, index.ntotal)
            if k <= 0:
                return []
            distances, indices = index.search(qvec, k)
            raw_results = []
            for score, idx in zip(distances[0], indices[0]):
                if idx < 0 or idx >= len(metadata):
                    continue
                raw_results.append((float(score), metadata[int(idx)]))
        else:
            npy_path = self._index_path.replace(".faiss", ".npy")
            if not os.path.exists(npy_path):
                return []
            matrix = np.load(npy_path)
            expected_dim = int(matrix.shape[1]) if matrix.ndim == 2 else 256
            qvec = None
            if model is not None:
                qvec = model.encode(
                    [query], convert_to_numpy=True, normalize_embeddings=True,
                ).reshape(-1)
                if qvec.shape[-1] != expected_dim:
                    qvec = None  # index was built by a different backend
            if qvec is None:
                qvec = self._hash_embedding(query, dim=expected_dim)
            scores = np.dot(matrix.astype("float32"), qvec.astype("float32"))
            k = min(fetch_k, len(metadata))
            top_indices = np.argsort(-scores)[:k]
            raw_results = [(float(scores[i]), metadata[int(i)]) for i in top_indices]

        # Filter by chunk type and build results
        results: List[SearchResult] = []
        for score, meta_dict in raw_results:
            chunk = CodeChunk.from_dict(meta_dict)
            if chunk_types and chunk.chunk_type not in chunk_types:
                continue
            results.append(SearchResult(chunk=chunk, score=score))
            if len(results) >= top_k:
                break

        return results

    # ------------------------------------------------------------------
    # Structured queries
    # ------------------------------------------------------------------

    def get_skill_map(self) -> Dict[str, SkillInfo]:
        """Return structured map of all skills with locations."""
        if self._skill_map is not None:
            return self._skill_map

        chunks = self._chunks or self._load_chunks()
        skill_map: Dict[str, SkillInfo] = {}

        for chunk in chunks:
            if chunk.chunk_type == "skill_def" and "skills" in chunk.metadata:
                for skill_info in chunk.metadata["skills"]:
                    name = skill_info.get("name", "")
                    if not name:
                        continue
                    aliases = skill_info.get("aliases", [])
                    languages = _detect_languages(aliases)
                    skill_map[name] = SkillInfo(
                        name=name,
                        function_name=skill_info.get("fn", ""),
                        file_path=chunk.file_path,
                        line_number=chunk.line_start,
                        aliases=aliases,
                        languages=languages,
                    )

        self._skill_map = skill_map
        return skill_map

    def get_agent_map(self) -> Dict[str, AgentInfo]:
        """Return structured map of all agents with domains and priorities."""
        if self._agent_map is not None:
            return self._agent_map

        chunks = self._chunks or self._load_chunks()
        agent_map: Dict[str, AgentInfo] = {}

        for chunk in chunks:
            if chunk.chunk_type != "class":
                continue
            meta = chunk.metadata
            if not meta.get("is_agent"):
                continue

            agent_name = meta.get("agent_name", chunk.name)
            domains = meta.get("domains", [])
            priority = meta.get("priority", 100)

            agent_map[agent_name] = AgentInfo(
                name=agent_name,
                class_name=chunk.name,
                file_path=chunk.file_path,
                domains=domains,
                priority=priority,
            )

        self._agent_map = agent_map
        return agent_map

    def get_test_coverage_map(self) -> Dict[str, List[str]]:
        """Map: module_path -> list of test files that reference it."""
        chunks = self._chunks or self._load_chunks()
        coverage: Dict[str, List[str]] = {}

        # Collect test file imports
        test_imports: Dict[str, List[str]] = {}
        for chunk in chunks:
            if chunk.chunk_type == "imports" and "tests/" in chunk.file_path:
                imported = re.findall(r"(?:from|import)\s+([\w.]+)", chunk.content)
                test_imports[chunk.file_path] = imported

        # Use naming conventions: test_skill_care.py -> skills/care.py
        test_files = set(c.file_path for c in chunks if c.chunk_type == "test")
        source_files = [
            c for c in chunks
            if c.chunk_type in ("class", "function", "module_doc")
            and "tests/" not in c.file_path
        ]

        for tf in test_files:
            basename = Path(tf).stem
            if not basename.startswith("test_"):
                continue
            target = basename[5:]  # strip "test_"
            for src_chunk in source_files:
                src_stem = Path(src_chunk.file_path).stem
                if src_stem == target or target in src_stem:
                    coverage.setdefault(src_chunk.file_path, [])
                    if tf not in coverage[src_chunk.file_path]:
                        coverage[src_chunk.file_path].append(tf)

        # Add import-based coverage
        for test_file, imports in test_imports.items():
            for imp in imports:
                # Convert dotted import to path segments
                imp_parts = imp.replace(".", "/")
                for src_chunk in source_files:
                    src = src_chunk.file_path
                    # Check if import path matches source file
                    src_no_ext = src.replace(".py", "").replace("/", ".")
                    if imp in src_no_ext or src_no_ext.endswith(imp):
                        coverage.setdefault(src, [])
                        if test_file not in coverage[src]:
                            coverage[src].append(test_file)

        return coverage

    def get_architecture_summary(self) -> str:
        """Generate a text summary of Anora's architecture."""
        chunks = self._chunks or self._load_chunks()
        skills = self.get_skill_map()
        agents = self.get_agent_map()
        coverage = self.get_test_coverage_map()

        lines = [
            "# Anora Architecture Summary",
            "",
            f"## Skills ({len(skills)} registered)",
        ]
        for name, info in sorted(skills.items()):
            alias_count = len(info.aliases)
            langs = ", ".join(info.languages)
            lines.append(
                f"  - {name} ({info.function_name}) in "
                f"{info.file_path} [{alias_count} aliases, {langs}]"
            )

        lines.append("")
        lines.append(f"## Agents ({len(agents)} registered)")
        for name, info in sorted(agents.items()):
            domains_str = ", ".join(info.domains) if info.domains else "none"
            lines.append(
                f"  - {name} ({info.class_name}) in "
                f"{info.file_path} [domains: {domains_str}, priority: {info.priority}]"
            )

        # File counts
        all_files = set(c.file_path for c in chunks)
        test_files = set(c.file_path for c in chunks if "tests/" in c.file_path)
        skill_files = set(c.file_path for c in chunks if "skills/" in c.file_path)
        core_files = set(c.file_path for c in chunks if "anora_core/" in c.file_path)

        lines.append("")
        lines.append("## File Counts")
        lines.append(f"  - Total Python files: {len(all_files)}")
        lines.append(f"  - Core modules: {len(core_files)}")
        lines.append(f"  - Skill files: {len(skill_files)}")
        lines.append(f"  - Test files: {len(test_files)}")

        # Chunk type distribution
        type_counts: Dict[str, int] = {}
        for c in chunks:
            type_counts[c.chunk_type] = type_counts.get(c.chunk_type, 0) + 1

        lines.append("")
        lines.append("## Code Chunk Distribution")
        for ctype, count in sorted(type_counts.items()):
            lines.append(f"  - {ctype}: {count}")

        # Coverage summary
        covered = len(coverage)
        uncovered = len(core_files | skill_files) - covered
        lines.append("")
        lines.append("## Test Coverage (by naming convention)")
        lines.append(f"  - Modules with tests: {covered}")
        lines.append(f"  - Modules without tests: {max(0, uncovered)}")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Freshness checks
    # ------------------------------------------------------------------

    def is_fresh(self) -> bool:
        """Check if the index matches the current codebase state."""
        if not os.path.exists(self._state_path):
            return False
        try:
            with open(self._state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
            current_fp = _codebase_fingerprint(self._project_root)
            return state.get("fingerprint") == current_fp
        except Exception:
            return False

    def rebuild_if_stale(self) -> bool:
        """Rebuild index only if codebase has changed.

        Returns True if index is now fresh (either was already fresh
        or was successfully rebuilt).
        """
        if self.is_fresh():
            return True
        chunks = self.scan_codebase()
        return self.build_index(chunks)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_model(self):
        """Return the (shared, cached) sentence-transformers model, or None.

        Used to construct a FRESH SentenceTransformer on every call —
        no cache, no lock. Under memory pressure the load could succeed
        at index-build time and fail at search time seconds later,
        leaving a neural-built index queried with a hash vector (garbage
        ranking). Delegating to memory_semantic._get_model gives one
        process-wide instance behind a load lock: build and search are
        guaranteed to see the same backend.
        """
        try:
            from anora_services.memory_semantic import _get_model as _shared_get_model
            return _shared_get_model(self._model_name)
        except Exception:
            return None

    def _load_metadata(self) -> List[Dict[str, Any]]:
        """Load chunk metadata from disk."""
        if not os.path.exists(self._meta_path):
            return []
        try:
            with open(self._meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

    def _load_chunks(self) -> List[CodeChunk]:
        """Load chunks from metadata file."""
        metadata = self._load_metadata()
        chunks = [CodeChunk.from_dict(m) for m in metadata]
        self._chunks = chunks
        return chunks