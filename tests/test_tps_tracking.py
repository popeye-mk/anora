"""Tests for E5c.4: Tokens Per Second (TPS) tracking.

Verifies that:
- TPS calculated from mock Ollama response metadata
- get_tps_stats returns correct avg/min/max
- Rolling window respects max 100 entries
- Log entry written in JSONL format
- Logging disabled via config
- Missing metadata fields handled gracefully
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_services.ollama_service import (
    _extract_tps_from_response,
    _record_tps,
    _tps_window,
    _tps_lock,
    _TPSEntry,
    TPSStats,
    get_tps_stats,
    _TPS_LOG_FILE,
    _TPS_LOG_DIR,
    _TPS_WINDOW_SIZE,
)
import anora_services.ollama_service as _mod


class TestExtractTPS(unittest.TestCase):
    """Test _extract_tps_from_response with mock Ollama metadata."""

    def test_basic_tps_calculation(self):
        """TPS calculated correctly from eval_count and eval_duration."""
        data = {
            "model": "llama3.2:3b",
            "eval_count": 100,
            "eval_duration": 2_000_000_000,  # 2 seconds in ns
            "prompt_eval_count": 50,
            "total_duration": 3_000_000_000,  # 3 seconds in ns
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNotNone(entry)
        self.assertEqual(entry.completion_tokens, 100)
        self.assertEqual(entry.prompt_tokens, 50)
        self.assertAlmostEqual(entry.tps, 50.0)  # 100 / 2s
        self.assertAlmostEqual(entry.elapsed_ms, 3000.0)
        self.assertEqual(entry.model, "llama3.2:3b")

    def test_high_tps(self):
        """High TPS with fast evaluation."""
        data = {
            "model": "qwen2.5:7b",
            "eval_count": 200,
            "eval_duration": 500_000_000,  # 0.5 seconds
            "prompt_eval_count": 100,
            "total_duration": 1_000_000_000,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNotNone(entry)
        self.assertAlmostEqual(entry.tps, 400.0)

    def test_missing_eval_count(self):
        """None returned when eval_count is missing."""
        data = {
            "model": "llama3.2:3b",
            "eval_duration": 1_000_000_000,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNone(entry)

    def test_missing_eval_duration(self):
        """None returned when eval_duration is missing."""
        data = {
            "model": "llama3.2:3b",
            "eval_count": 100,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNone(entry)

    def test_zero_eval_duration(self):
        """None returned when eval_duration is zero."""
        data = {
            "model": "llama3.2:3b",
            "eval_count": 100,
            "eval_duration": 0,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNone(entry)

    def test_negative_eval_duration(self):
        """None returned when eval_duration is negative."""
        data = {
            "eval_count": 100,
            "eval_duration": -1,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNone(entry)

    def test_missing_optional_fields(self):
        """Graceful handling when prompt_eval_count and total_duration missing."""
        data = {
            "eval_count": 50,
            "eval_duration": 1_000_000_000,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNotNone(entry)
        self.assertEqual(entry.prompt_tokens, 0)
        self.assertAlmostEqual(entry.elapsed_ms, 0.0)
        self.assertAlmostEqual(entry.tps, 50.0)
        self.assertEqual(entry.model, "")

    def test_non_numeric_eval_count(self):
        """None returned when eval_count is not numeric."""
        data = {
            "eval_count": "abc",
            "eval_duration": 1_000_000_000,
        }
        entry = _extract_tps_from_response(data)
        self.assertIsNone(entry)

    def test_empty_response(self):
        """None returned for empty dict."""
        self.assertIsNone(_extract_tps_from_response({}))


class TestGetTPSStats(unittest.TestCase):
    """Test get_tps_stats aggregation over the rolling window."""

    def setUp(self):
        with _tps_lock:
            self._backup = list(_tps_window)
            _tps_window.clear()

    def tearDown(self):
        with _tps_lock:
            _tps_window.clear()
            _tps_window.extend(self._backup)

    def test_empty_window(self):
        """Stats on empty window return zeroes."""
        stats = get_tps_stats()
        self.assertEqual(stats.avg_tps, 0.0)
        self.assertEqual(stats.min_tps, 0.0)
        self.assertEqual(stats.max_tps, 0.0)
        self.assertEqual(stats.sample_count, 0)

    def test_single_entry(self):
        """Stats from a single entry."""
        entry = _TPSEntry(
            timestamp="2026-04-10T12:00:00",
            model="test",
            prompt_tokens=10,
            completion_tokens=50,
            tps=25.0,
            elapsed_ms=1000.0,
        )
        with _tps_lock:
            _tps_window.append(entry)
        stats = get_tps_stats()
        self.assertAlmostEqual(stats.avg_tps, 25.0)
        self.assertAlmostEqual(stats.min_tps, 25.0)
        self.assertAlmostEqual(stats.max_tps, 25.0)
        self.assertEqual(stats.sample_count, 1)

    def test_multiple_entries(self):
        """Correct avg/min/max from multiple entries."""
        tps_values = [10.0, 20.0, 30.0, 40.0, 50.0]
        for tps in tps_values:
            entry = _TPSEntry(
                timestamp="2026-04-10T12:00:00",
                model="test",
                prompt_tokens=10,
                completion_tokens=50,
                tps=tps,
                elapsed_ms=1000.0,
            )
            with _tps_lock:
                _tps_window.append(entry)
        stats = get_tps_stats()
        self.assertAlmostEqual(stats.avg_tps, 30.0)
        self.assertAlmostEqual(stats.min_tps, 10.0)
        self.assertAlmostEqual(stats.max_tps, 50.0)
        self.assertEqual(stats.sample_count, 5)

    def test_rolling_window_max_100(self):
        """Window never exceeds 100 entries — oldest dropped."""
        for i in range(120):
            entry = _TPSEntry(
                timestamp="2026-04-10T12:00:00",
                model="test",
                prompt_tokens=10,
                completion_tokens=50,
                tps=float(i),
                elapsed_ms=1000.0,
            )
            with _tps_lock:
                _tps_window.append(entry)
        stats = get_tps_stats()
        self.assertEqual(stats.sample_count, _TPS_WINDOW_SIZE)
        # Entries 0–19 were dropped; min should be 20.0
        self.assertAlmostEqual(stats.min_tps, 20.0)
        self.assertAlmostEqual(stats.max_tps, 119.0)

    def test_stats_returns_dataclass(self):
        """get_tps_stats returns a TPSStats instance."""
        stats = get_tps_stats()
        self.assertIsInstance(stats, TPSStats)


class TestRecordTPS(unittest.TestCase):
    """Test _record_tps writes to rolling window and JSONL log."""

    def setUp(self):
        with _tps_lock:
            self._backup = list(_tps_window)
            _tps_window.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_log_file = _mod._TPS_LOG_FILE
        self._orig_log_dir = _mod._TPS_LOG_DIR
        _mod._TPS_LOG_DIR = self._tmp.name
        _mod._TPS_LOG_FILE = os.path.join(self._tmp.name, "tps_log.jsonl")

    def tearDown(self):
        _mod._TPS_LOG_FILE = self._orig_log_file
        _mod._TPS_LOG_DIR = self._orig_log_dir
        with _tps_lock:
            _tps_window.clear()
            _tps_window.extend(self._backup)
        self._tmp.cleanup()

    def _make_entry(self, tps=50.0):
        return _TPSEntry(
            timestamp="2026-04-10T12:00:00",
            model="llama3.2:3b",
            prompt_tokens=30,
            completion_tokens=100,
            tps=tps,
            elapsed_ms=2000.0,
        )

    def test_record_adds_to_window(self):
        """_record_tps adds entry to in-memory window."""
        cfg = {"tps_logging_enabled": False}
        _record_tps(self._make_entry(), cfg)
        self.assertEqual(len(_tps_window), 1)

    def test_log_entry_written_jsonl(self):
        """JSONL log file written with correct fields."""
        cfg = {"tps_logging_enabled": True}
        _record_tps(self._make_entry(tps=42.5), cfg)
        log_path = _mod._TPS_LOG_FILE
        self.assertTrue(os.path.exists(log_path))
        with open(log_path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
        self.assertEqual(len(lines), 1)
        obj = json.loads(lines[0])
        self.assertEqual(obj["tps"], 42.5)
        self.assertEqual(obj["model"], "llama3.2:3b")
        self.assertEqual(obj["prompt_tokens"], 30)
        self.assertEqual(obj["completion_tokens"], 100)
        self.assertEqual(obj["elapsed_ms"], 2000.0)
        self.assertIn("timestamp", obj)

    def test_multiple_entries_appended(self):
        """Multiple records append to the same JSONL file."""
        cfg = {"tps_logging_enabled": True}
        _record_tps(self._make_entry(tps=10.0), cfg)
        _record_tps(self._make_entry(tps=20.0), cfg)
        _record_tps(self._make_entry(tps=30.0), cfg)
        with open(_mod._TPS_LOG_FILE, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
        self.assertEqual(len(lines), 3)
        tps_values = [json.loads(line)["tps"] for line in lines]
        self.assertEqual(tps_values, [10.0, 20.0, 30.0])

    def test_logging_disabled(self):
        """No log file created when tps_logging_enabled is false."""
        cfg = {"tps_logging_enabled": False}
        _record_tps(self._make_entry(), cfg)
        # Window should still have the entry
        self.assertEqual(len(_tps_window), 1)
        # But no file should exist
        log_path = _mod._TPS_LOG_FILE
        self.assertFalse(os.path.exists(log_path))

    def test_logging_default_enabled(self):
        """Logging defaults to enabled when key missing from config."""
        cfg = {}
        _record_tps(self._make_entry(), cfg)
        self.assertTrue(os.path.exists(_mod._TPS_LOG_FILE))


class TestEndToEndTPSFromResponse(unittest.TestCase):
    """Integration: extract + record + stats."""

    def setUp(self):
        with _tps_lock:
            self._backup = list(_tps_window)
            _tps_window.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_log_file = _mod._TPS_LOG_FILE
        self._orig_log_dir = _mod._TPS_LOG_DIR
        _mod._TPS_LOG_DIR = self._tmp.name
        _mod._TPS_LOG_FILE = os.path.join(self._tmp.name, "tps_log.jsonl")

    def tearDown(self):
        _mod._TPS_LOG_FILE = self._orig_log_file
        _mod._TPS_LOG_DIR = self._orig_log_dir
        with _tps_lock:
            _tps_window.clear()
            _tps_window.extend(self._backup)
        self._tmp.cleanup()

    def test_full_flow(self):
        """Extract from mock response → record → verify stats + log."""
        responses = [
            {
                "model": "llama3.2:3b",
                "eval_count": 100,
                "eval_duration": 2_000_000_000,
                "prompt_eval_count": 40,
                "total_duration": 3_000_000_000,
            },
            {
                "model": "llama3.2:3b",
                "eval_count": 200,
                "eval_duration": 1_000_000_000,
                "prompt_eval_count": 60,
                "total_duration": 2_000_000_000,
            },
        ]
        cfg = {"tps_logging_enabled": True}
        for resp in responses:
            entry = _extract_tps_from_response(resp)
            self.assertIsNotNone(entry)
            _record_tps(entry, cfg)

        stats = get_tps_stats()
        self.assertEqual(stats.sample_count, 2)
        # TPS: 50.0 and 200.0
        self.assertAlmostEqual(stats.min_tps, 50.0)
        self.assertAlmostEqual(stats.max_tps, 200.0)
        self.assertAlmostEqual(stats.avg_tps, 125.0)

        # Verify JSONL
        with open(_mod._TPS_LOG_FILE, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["tps"], 50.0)
        second = json.loads(lines[1])
        self.assertEqual(second["tps"], 200.0)


if __name__ == "__main__":
    unittest.main()
