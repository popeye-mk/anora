"""Tests for answer feedback loop (3C.2).

Verifies that ``record_answer_feedback`` correctly tracks accepted /
rejected answers per topic, stores episodic events, and that
``get_topic_confidence_boost`` returns the right boost.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import anora
from anora_core.knowledge.confidence import (
    FeedbackRecord,
    record_answer_feedback,
    get_topic_confidence_boost,
    _BOOST_THRESHOLD,
    _BOOST_AMOUNT,
    _load_feedback,
    _extract_topic,
)


class TestExtractTopic(unittest.TestCase):
    """Unit tests for topic extraction from queries."""

    def test_simple_what_is(self):
        topic = _extract_topic("What is the capital of Belgium?")
        self.assertTrue(len(topic) > 0)
        self.assertIn("capital", topic.lower())

    def test_empty_query(self):
        topic = _extract_topic("")
        self.assertEqual(topic, "")

    def test_none_query(self):
        topic = _extract_topic(None)
        self.assertEqual(topic, "")

    def test_plain_phrase(self):
        topic = _extract_topic("Brussels")
        self.assertEqual(topic, "brussels")


class TestRecordAnswerFeedback(unittest.TestCase):
    """Integration tests for feedback recording."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.memory_path = Path(self.temp_dir.name) / "memory.json"
        self.pending_path = Path(self.temp_dir.name) / "pending.json"
        self.feedback_path = Path(self.temp_dir.name) / "answer_feedback.json"
        self.episodic_path = Path(self.temp_dir.name) / "episodic.json"

        self.orig_memory = anora.CFG["memory_file"]
        self.orig_pending = anora.CFG["pending_file"]
        self.orig_feedback = anora.CFG.get("answer_feedback_file")
        self.orig_episodic = anora.CFG.get("memory_episodic_file")

        anora.CFG["memory_file"] = str(self.memory_path)
        anora.CFG["pending_file"] = str(self.pending_path)
        anora.CFG["answer_feedback_file"] = str(self.feedback_path)
        anora.CFG["memory_episodic_file"] = str(self.episodic_path)

        anora.save_json(str(self.memory_path), {})
        anora.save_json(str(self.pending_path), {"items": []})
        anora.save_json(str(self.feedback_path), {"topics": {}})
        anora.save_json(str(self.episodic_path), [])

    def tearDown(self):
        anora.CFG["memory_file"] = self.orig_memory
        anora.CFG["pending_file"] = self.orig_pending
        if self.orig_feedback is not None:
            anora.CFG["answer_feedback_file"] = self.orig_feedback
        else:
            anora.CFG.pop("answer_feedback_file", None)
        if self.orig_episodic is not None:
            anora.CFG["memory_episodic_file"] = self.orig_episodic
        else:
            anora.CFG.pop("memory_episodic_file", None)
        self.temp_dir.cleanup()

    # -- Basic accepted / rejected -----------------------------------------

    def test_accepted_returns_feedback_record(self):
        with patch("anora.audit"):
            result = record_answer_feedback(
                "What is the capital of Belgium?",
                "The capital is Brussels.",
                accepted=True,
            )
        self.assertIsInstance(result, FeedbackRecord)
        self.assertTrue(result.accepted)
        self.assertTrue(len(result.topic) > 0)
        self.assertTrue(len(result.timestamp) > 0)

    def test_rejected_returns_feedback_record(self):
        with patch("anora.audit"):
            result = record_answer_feedback(
                "What is the capital of Belgium?",
                "The capital is Antwerp.",
                accepted=False,
            )
        self.assertIsInstance(result, FeedbackRecord)
        self.assertFalse(result.accepted)

    # -- Tally updates -----------------------------------------------------

    def test_tally_increments_accepted(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "answer", accepted=True)
            record_answer_feedback("Brussels", "answer", accepted=True)
        store = anora.load_json(str(self.feedback_path), {"topics": {}})
        entry = store["topics"].get("brussels", {})
        self.assertEqual(entry.get("accepted"), 2)
        self.assertEqual(entry.get("rejected", 0), 0)

    def test_tally_increments_rejected(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "answer", accepted=False)
        store = anora.load_json(str(self.feedback_path), {"topics": {}})
        entry = store["topics"].get("brussels", {})
        self.assertEqual(entry.get("rejected"), 1)

    def test_tally_mixed(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "a", accepted=True)
            record_answer_feedback("Brussels", "b", accepted=False)
            record_answer_feedback("Brussels", "c", accepted=True)
        store = anora.load_json(str(self.feedback_path), {"topics": {}})
        entry = store["topics"]["brussels"]
        self.assertEqual(entry["accepted"], 2)
        self.assertEqual(entry["rejected"], 1)

    # -- Episodic memory storage -------------------------------------------

    def test_episodic_event_stored_on_accept(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "Brussels is great.", accepted=True)
        episodes = anora.load_json(str(self.episodic_path), [])
        self.assertGreaterEqual(len(episodes), 1)
        self.assertEqual(episodes[0]["type"], "answer_accepted")

    def test_episodic_event_stored_on_reject(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "Antwerp is better.", accepted=False)
        episodes = anora.load_json(str(self.episodic_path), [])
        self.assertGreaterEqual(len(episodes), 1)
        self.assertEqual(episodes[0]["type"], "answer_rejected")

    def test_episodic_event_has_topic_detail(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "answer", accepted=True)
        episodes = anora.load_json(str(self.episodic_path), [])
        details = episodes[0].get("details", {})
        self.assertIn("topic", details)
        self.assertIn("confidence", details)

    # -- Audit event -------------------------------------------------------

    def test_audit_event_fired(self):
        with patch("anora.audit") as audit_mock:
            record_answer_feedback("Brussels", "answer", accepted=True)
        types = [c.args[0]["type"] for c in audit_mock.call_args_list]
        self.assertIn("answer_feedback", types)

    # -- Multiple topics ---------------------------------------------------

    def test_separate_topics_tracked_independently(self):
        with patch("anora.audit"):
            record_answer_feedback("Brussels", "a", accepted=True)
            record_answer_feedback("Antwerp", "b", accepted=True)
            record_answer_feedback("Antwerp", "c", accepted=True)
        store = anora.load_json(str(self.feedback_path), {"topics": {}})
        self.assertEqual(store["topics"]["brussels"]["accepted"], 1)
        self.assertEqual(store["topics"]["antwerp"]["accepted"], 2)


