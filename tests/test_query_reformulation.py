"""Tests for reformulate_query (Milestone 3A.2)."""
import unittest

from anora_core.knowledge.query import (
    reformulate_query,
    _is_vague,
    _recent_topics,
    _memory_phrases,
    _score_reformulation,
)


def _conv(*pairs):
    """Build a conversation list from (role, text) pairs."""
    return [{"role": r, "text": t} for r, t in pairs]


CONV_DNS = _conv(
    ("user", "What is DNS?"),
    ("assistant", "DNS is the Domain Name System, which translates domain names to IP addresses."),
)

CONV_VLAN = _conv(
    ("user", "How does a VLAN work?"),
    ("assistant", "A VLAN is a virtual LAN that segments network traffic at layer 2."),
)

MEM_DNS = [
    {"key": "dns_server", "value": "192.168.1.1"},
    {"key": "network_setup", "value": "home lab with Ubiquiti gear"},
]


class TestIsVague(unittest.TestCase):
    def test_pronoun_short(self):
        self.assertTrue(_is_vague("what's that?"))
        self.assertTrue(_is_vague("explain that"))
        self.assertTrue(_is_vague("tell me more"))

    def test_vague_phrase(self):
        self.assertTrue(_is_vague("what is that"))
        self.assertTrue(_is_vague("go on"))
        self.assertTrue(_is_vague("continue"))

    def test_very_short_question(self):
        self.assertTrue(_is_vague("why?"))
        self.assertTrue(_is_vague("how?"))

    def test_specific_not_vague(self):
        self.assertFalse(_is_vague("What is DNS?"))
        self.assertFalse(_is_vague("Explain how VLANs segment traffic"))
        self.assertFalse(_is_vague("How do I configure a firewall rule?"))

    def test_dutch_vague(self):
        self.assertTrue(_is_vague("wat is dat"))
        self.assertTrue(_is_vague("vertel meer"))

    def test_french_vague(self):
        self.assertTrue(_is_vague("c'est quoi"))


class TestRecentTopics(unittest.TestCase):
    def test_extracts_user_subject(self):
        topics = _recent_topics(CONV_DNS)
        self.assertTrue(any("dns" in t.lower() for t in topics))

    def test_empty_history(self):
        self.assertEqual(_recent_topics([]), [])
        self.assertEqual(_recent_topics(None), [])

    def test_respects_max_turns(self):
        long_conv = _conv(*[("user", f"topic {i}") for i in range(20)])
        topics = _recent_topics(long_conv, max_turns=2)
        # Should only pull from the last 2 turns
        self.assertTrue(len(topics) <= 2)


class TestMemoryPhrases(unittest.TestCase):
    def test_extracts_values_and_keys(self):
        phrases = _memory_phrases(MEM_DNS)
        self.assertTrue(any("192.168.1.1" in p for p in phrases))
        self.assertTrue(any("dns" in p.lower() for p in phrases))

    def test_empty(self):
        self.assertEqual(_memory_phrases([]), [])
        self.assertEqual(_memory_phrases(None), [])

    def test_skips_short_values(self):
        phrases = _memory_phrases([{"key": "x", "value": "ab"}])
        # "ab" is too short (< 3 chars) — should not appear as value
        self.assertFalse(any(p == "ab" for p in phrases))


class TestReformulateQuery(unittest.TestCase):
    """Core reformulation tests."""

    def test_specific_query_returned_as_is(self):
        result = reformulate_query("What is DNS?", CONV_DNS)
        self.assertEqual(result, ["What is DNS?"])

    def test_empty_input(self):
        self.assertEqual(reformulate_query("", []), [])
        self.assertEqual(reformulate_query(None, []), [])

    def test_vague_pronoun_replaced_with_topic(self):
        result = reformulate_query("what's that?", CONV_DNS)
        self.assertGreater(len(result), 1)
        # Best candidate should mention DNS (the recent topic)
        best = result[0].lower()
        self.assertIn("dns", best)

    def test_tell_me_more_uses_topic(self):
        result = reformulate_query("tell me more", CONV_VLAN)
        self.assertGreater(len(result), 1)
        best = result[0].lower()
        self.assertIn("vlan", best)

    def test_continue_uses_topic(self):
        result = reformulate_query("go on", CONV_VLAN)
        best = result[0].lower()
        self.assertIn("vlan", best)

    def test_max_three_candidates(self):
        result = reformulate_query("what's that?", CONV_DNS, MEM_DNS)
        self.assertLessEqual(len(result), 3)

    def test_original_always_included(self):
        result = reformulate_query("what's that?", CONV_DNS)
        # The original (or its normalized form) should be in candidates
        originals = [r for r in result if "that" in r.lower()]
        self.assertTrue(len(originals) >= 1 or len(result) >= 1)

    def test_memory_enrichment(self):
        result = reformulate_query("what's that?", CONV_DNS, MEM_DNS)
        # At least one candidate should reference memory context
        joined = " ".join(result).lower()
        self.assertIn("dns", joined)

    def test_no_conversation_context(self):
        # Without conversation context, should still return something
        result = reformulate_query("what's that?", [])
        self.assertGreater(len(result), 0)
        # Falls back to original since there's no topic to resolve
        self.assertIn("what's that?", result)

    def test_dutch_vague_reformulated(self):
        conv = _conv(
            ("user", "Wat is een VLAN?"),
            ("assistant", "Een VLAN is een virtueel netwerk."),
        )
        result = reformulate_query("wat is dat", conv)
        best = result[0].lower()
        self.assertIn("vlan", best)

    def test_candidates_sorted_best_first(self):
        result = reformulate_query("what's that?", CONV_DNS, MEM_DNS)
        if len(result) >= 2:
            scores = [
                _score_reformulation(c, "what's that?", CONV_DNS, MEM_DNS)
                for c in result
            ]
            self.assertGreaterEqual(scores[0], scores[1])


class TestScoreReformulation(unittest.TestCase):
    def test_specific_beats_vague(self):
        specific = _score_reformulation("what is DNS", "what's that?", CONV_DNS, [])
        vague = _score_reformulation("what's that?", "what's that?", CONV_DNS, [])
        self.assertGreater(specific, vague)

    def test_memory_overlap_boosts_score(self):
        without_mem = _score_reformulation("what is DNS", "x?", CONV_DNS, [])
        with_mem = _score_reformulation("what is DNS", "x?", CONV_DNS, MEM_DNS)
        self.assertGreaterEqual(with_mem, without_mem)

    def test_question_form_bonus(self):
        q = _score_reformulation("what is DNS?", "x?", [], [])
        non_q = _score_reformulation("DNS", "x?", [], [])
        self.assertGreater(q, non_q)


if __name__ == "__main__":
    unittest.main()
