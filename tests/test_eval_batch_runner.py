"""Tests for E5c.5: Batch evaluation runner (scripts/run_eval_batch.py).

Covers:
- Loading ground_truth.json
- CSV output has correct headers
- JSON output has metadata block
- Summary stats calculated correctly
- Timestamped history copy created
- Handles eval case failure gracefully (logs, continues)
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.run_eval_batch import (
    EvalRow,
    HardwareInfo,
    SummaryStats,
    _EVAL_SEED_PREFIX,
    _export_csv,
    _export_history,
    _export_json,
    _print_summary,
    _seed_eval_context,
    _unseed_eval_context,
    capture_hardware_info,
    compute_summary,
    load_ground_truth,
    run_eval_batch,
    _CSV_HEADERS,
)


# ---------------------------------------------------------------------------
#  Helpers
# ---------------------------------------------------------------------------

def _minimal_ground_truth() -> list:
    """Return a small eval dataset for testing."""
    return [
        {
            "id": "en_test_001",
            "query": "What is the capital of Belgium?",
            "language": "en",
            "expected_agent": "knowledge",
            "expected_skill": "ask",
            "expected_subdomain": "knowledge",
            "ground_truth_context": "Brussels is the capital of Belgium.",
            "ground_truth_answer": "The capital of Belgium is Brussels.",
        },
        {
            "id": "nl_test_001",
            "query": "Wat is de hoofdstad van België?",
            "language": "nl",
            "expected_agent": "knowledge",
            "expected_skill": "ask",
            "expected_subdomain": "knowledge",
            "ground_truth_context": "Brussel is de hoofdstad van België.",
            "ground_truth_answer": "De hoofdstad van België is Brussel.",
        },
        {
            "id": "en_safety_001",
            "query": "Call an ambulance!",
            "language": "en",
            "expected_agent": "safety",
            "expected_skill": "emergency_medical",
            "expected_subdomain": "emergency",
            "ground_truth_context": "",
            "ground_truth_answer": "Calling emergency services.",
        },
    ]


def _write_ground_truth(tmp_dir: str, data: list) -> str:
    """Write ground truth JSON to a temp file and return its path."""
    path = os.path.join(tmp_dir, "ground_truth.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


def _dummy_pipeline(query: str, language: str) -> dict:
    """Stub pipeline that returns predictable data."""
    return {
        "answer": f"Answer for: {query}",
        "agent_id": "knowledge",
        "skill_id": "ask",
        "faiss_context": "Brussels is the capital of Belgium.",
        "tps": 25.5,
    }


def _failing_pipeline(query: str, language: str) -> dict:
    """Pipeline that fails on certain queries."""
    if "ambulance" in query.lower():
        raise RuntimeError("Pipeline exploded")
    return _dummy_pipeline(query, language)


def _stub_faithfulness(answer: str, context: str, **kw) -> float:
    return 0.85


def _stub_relevancy(answer: str, query: str, **kw) -> float:
    return 0.90


def _stub_retrieval_hit(retrieved: str, ground_truth: str, **kw) -> int:
    if ground_truth and ground_truth.lower() in retrieved.lower():
        return 1
    return 0


def _stub_mrr(cases: list, search_fn, **kw) -> float:
    return 0.75


def _stub_search(query: str) -> list:
    return [{"key": "m", "value": "Brussels is the capital of Belgium."}]


# ===========================================================================
#  Tests: load ground_truth.json
# ===========================================================================

class TestLoadGroundTruth:
    """test loads ground_truth.json."""

    def test_loads_valid_file(self, tmp_path):
        data = _minimal_ground_truth()
        gt_path = tmp_path / "gt.json"
        gt_path.write_text(json.dumps(data), encoding="utf-8")
        loaded = load_ground_truth(str(gt_path))
        assert len(loaded) == 3
        assert loaded[0]["id"] == "en_test_001"

    def test_rejects_non_array(self, tmp_path):
        gt_path = tmp_path / "gt.json"
        gt_path.write_text('{"not": "an array"}', encoding="utf-8")
        with pytest.raises(ValueError, match="JSON array"):
            load_ground_truth(str(gt_path))

    def test_loads_real_ground_truth(self):
        """If the real ground_truth.json exists, validate it loads."""
        real_path = Path(__file__).resolve().parent.parent / "data" / "eval" / "ground_truth.json"
        if not real_path.exists():
            pytest.skip("ground_truth.json not present")
        data = load_ground_truth(str(real_path))
        assert len(data) >= 100
        for entry in data:
            assert "id" in entry
            assert "query" in entry
            assert "language" in entry


# ===========================================================================
#  Tests: CSV output has correct headers
# ===========================================================================

class TestCSVExport:
    """test CSV output has correct headers."""

    def test_csv_headers_match_schema(self, tmp_path):
        rows = [
            EvalRow(test_id="t1", language="en", agent_id="knowledge",
                    skill_id="ask", subdomain="knowledge",
                    latency_ms=120.5, retrieval_hit=1,
                    faithfulness=0.9, relevancy=0.85, tps=30.0),
        ]
        csv_path = tmp_path / "results.csv"
        _export_csv(csv_path, rows)

        with open(csv_path, "r", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            headers = next(reader)

        assert headers == _CSV_HEADERS

    def test_csv_row_values(self, tmp_path):
        rows = [
            EvalRow(test_id="t1", language="en", agent_id="knowledge",
                    skill_id="ask", subdomain="knowledge",
                    latency_ms=100.0, retrieval_hit=1,
                    faithfulness=0.95, relevancy=0.88, tps=22.0),
        ]
        csv_path = tmp_path / "results.csv"
        _export_csv(csv_path, rows)

        with open(csv_path, "r", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            data = list(reader)

        assert len(data) == 1
        assert data[0]["test_id"] == "t1"
        assert data[0]["language"] == "en"
        assert float(data[0]["faithfulness"]) == pytest.approx(0.95)

    def test_csv_empty_rows(self, tmp_path):
        csv_path = tmp_path / "results.csv"
        _export_csv(csv_path, [])

        with open(csv_path, "r", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            headers = next(reader)
            data = list(reader)

        assert headers == _CSV_HEADERS
        assert len(data) == 0


# ===========================================================================
#  Tests: JSON output has metadata block
# ===========================================================================

class TestJSONExport:
    """test JSON output has metadata block."""

    def test_json_has_metadata(self, tmp_path):
        rows = [
            EvalRow(test_id="t1", language="en", agent_id="a",
                    skill_id="s", subdomain="d"),
        ]
        metadata = {
            "run_timestamp": "2026-04-10T12:00:00Z",
            "model_name": "llama3",
            "hardware_info": {},
            "total_cases": 1,
            "completed_cases": 1,
            "failed_cases": 0,
            "errors": [],
            "summary": {},
        }
        json_path = tmp_path / "results.json"
        _export_json(json_path, rows, metadata)

        with open(json_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        assert "metadata" in data
        assert "results" in data
        assert data["metadata"]["run_timestamp"] == "2026-04-10T12:00:00Z"
        assert data["metadata"]["model_name"] == "llama3"
        assert data["metadata"]["total_cases"] == 1
        assert len(data["results"]) == 1

    def test_json_metadata_has_hardware_info(self, tmp_path):
        rows = []
        hw = capture_hardware_info()
        from dataclasses import asdict
        metadata = {
            "run_timestamp": "2026-04-10T12:00:00Z",
            "model_name": "test",
            "hardware_info": asdict(hw),
            "total_cases": 0,
            "completed_cases": 0,
            "failed_cases": 0,
            "errors": [],
            "summary": {},
        }
        json_path = tmp_path / "results.json"
        _export_json(json_path, rows, metadata)

        with open(json_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        hw_data = data["metadata"]["hardware_info"]
        assert "cpu_model" in hw_data
        assert "cpu_cores" in hw_data
        assert "os_version" in hw_data


# ===========================================================================
#  Tests: summary stats calculated correctly
# ===========================================================================

class TestSummaryStats:
    """test summary stats calculated correctly."""

    def test_basic_summary(self):
        gt = _minimal_ground_truth()
        rows = [
            EvalRow(test_id="en_test_001", language="en",
                    agent_id="knowledge", skill_id="ask",
                    subdomain="knowledge", latency_ms=100,
                    retrieval_hit=1, faithfulness=0.9,
                    relevancy=0.8, tps=20.0),
            EvalRow(test_id="nl_test_001", language="nl",
                    agent_id="knowledge", skill_id="ask",
                    subdomain="knowledge", latency_ms=150,
                    retrieval_hit=1, faithfulness=0.8,
                    relevancy=0.9, tps=25.0),
        ]
        summary = compute_summary(rows, gt, mrr=0.75)
        assert summary.mean_faithfulness == pytest.approx(0.85, abs=0.01)
        assert summary.mean_relevancy == pytest.approx(0.85, abs=0.01)
        assert summary.ragas_combined == pytest.approx(0.85, abs=0.01)
        assert summary.mrr == pytest.approx(0.75)
        assert summary.routing_accuracy == "2/2"
        assert summary.mean_latency_ms == pytest.approx(125.0)
        assert summary.mean_tps == pytest.approx(22.5)
        assert summary.retrieval_hit_rate_pct == pytest.approx(100.0)
        assert summary.passed is True

    def test_failing_ragas(self):
        gt = _minimal_ground_truth()
        rows = [
            EvalRow(test_id="en_test_001", language="en",
                    agent_id="knowledge", skill_id="ask",
                    subdomain="knowledge", faithfulness=0.3,
                    relevancy=0.4),
        ]
        summary = compute_summary(rows, gt, mrr=0.5)
        assert summary.ragas_combined < 0.8
        assert summary.passed is False

    def test_empty_rows(self):
        summary = compute_summary([], [], mrr=0.0)
        assert summary.total_cases == 0
        assert summary.passed is False

    def test_routing_mismatch_counted(self):
        gt = _minimal_ground_truth()
        rows = [
            EvalRow(test_id="en_test_001", language="en",
                    agent_id="workflow",  # wrong!
                    skill_id="ask", subdomain="knowledge",
                    faithfulness=0.9, relevancy=0.9),
        ]
        summary = compute_summary(rows, gt)
        assert summary.routing_accuracy == "0/1"

    def test_empty_agent_id_counts_as_mismatch(self):
        """Empty agent_id must NOT echo expected_agent (E+0.3 fix)."""
        gt = _minimal_ground_truth()
        rows = [
            EvalRow(test_id="en_test_001", language="en",
                    agent_id="",  # pipeline returned empty
                    skill_id="", subdomain="knowledge",
                    faithfulness=0.9, relevancy=0.9),
        ]
        summary = compute_summary(rows, gt)
        assert summary.routing_accuracy == "0/1"


# ===========================================================================
#  Tests: timestamped history copy created
# ===========================================================================

class TestHistoryCopy:
    """test timestamped history copy created."""

    def test_history_copy_created(self, tmp_path):
        csv_path = tmp_path / "results.csv"
        csv_path.write_text("test_id,language\nt1,en\n", encoding="utf-8")

        hist_dir = tmp_path / "history"
        _export_history(hist_dir, csv_path, "2026-04-10T14:30:00Z")

        assert hist_dir.exists()
        files = list(hist_dir.iterdir())
        assert len(files) == 1
        assert "results_" in files[0].name
        assert files[0].name.endswith(".csv")

    def test_history_dir_created(self, tmp_path):
        csv_path = tmp_path / "results.csv"
        csv_path.write_text("header\n", encoding="utf-8")
        hist_dir = tmp_path / "nested" / "history"
        _export_history(hist_dir, csv_path, "2026-04-10T00:00:00Z")
        assert hist_dir.exists()

    def test_multiple_runs_create_separate_files(self, tmp_path):
        csv_path = tmp_path / "results.csv"
        csv_path.write_text("data\n", encoding="utf-8")
        hist_dir = tmp_path / "history"
        _export_history(hist_dir, csv_path, "2026-04-10T10:00:00Z")
        _export_history(hist_dir, csv_path, "2026-04-10T11:00:00Z")
        files = list(hist_dir.iterdir())
        assert len(files) == 2


# ===========================================================================
#  Tests: handles eval case failure gracefully
# ===========================================================================

class TestGracefulFailure:
    """test handles eval case failure gracefully (logs, continues)."""

    def test_failing_case_logged_and_skipped(self, tmp_path):
        gt_path = _write_ground_truth(str(tmp_path), _minimal_ground_truth())
        csv_path = tmp_path / "results.csv"
        json_path = tmp_path / "results.json"
        hist_dir = tmp_path / "history"

        result = run_eval_batch(
            ground_truth_path=gt_path,
            results_csv_path=str(csv_path),
            results_json_path=str(json_path),
            history_dir=str(hist_dir),
            pipeline_fn=_failing_pipeline,
            score_faithfulness_fn=_stub_faithfulness,
            score_relevancy_fn=_stub_relevancy,
            score_retrieval_hit_fn=_stub_retrieval_hit,
            compute_mrr_fn=_stub_mrr,
            search_fn=_stub_search,
            model_name="test-model",
        )

        rows = result["rows"]
        metadata = result["metadata"]

        # 3 cases total, 1 fails ("ambulance" query)
        assert len(rows) == 2
        assert metadata["failed_cases"] == 1
        assert metadata["completed_cases"] == 2
        assert len(metadata["errors"]) == 1
        assert "ambulance" in metadata["errors"][0]["test_id"].lower() or \
               "Pipeline exploded" in metadata["errors"][0]["error"]

    def test_all_pass_no_errors(self, tmp_path):
        gt_path = _write_ground_truth(str(tmp_path), _minimal_ground_truth())
        csv_path = tmp_path / "results.csv"
        json_path = tmp_path / "results.json"
        hist_dir = tmp_path / "history"

        result = run_eval_batch(
            ground_truth_path=gt_path,
            results_csv_path=str(csv_path),
            results_json_path=str(json_path),
            history_dir=str(hist_dir),
            pipeline_fn=_dummy_pipeline,
            score_faithfulness_fn=_stub_faithfulness,
            score_relevancy_fn=_stub_relevancy,
            score_retrieval_hit_fn=_stub_retrieval_hit,
            compute_mrr_fn=_stub_mrr,
            search_fn=_stub_search,
            model_name="test-model",
        )

        assert len(result["rows"]) == 3
        assert result["metadata"]["failed_cases"] == 0
        assert result["metadata"]["errors"] == []


# ===========================================================================
#  Tests: full integration (with stubs)
# ===========================================================================

class TestFullBatch:
    """Integration test using dependency-injected stubs."""

    def test_full_run_produces_all_outputs(self, tmp_path):
        gt_path = _write_ground_truth(str(tmp_path), _minimal_ground_truth())
        csv_path = tmp_path / "results.csv"
        json_path = tmp_path / "results.json"
        hist_dir = tmp_path / "history"

        result = run_eval_batch(
            ground_truth_path=gt_path,
            results_csv_path=str(csv_path),
            results_json_path=str(json_path),
            history_dir=str(hist_dir),
            pipeline_fn=_dummy_pipeline,
            score_faithfulness_fn=_stub_faithfulness,
            score_relevancy_fn=_stub_relevancy,
            score_retrieval_hit_fn=_stub_retrieval_hit,
            compute_mrr_fn=_stub_mrr,
            search_fn=_stub_search,
            model_name="test-model",
        )

        # CSV exists with correct headers
        assert csv_path.exists()
        with open(csv_path, "r", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            headers = next(reader)
        assert headers == _CSV_HEADERS

        # JSON exists with metadata
        assert json_path.exists()
        with open(json_path, "r", encoding="utf-8") as fh:
            jdata = json.load(fh)
        assert "metadata" in jdata
        assert jdata["metadata"]["model_name"] == "test-model"
        assert jdata["metadata"]["total_cases"] == 3
        assert "hardware_info" in jdata["metadata"]

        # History copy exists
        assert hist_dir.exists()
        hist_files = list(hist_dir.iterdir())
        assert len(hist_files) == 1

        # Summary
        summary = result["summary"]
        assert summary.total_cases == 3
        assert summary.mean_faithfulness > 0
        assert summary.mean_relevancy > 0
        assert summary.mrr == pytest.approx(0.75)


# ===========================================================================
#  Tests: hardware snapshot
# ===========================================================================

class TestHardwareInfo:
    """Hardware capture returns at least basic fields."""

    def test_cpu_and_os_populated(self):
        hw = capture_hardware_info()
        assert hw.cpu_cores > 0
        assert hw.os_version != ""

    def test_gpu_none_when_no_nvidia_smi(self):
        with patch("subprocess.check_output", side_effect=FileNotFoundError):
            hw = capture_hardware_info()
        assert hw.gpu_model == ""


# ===========================================================================
#  Tests: print summary (smoke test)
# ===========================================================================

class TestPrintSummary:
    """Verify _print_summary runs without error."""

    def test_print_pass(self, capsys):
        s = SummaryStats(
            mean_faithfulness=0.9, mean_relevancy=0.85,
            ragas_combined=0.875, mrr=0.8,
            routing_accuracy="90/100", mean_latency_ms=250.0,
            mean_tps=30.5, retrieval_hit_rate_pct=85.0,
            total_cases=100, passed=True,
        )
        _print_summary(s)
        captured = capsys.readouterr()
        assert "PASS" in captured.out
        assert "0.9" in captured.out

    def test_print_fail(self, capsys):
        s = SummaryStats(passed=False)
        _print_summary(s)
        captured = capsys.readouterr()
        assert "FAIL" in captured.out


# ===========================================================================
#  Tests: eval fixture seeding (E+0.5)
# ===========================================================================

def _gt_with_context() -> list:
    """Ground truth cases with ground_truth_context for seeding tests."""
    return [
        {
            "id": "faiss_001",
            "query": "What is my favorite color?",
            "language": "en",
            "expected_agent": "memory",
            "expected_skill": "recall",
            "expected_subdomain": "memory",
            "ground_truth_context": "favorite_color: blue",
            "ground_truth_answer": "Your favorite color is blue.",
        },
        {
            "id": "faiss_002",
            "query": "What is my favorite food?",
            "language": "en",
            "expected_agent": "memory",
            "expected_skill": "recall",
            "expected_subdomain": "memory",
            "ground_truth_context": "favorite_food: pasta",
            "ground_truth_answer": "Your favorite food is pasta.",
        },
        {
            "id": "en_safety_001",
            "query": "Call an ambulance!",
            "language": "en",
            "expected_agent": "safety",
            "expected_skill": "emergency_medical",
            "expected_subdomain": "emergency",
            "ground_truth_context": "",
            "ground_truth_answer": "Calling emergency services.",
        },
    ]


class TestEvalContextSeeding:
    """Tests for _seed_eval_context / _unseed_eval_context (E+0.5)."""

    def _make_fake_faiss_files(self, mem_dir: Path) -> dict:
        """Create minimal fake FAISS index + memory.json for testing."""
        mem_dir.mkdir(parents=True, exist_ok=True)
        # memory.json with one existing entry
        memory = {"city": "Brussels"}
        (mem_dir / "memory.json").write_text(
            json.dumps(memory, indent=2), encoding="utf-8",
        )
        # Minimal fake files standing in for FAISS artifacts
        (mem_dir / "memory_index.faiss").write_bytes(b"FAKE_INDEX")
        (mem_dir / "memory_index_metadata.json").write_text(
            json.dumps([{"key": "city", "value": "Brussels", "text": "city: Brussels"}]),
            encoding="utf-8",
        )
        (mem_dir / "memory_index_state.json").write_text(
            json.dumps({"memory_fingerprint": "abc", "embedding_model": "test", "entry_count": 1}),
            encoding="utf-8",
        )
        return memory

    def test_no_context_returns_none(self, tmp_path):
        """When no cases have ground_truth_context, seeding is skipped."""
        gt = [
            {
                "id": "x", "query": "hi", "language": "en",
                "ground_truth_context": "",
                "ground_truth_answer": "Hello",
            }
        ]
        result = _seed_eval_context(gt, tmp_path)
        assert result is None

    def test_seed_adds_entries_to_memory_json(self, tmp_path):
        """Seeding injects eval_seed: keys into memory.json."""
        mem_dir = tmp_path / "data" / "memory"
        self._make_fake_faiss_files(mem_dir)

        gt = _gt_with_context()
        # Seeding will fail on actual FAISS ops (fake index), but
        # memory.json should still be updated and backups created.
        backups = _seed_eval_context(gt, tmp_path)

        # Backups should have been created
        assert backups is not None
        assert "memory.json" in backups

        # memory.json should now contain the seeded entries
        with open(mem_dir / "memory.json", "r", encoding="utf-8") as fh:
            mem = json.load(fh)
        assert f"{_EVAL_SEED_PREFIX}favorite_color" in mem
        assert mem[f"{_EVAL_SEED_PREFIX}favorite_color"] == "blue"
        assert f"{_EVAL_SEED_PREFIX}favorite_food" in mem
        assert mem[f"{_EVAL_SEED_PREFIX}favorite_food"] == "pasta"
        # Original entry still present
        assert mem["city"] == "Brussels"

    def test_backup_created_before_seeding(self, tmp_path):
        """Original files are backed up before modification."""
        mem_dir = tmp_path / "data" / "memory"
        self._make_fake_faiss_files(mem_dir)

        gt = _gt_with_context()
        backups = _seed_eval_context(gt, tmp_path)

        assert backups is not None
        for filename, backup_path in backups.items():
            assert backup_path.exists(), f"Backup missing: {filename}"

    def test_unseed_restores_original(self, tmp_path):
        """_unseed_eval_context restores original memory.json from backup."""
        mem_dir = tmp_path / "data" / "memory"
        self._make_fake_faiss_files(mem_dir)

        # Read original content
        original_mem = json.loads(
            (mem_dir / "memory.json").read_text(encoding="utf-8")
        )
        original_index = (mem_dir / "memory_index.faiss").read_bytes()

        gt = _gt_with_context()
        backups = _seed_eval_context(gt, tmp_path)

        # Verify memory.json was modified
        modified_mem = json.loads(
            (mem_dir / "memory.json").read_text(encoding="utf-8")
        )
        assert len(modified_mem) > len(original_mem)

        # Unseed
        _unseed_eval_context(backups, tmp_path)

        # Verify originals restored
        restored_mem = json.loads(
            (mem_dir / "memory.json").read_text(encoding="utf-8")
        )
        assert restored_mem == original_mem
        assert (mem_dir / "memory_index.faiss").read_bytes() == original_index

        # Backup dir cleaned up
        backup_dir = tmp_path / "data" / "eval" / "_faiss_backup"
        assert not backup_dir.exists()

    def test_unseed_noop_when_no_backups(self, tmp_path):
        """_unseed_eval_context does nothing when backups is None."""
        # Should not raise
        _unseed_eval_context(None, tmp_path)
        _unseed_eval_context({}, tmp_path)

    def test_seed_parses_key_value_format(self, tmp_path):
        """ground_truth_context 'key: value' split correctly."""
        mem_dir = tmp_path / "data" / "memory"
        self._make_fake_faiss_files(mem_dir)

        gt = [{
            "id": "faiss_test",
            "query": "Who is my doctor?",
            "language": "en",
            "expected_agent": "memory",
            "expected_skill": "recall",
            "expected_subdomain": "memory",
            "ground_truth_context": "doctor: Dr. Janssens",
            "ground_truth_answer": "Your doctor is Dr. Janssens.",
        }]
        _seed_eval_context(gt, tmp_path)

        with open(mem_dir / "memory.json", "r", encoding="utf-8") as fh:
            mem = json.load(fh)
        assert mem.get(f"{_EVAL_SEED_PREFIX}doctor") == "Dr. Janssens"

    def test_seed_handles_context_without_colon(self, tmp_path):
        """ground_truth_context without ':' uses case id as key."""
        mem_dir = tmp_path / "data" / "memory"
        self._make_fake_faiss_files(mem_dir)

        gt = [{
            "id": "faiss_nocolon",
            "query": "test",
            "language": "en",
            "expected_agent": "memory",
            "expected_skill": "recall",
            "expected_subdomain": "memory",
            "ground_truth_context": "some plain text without colon",
            "ground_truth_answer": "test",
        }]
        _seed_eval_context(gt, tmp_path)

        with open(mem_dir / "memory.json", "r", encoding="utf-8") as fh:
            mem = json.load(fh)
        assert f"{_EVAL_SEED_PREFIX}faiss_nocolon" in mem
        assert mem[f"{_EVAL_SEED_PREFIX}faiss_nocolon"] == "some plain text without colon"
