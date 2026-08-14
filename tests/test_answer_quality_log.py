"""Tests for E5.8: Answer quality logging.

Verifies that:
- Log entry written with all fields
- Summary calculates percentages correctly
- Empty log returns zero counts
- Logging can be disabled via config
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.knowledge.answer_quality import (
    log_answer_quality,
    get_answer_quality_summary,
    _ANSWER_QUALITY_LOG_PATH,
)


class TestLogAnswerQuality(unittest.TestCase):
    """Unit tests for log_answer_quality()."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._log_path = os.path.join(self._tmp.name, "answer_quality.log")
        # Monkey-patch the module-level path for all tests
        import anora_core.knowledge.answer_quality as _mod
        self._orig_path = _mod._ANSWER_QUALITY_LOG_PATH
        _mod._ANSWER_QUALITY_LOG_PATH = self._log_path

    def tearDown(self):
        import anora_core.knowledge.answer_quality as _mod
        _mod._ANSWER_QUALITY_LOG_PATH = self._orig_path
        self._tmp.cleanup()

    # -- test log entry written with all fields --

    def test_log_entry_written_with_all_fields(self):
        """A single log call creates a line with all 7 pipe-delimited fields."""
        cfg = {"answer_quality_logging_enabled": True}
        log_answer_quality(
            query="What is the capital of Belgium?",
            source_used="web",
            faiss_score=0.42,
            temperature_used=0.1,
            response_length_chars=123,
            language_detected="en",
            cfg=cfg,
        )
        self.assertTrue(os.path.exists(self._log_path))
        with open(self._log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        self.assertEqual(len(lines), 1)
        parts = [p.strip() for p in lines[0].split("|")]
        self.assertEqual(len(parts), 7)
        # timestamp
        time.strptime(parts[0], "%Y-%m-%d %H:%M:%S")
        # query
        self.assertIn("capital of Belgium", parts[1])
        # source
        self.assertEqual(parts[2], "web")
        # faiss score
        self.assertAlmostEqual(float(parts[3]), 0.42, places=3)
        # temperature
        self.assertAlmostEqual(float(parts[4]), 0.1, places=1)
        # response length
        self.assertEqual(int(parts[5]), 123)
        # language
        self.assertEqual(parts[6], "en")

    def test_multiple_entries_appended(self):
        cfg = {"answer_quality_logging_enabled": True}
        for src in ("web", "faiss", "kb", "none"):
            log_answer_quality("q", src, 0.5, 0.3, 100, "nl", cfg)
        with open(self._log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        self.assertEqual(len(lines), 4)

    def test_pipe_in_query_sanitized(self):
        """Pipe characters in the query are replaced to preserve format."""
        cfg = {"answer_quality_logging_enabled": True}
        log_answer_quality("a | b", "none", 0.0, 0.3, 10, "en", cfg)
        with open(self._log_path, "r", encoding="utf-8") as f:
            content = f.read()
        # The query field should not contain a literal pipe
        parts = [p.strip() for p in content.strip().split("|")]
        self.assertEqual(len(parts), 7)

    def test_invalid_source_normalized_to_none(self):
        cfg = {"answer_quality_logging_enabled": True}
        log_answer_quality("q", "unknown_source", 0.0, 0.3, 10, "en", cfg)
        with open(self._log_path, "r", encoding="utf-8") as f:
            parts = [p.strip() for p in f.read().strip().split("|")]
        self.assertEqual(parts[2], "none")

    # -- test logging can be disabled via config --

    def test_logging_disabled_via_config(self):
        """When disabled, no file is created."""
        cfg = {"answer_quality_logging_enabled": False}
        log_answer_quality("q", "web", 0.8, 0.1, 200, "en", cfg)
        self.assertFalse(os.path.exists(self._log_path))


class TestGetAnswerQualitySummary(unittest.TestCase):
    """Unit tests for get_answer_quality_summary()."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._log_path = os.path.join(self._tmp.name, "answer_quality.log")

    def tearDown(self):
        self._tmp.cleanup()

    def _write_lines(self, lines):
        os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
        with open(self._log_path, "w", encoding="utf-8") as f:
            f.writelines(lines)

    def _ts(self, days_ago=0):
        """Return a timestamp string *days_ago* days in the past."""
        from datetime import datetime, timedelta
        dt = datetime.now() - timedelta(days=days_ago)
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    # -- test empty log returns zero counts --

    def test_empty_log_returns_zero_counts(self):
        result = get_answer_quality_summary(days=7, log_path=self._log_path)
        self.assertEqual(result["total_queries"], 0)
        self.assertEqual(result["pct_from_web"], 0.0)
        self.assertEqual(result["pct_from_faiss"], 0.0)
        self.assertEqual(result["pct_from_kb"], 0.0)
        self.assertEqual(result["pct_no_answer"], 0.0)
        self.assertEqual(result["avg_response_length"], 0.0)

    def test_missing_file_returns_zero_counts(self):
        result = get_answer_quality_summary(
            days=7, log_path=os.path.join(self._tmp.name, "nonexistent.log"),
        )
        self.assertEqual(result["total_queries"], 0)

    # -- test summary calculates percentages correctly --

    def test_summary_calculates_percentages_correctly(self):
        ts = self._ts(0)
        self._write_lines([
            f"{ts} | q1 | web | 0.0000 | 0.10 | 100 | en\n",
            f"{ts} | q2 | web | 0.0000 | 0.10 | 200 | en\n",
            f"{ts} | q3 | faiss | 0.8200 | 0.40 | 150 | nl\n",
            f"{ts} | q4 | kb | 0.0000 | 0.10 | 120 | fr\n",
            f"{ts} | q5 | none | 0.3000 | 0.40 | 80 | en\n",
        ])
        result = get_answer_quality_summary(days=7, log_path=self._log_path)
        self.assertEqual(result["total_queries"], 5)
        self.assertAlmostEqual(result["pct_from_web"], 40.0)
        self.assertAlmostEqual(result["pct_from_faiss"], 20.0)
        self.assertAlmostEqual(result["pct_from_kb"], 20.0)
        self.assertAlmostEqual(result["pct_no_answer"], 20.0)
        expected_avg = (100 + 200 + 150 + 120 + 80) / 5
        self.assertAlmostEqual(result["avg_response_length"], expected_avg)

    def test_old_entries_excluded(self):
        """Entries older than the requested window are ignored."""
        recent = self._ts(1)
        old = self._ts(10)
        self._write_lines([
            f"{recent} | q1 | web | 0.0000 | 0.10 | 100 | en\n",
            f"{old} | q2 | faiss | 0.9000 | 0.10 | 200 | nl\n",
        ])
        result = get_answer_quality_summary(days=7, log_path=self._log_path)
        self.assertEqual(result["total_queries"], 1)
        self.assertAlmostEqual(result["pct_from_web"], 100.0)

    def test_malformed_lines_skipped(self):
        ts = self._ts(0)
        self._write_lines([
            f"{ts} | q1 | web | 0.0000 | 0.10 | 100 | en\n",
            "this is not a valid line\n",
            f"{ts} | q2 | kb | 0.0000 | 0.10 | 50 | fr\n",
        ])
        result = get_answer_quality_summary(days=7, log_path=self._log_path)
        self.assertEqual(result["total_queries"], 2)


class TestIntegrationLogAndSummary(unittest.TestCase):
    """Round-trip: log entries then summarize."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._log_path = os.path.join(self._tmp.name, "answer_quality.log")
        import anora_core.knowledge.answer_quality as _mod
        self._orig_path = _mod._ANSWER_QUALITY_LOG_PATH
        _mod._ANSWER_QUALITY_LOG_PATH = self._log_path

    def tearDown(self):
        import anora_core.knowledge.answer_quality as _mod
        _mod._ANSWER_QUALITY_LOG_PATH = self._orig_path
        self._tmp.cleanup()

    def test_log_then_summarize(self):
        cfg = {"answer_quality_logging_enabled": True}
        log_answer_quality("q1", "web", 0.0, 0.1, 100, "en", cfg)
        log_answer_quality("q2", "faiss", 0.85, 0.4, 200, "nl", cfg)
        log_answer_quality("q3", "none", 0.1, 0.4, 50, "fr", cfg)

        result = get_answer_quality_summary(days=1, log_path=self._log_path)
        self.assertEqual(result["total_queries"], 3)
        self.assertGreater(result["pct_from_web"], 0)
        self.assertGreater(result["pct_from_faiss"], 0)
        self.assertGreater(result["pct_no_answer"], 0)
        self.assertAlmostEqual(result["avg_response_length"], round((100 + 200 + 50) / 3, 1))


if __name__ == "__main__":
    unittest.main()
