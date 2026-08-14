"""Tests for answer_from_document() in anora_core/knowledge/resolver.py."""

import os
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import numpy as np


# ---------------------------------------------------------------------------
# Lightweight stubs
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- Fake ingest module ----------------------------------------------------

def _fake_extract_text(path):
    """Read real file content for test temp files."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def _fake_chunk_text(text, label):
    """Simple chunker: one chunk per paragraph."""
    if not text or not text.strip():
        return []
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return [{"key": f"doc:{label}:part{i+1}", "value": p} for i, p in enumerate(paragraphs)]


_fake_ingest = types.ModuleType("anora_core.memory.ingest")
_fake_ingest.extract_text = _fake_extract_text
_fake_ingest._chunk_text = _fake_chunk_text
_fake_ingest.SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx"}


# --- Fake embedding model --------------------------------------------------

class _FakeModel:
    """Simulates SentenceTransformer with deterministic bag-of-words embeddings."""

    def encode(self, texts, convert_to_numpy=True, normalize_embeddings=True, batch_size=64):
        dim = 32
        vecs = []
        for text in texts:
            vec = np.zeros(dim, dtype="float32")
            for word in text.lower().split():
                idx = hash(word) % dim
                vec[idx] += 1.0
            norm = np.linalg.norm(vec)
            if norm > 0:
                vec /= norm
            vecs.append(vec)
        return np.array(vecs, dtype="float32")


_fake_model = _FakeModel()


def _fake_get_model(name):
    return _fake_model


# --- Fake memory_semantic module -------------------------------------------

_fake_semantic = types.ModuleType("anora_services.memory_semantic")
_fake_semantic._get_model = _fake_get_model
_fake_semantic.DEFAULT_EMBEDDING_MODEL = "test-model"
_fake_semantic.np = np

# Try real faiss, fall back to None (NumPy path will be tested)
try:
    import faiss
    _fake_semantic.faiss = faiss
except ImportError:
    _fake_semantic.faiss = None

# --- Fake anora module -----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {}

# --- Wire up sys.modules ---------------------------------------------------

import pathlib

_WORKSPACE = pathlib.Path(__file__).resolve().parent.parent

_fake_anora_core = types.ModuleType("anora_core")
_fake_anora_core.__path__ = [str(_WORKSPACE / "anora_core")]
_fake_anora_core_memory = types.ModuleType("anora_core.memory")
_fake_anora_core_memory.__path__ = [str(_WORKSPACE / "anora_core" / "memory")]
_fake_anora_core_knowledge = types.ModuleType("anora_core.knowledge")
_fake_anora_core_knowledge.__path__ = [str(_WORKSPACE / "anora_core" / "knowledge")]
_fake_anora_services = types.ModuleType("anora_services")
_fake_anora_services.__path__ = [str(_WORKSPACE / "anora_services")]

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_anora_core,
    "anora_core.memory": _fake_anora_core_memory,
    "anora_core.memory.ingest": _fake_ingest,
    "anora_core.knowledge": _fake_anora_core_knowledge,
    "anora_services": _fake_anora_services,
    "anora_services.memory_semantic": _fake_semantic,
}

_SKILL_REBINDS = {
    "anora_core.knowledge.document_qa": ["answer_from_document"],
}

# Placeholder — conftest re-imports and binds this name.
answer_from_document = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TempDoc:
    """Context manager that creates a temp .txt file with given content."""

    def __init__(self, content=""):
        self.content = content
        self.path = None

    def __enter__(self):
        fd, self.path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(self.content)
        return self

    def __exit__(self, *exc):
        if self.path and os.path.exists(self.path):
            os.unlink(self.path)


def _mock_llm(prompt, **kwargs):
    """Fake LLM that echoes back a canned answer."""
    return "The capital of Belgium is Brussels."


# =========================================================================
# Tests — happy path
# =========================================================================

class TestDocumentQAHappyPath(unittest.TestCase):
    """answer_from_document returns an answer for a valid document."""

    def test_basic_qa(self):
        doc = (
            "Belgium is a country in Western Europe.\n\n"
            "The capital of Belgium is Brussels.\n\n"
            "Belgium has three official languages: Dutch, French, and German."
        )
        with _TempDoc(doc) as t:
            result = answer_from_document(
                t.path, "What is the capital of Belgium?",
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsNotNone(result)
            self.assertIn("Brussels", result)

    def test_returns_string(self):
        with _TempDoc("Some content about Python programming.") as t:
            result = answer_from_document(
                t.path, "What is this about?",
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsInstance(result, str)

    def test_top_k_limits_chunks(self):
        doc = "\n\n".join(f"Paragraph {i} about topic {i}." for i in range(10))
        with _TempDoc(doc) as t:
            result = answer_from_document(
                t.path, "topic 5",
                try_local_llm_fn=_mock_llm, top_k=2,
            )
            self.assertIsNotNone(result)

    def test_passes_llm_sub_intent(self):
        """Verify the LLM function receives llm_sub_intent='document_qa'."""
        captured = {}

        def spy_llm(prompt, **kwargs):
            captured.update(kwargs)
            return "answer"

        with _TempDoc("Some text content.") as t:
            answer_from_document(t.path, "question?", try_local_llm_fn=spy_llm)
            self.assertEqual(captured.get("llm_sub_intent"), "document_qa")


# =========================================================================
# Tests — failure cases
# =========================================================================

class TestDocumentQAFailures(unittest.TestCase):
    """answer_from_document returns None on various failures."""

    def test_nonexistent_file(self):
        result = answer_from_document(
            "/no/such/file.txt", "question?",
            try_local_llm_fn=_mock_llm,
        )
        self.assertIsNone(result)

    def test_empty_file(self):
        with _TempDoc("") as t:
            result = answer_from_document(
                t.path, "question?",
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsNone(result)

    def test_whitespace_only_file(self):
        with _TempDoc("   \n\n   ") as t:
            result = answer_from_document(
                t.path, "question?",
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsNone(result)

    def test_no_llm_function(self):
        with _TempDoc("Valid content.") as t:
            result = answer_from_document(
                t.path, "question?",
                try_local_llm_fn=None,
            )
            self.assertIsNone(result)

    def test_llm_returns_none(self):
        with _TempDoc("Valid content.") as t:
            result = answer_from_document(
                t.path, "question?",
                try_local_llm_fn=lambda p, **kw: None,
            )
            self.assertIsNone(result)


# =========================================================================
# Tests — config & embedding model
# =========================================================================

class TestDocumentQAConfig(unittest.TestCase):
    """Config and embedding model edge cases."""

    def test_custom_embedding_model_in_cfg(self):
        """cfg['embedding_model'] is passed to _get_model (our fake always returns a model)."""
        with _TempDoc("Content about testing.") as t:
            result = answer_from_document(
                t.path, "testing?",
                cfg={"embedding_model": "custom-model"},
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsNotNone(result)

    def test_none_cfg_uses_default(self):
        with _TempDoc("Content.") as t:
            result = answer_from_document(
                t.path, "question?",
                cfg=None,
                try_local_llm_fn=_mock_llm,
            )
            self.assertIsNotNone(result)


# =========================================================================
# Tests — prompt construction
# =========================================================================

class TestDocumentQAPrompt(unittest.TestCase):
    """Verify the prompt sent to the LLM contains expected elements."""

    def test_prompt_contains_question(self):
        captured_prompt = {}

        def capture_llm(prompt, **kwargs):
            captured_prompt["text"] = prompt
            return "answer"

        with _TempDoc("Document text here.") as t:
            answer_from_document(t.path, "My specific question?", try_local_llm_fn=capture_llm)
            self.assertIn("My specific question?", captured_prompt["text"])

    def test_prompt_contains_document_content(self):
        captured_prompt = {}

        def capture_llm(prompt, **kwargs):
            captured_prompt["text"] = prompt
            return "answer"

        with _TempDoc("Unique content XYZ123.") as t:
            answer_from_document(t.path, "question?", try_local_llm_fn=capture_llm)
            self.assertIn("Unique content XYZ123", captured_prompt["text"])

    def test_prompt_contains_filename(self):
        captured_prompt = {}

        def capture_llm(prompt, **kwargs):
            captured_prompt["text"] = prompt
            return "answer"

        with _TempDoc("Content.") as t:
            answer_from_document(t.path, "question?", try_local_llm_fn=capture_llm)
            basename = os.path.basename(t.path)
            self.assertIn(basename, captured_prompt["text"])