class TestGetTopicConfidenceBoost(unittest.TestCase):
    """Tests for the confidence boost based on feedback tally."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.feedback_path = Path(self.temp_dir.name) / "answer_feedback.json"
        self.memory_path = Path(self.temp_dir.name) / "memory.json"
        self.pending_path = Path(self.temp_dir.name) / "pending.json"
        self.episodic_path = Path(self.temp_dir.name) / "episodic.json"

        self.orig_feedback = anora.CFG.get("answer_feedback_file")
        self.orig_memory = anora.CFG["memory_file"]
        self.orig_pending = anora.CFG["pending_file"]
        self.orig_episodic = anora.CFG.get("memory_episodic_file")

        anora.CFG["answer_feedback_file"] = str(self.feedback_path)
        anora.CFG["memory_file"] = str(self.memory_path)
        anora.CFG["pending_file"] = str(self.pending_path)
        anora.CFG["memory_episodic_file"] = str(self.episodic_path)

        anora.save_json(str(self.memory_path), {})
        anora.save_json(str(self.pending_path), {"items": []})
        anora.save_json(str(self.feedback_path), {"topics": {}})
        anora.save_json(str(self.episodic_path), [])

    def tearDown(self):
        if self.orig_feedback is not None:
            anora.CFG["answer_feedback_file"] = self.orig_feedback
        else:
            anora.CFG.pop("answer_feedback_file", None)
        anora.CFG["memory_file"] = self.orig_memory
        anora.CFG["pending_file"] = self.orig_pending
        if self.orig_episodic is not None:
            anora.CFG["memory_episodic_file"] = self.orig_episodic
        else:
            anora.CFG.pop("memory_episodic_file", None)
        self.temp_dir.cleanup()

    def test_no_feedback_returns_zero(self):
        boost = get_topic_confidence_boost("some random topic")
        self.assertEqual(boost, 0.0)

    def test_below_threshold_returns_zero(self):
        with patch("anora.audit"):
            for _ in range(_BOOST_THRESHOLD - 1):
                record_answer_feedback("Brussels", "a", accepted=True)
        boost = get_topic_confidence_boost("Brussels")
        self.assertEqual(boost, 0.0)

    def test_at_threshold_returns_boost(self):
        with patch("anora.audit"):
            for _ in range(_BOOST_THRESHOLD):
                record_answer_feedback("Brussels", "a", accepted=True)
        boost = get_topic_confidence_boost("Brussels")
        self.assertEqual(boost, _BOOST_AMOUNT)

    def test_above_threshold_returns_boost(self):
        with patch("anora.audit"):
            for _ in range(_BOOST_THRESHOLD + 3):
                record_answer_feedback("Brussels", "a", accepted=True)
        boost = get_topic_confidence_boost("Brussels")
        self.assertEqual(boost, _BOOST_AMOUNT)

    def test_rejected_only_returns_zero(self):
        with patch("anora.audit"):
            for _ in range(_BOOST_THRESHOLD + 2):
                record_answer_feedback("Brussels", "a", accepted=False)
        boost = get_topic_confidence_boost("Brussels")
        self.assertEqual(boost, 0.0)

    def test_empty_topic_returns_zero(self):
        boost = get_topic_confidence_boost("")
        self.assertEqual(boost, 0.0)

    def test_none_topic_returns_zero(self):
        boost = get_topic_confidence_boost(None)
        self.assertEqual(boost, 0.0)

    def test_case_insensitive(self):
        with patch("anora.audit"):
            for _ in range(_BOOST_THRESHOLD):
                record_answer_feedback("Brussels", "a", accepted=True)
        boost = get_topic_confidence_boost("BRUSSELS")
        self.assertEqual(boost, _BOOST_AMOUNT)

    def test_boost_amount_is_positive(self):
        self.assertGreater(_BOOST_AMOUNT, 0.0)
        self.assertLessEqual(_BOOST_AMOUNT, 1.0)


if __name__ == "__main__":
    unittest.main()
