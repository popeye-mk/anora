"""Tests for multi-source fusion (Milestone 3B.2)."""
import unittest

from anora_core.knowledge.resolver import (
    FusedContext,
    fuse_sources,
    _is_useful,
    _text_to_tokens,
    _relevance_score,
    _detect_conflicts,
    _SOURCE_WEIGHTS,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

WEB = "Python is a high-level programming language created by Guido van Rossum."
MEM = "The user prefers Python 3.12 for all new projects."
KB = "Python is widely used in data science, web development, and automation."

QUERY = "What is Python?"


# ---------------------------------------------------------------------------
# Tests: _is_useful
# ---------------------------------------------------------------------------


class TestIsUseful(unittest.TestCase):
    def test_none_is_not_useful(self):
        self.assertFalse(_is_useful(None))

    def test_empty_string_is_not_useful(self):
        self.assertFalse(_is_useful(""))

    def test_whitespace_is_not_useful(self):
        self.assertFalse(_is_useful("   "))

    def test_too_short_is_not_useful(self):
        self.assertFalse(_is_useful("Hi"))

    def test_filler_phrase(self):
        self.assertFalse(_is_useful("No results."))
        self.assertFalse(_is_useful("not found"))
        self.assertFalse(_is_useful("I don't know"))
        self.assertFalse(_is_useful("None"))
        self.assertFalse(_is_useful("N/A"))

    def test_real_content_is_useful(self):
        self.assertTrue(_is_useful("Python is a programming language."))

    def test_custom_min_len(self):
        self.assertTrue(_is_useful("short ok", min_len=5))
        self.assertFalse(_is_useful("short ok", min_len=20))


# ---------------------------------------------------------------------------
# Tests: _text_to_tokens
# ---------------------------------------------------------------------------


class TestTextToTokens(unittest.TestCase):
    def test_basic_tokenization(self):
        tokens = _text_to_tokens("Hello World 123")
        self.assertEqual(tokens, {"hello", "world", "123"})

    def test_strips_punctuation(self):
        tokens = _text_to_tokens("Python, is great!")
        self.assertIn("python", tokens)
        self.assertIn("great", tokens)

    def test_empty_string(self):
        self.assertEqual(_text_to_tokens(""), set())


# ---------------------------------------------------------------------------
# Tests: _relevance_score
# ---------------------------------------------------------------------------


class TestRelevanceScore(unittest.TestCase):
    def test_full_overlap(self):
        score = _relevance_score("what is python", {"what", "is", "python"})
        self.assertAlmostEqual(score, 1.0)

    def test_partial_overlap(self):
        score = _relevance_score("python is great", {"what", "is", "python"})
        self.assertGreater(score, 0.0)
        self.assertLess(score, 1.0)

    def test_no_overlap(self):
        score = _relevance_score("cats and dogs", {"what", "is", "python"})
        self.assertAlmostEqual(score, 0.0)

    def test_empty_query_tokens(self):
        self.assertAlmostEqual(_relevance_score("some text", set()), 0.0)

    def test_empty_text(self):
        self.assertAlmostEqual(_relevance_score("", {"python"}), 0.0)


# ---------------------------------------------------------------------------
# Tests: _detect_conflicts
# ---------------------------------------------------------------------------


class TestDetectConflicts(unittest.TestCase):
    def test_no_conflict_single_source(self):
        snippets = [{"source": "kb", "text": "Python is a language."}]
        self.assertEqual(_detect_conflicts(snippets), [])

    def test_no_conflict_agreeing_sources(self):
        snippets = [
            {"source": "kb", "text": "Python is a high-level programming language used widely."},
            {"source": "web", "text": "Python is a popular high-level programming language known worldwide."},
        ]
        self.assertEqual(_detect_conflicts(snippets), [])

    def test_conflict_detected(self):
        snippets = [
            {"source": "kb", "text": "Python is a compiled programming language used for systems."},
            {"source": "web", "text": "Python is not a compiled programming language for systems."},
        ]
        notes = _detect_conflicts(snippets)
        self.assertGreater(len(notes), 0)
        self.assertIn("conflict", notes[0].lower())

    def test_unrelated_sources_no_conflict(self):
        snippets = [
            {"source": "kb", "text": "Belgium has a complex healthcare system with mutualities."},
            {"source": "web", "text": "Python is not a compiled language and runs interpreted."},
        ]
        # Low overlap — should not flag a conflict
        self.assertEqual(_detect_conflicts(snippets), [])


# ---------------------------------------------------------------------------
# Tests: fuse_sources - basic behavior
# ---------------------------------------------------------------------------


class TestFuseSourcesBasic(unittest.TestCase):
    def test_all_none_returns_empty(self):
        result = fuse_sources(None, None, None, "test query")
        self.assertIsInstance(result, FusedContext)
        self.assertEqual(result.merged_text, "")
        self.assertEqual(result.source_count, 0)
        self.assertEqual(result.ranked_snippets, [])

    def test_all_empty_strings_returns_empty(self):
        result = fuse_sources("", "", "", "test")
        self.assertEqual(result.source_count, 0)

    def test_filler_text_filtered(self):
        result = fuse_sources("No results.", "Not found", "N/A", "query")
        self.assertEqual(result.source_count, 0)

    def test_single_source_web(self):
        result = fuse_sources(WEB, None, None, QUERY)
        self.assertEqual(result.source_count, 1)
        self.assertIn("[WEB]", result.merged_text)
        self.assertEqual(len(result.ranked_snippets), 1)
        self.assertEqual(result.ranked_snippets[0]["source"], "web")

    def test_single_source_memory(self):
        result = fuse_sources(None, MEM, None, "Python version preference")
        self.assertEqual(result.source_count, 1)
        self.assertIn("[MEMORY]", result.merged_text)

    def test_single_source_kb(self):
        result = fuse_sources(None, None, KB, QUERY)
        self.assertEqual(result.source_count, 1)
        self.assertIn("[KB]", result.merged_text)


# ---------------------------------------------------------------------------
# Tests: fuse_sources - ranking
# ---------------------------------------------------------------------------


class TestFuseSourcesRanking(unittest.TestCase):
    def test_all_three_sources_present(self):
        result = fuse_sources(WEB, MEM, KB, QUERY)
        self.assertEqual(result.source_count, 3)
        sources_in_order = [s["source"] for s in result.ranked_snippets]
        self.assertEqual(len(sources_in_order), 3)

    def test_kb_ranked_higher_than_web_equal_relevance(self):
        """KB has weight 1.0, web 0.6 — KB should rank first when relevance is equal."""
        kb_text = "Python is a high-level general-purpose programming language for developers."
        web_text = "Python provides many powerful libraries and frameworks for building applications."
        result = fuse_sources(web_text, None, kb_text, "What is Python?")
        sources = [s["source"] for s in result.ranked_snippets]
        # KB should appear before web
        self.assertIn("kb", sources)
        self.assertIn("web", sources)
        self.assertLess(sources.index("kb"), sources.index("web"))

    def test_more_relevant_source_ranks_first(self):
        """If web is much more relevant to the query, it can outrank KB."""
        kb_text = "Belgium has a complex government structure with regions."
        web_text = "What is Python? Python is a programming language created by Guido van Rossum."
        result = fuse_sources(web_text, None, kb_text, "What is Python?")
        self.assertEqual(result.ranked_snippets[0]["source"], "web")

    def test_scores_are_between_0_and_1(self):
        result = fuse_sources(WEB, MEM, KB, QUERY)
        for snip in result.ranked_snippets:
            self.assertGreaterEqual(snip["score"], 0.0)
            self.assertLessEqual(snip["score"], 1.0)


# ---------------------------------------------------------------------------
# Tests: fuse_sources - deduplication
# ---------------------------------------------------------------------------


class TestFuseSourcesDedup(unittest.TestCase):
    def test_duplicate_paragraphs_removed(self):
        dup_text = "Python is a high-level programming language created by Guido van Rossum."
        result = fuse_sources(dup_text, None, dup_text, QUERY)
        # Should keep only one copy
        self.assertEqual(len(result.ranked_snippets), 1)

    def test_near_duplicate_paragraphs_removed(self):
        web = "Python is a high-level programming language created by Guido van Rossum in 1991."
        kb = "Python is a high-level programming language created by Guido van Rossum."
        result = fuse_sources(web, None, kb, QUERY)
        # Near-duplicates should be collapsed
        self.assertEqual(len(result.ranked_snippets), 1)


# ---------------------------------------------------------------------------
# Tests: fuse_sources - multi-paragraph splitting
# ---------------------------------------------------------------------------


class TestFuseSourcesMultiParagraph(unittest.TestCase):
    def test_multi_paragraph_source_split(self):
        web = (
            "Python was created in 1991.\n\n"
            "It supports multiple programming paradigms.\n\n"
            "Python is open source."
        )
        result = fuse_sources(web, None, None, QUERY)
        self.assertGreater(len(result.ranked_snippets), 1)
        for snip in result.ranked_snippets:
            self.assertEqual(snip["source"], "web")

    def test_single_paragraph_not_split(self):
        result = fuse_sources(WEB, None, None, QUERY)
        self.assertEqual(len(result.ranked_snippets), 1)


# ---------------------------------------------------------------------------
# Tests: fuse_sources - conflict detection
# ---------------------------------------------------------------------------


class TestFuseSourcesConflicts(unittest.TestCase):
    def test_no_conflicts_when_sources_agree(self):
        result = fuse_sources(WEB, MEM, KB, QUERY)
        self.assertEqual(result.conflict_notes, [])

    def test_conflict_flagged_when_sources_disagree(self):
        kb = "Python is a compiled statically typed language used for bare metal systems work."
        web = "Python is not a compiled language and it runs via an interpreter on all platforms."
        result = fuse_sources(web, None, kb, "Is Python compiled?")
        self.assertGreater(len(result.conflict_notes), 0)


# ---------------------------------------------------------------------------
# Tests: fuse_sources - merged_text format
# ---------------------------------------------------------------------------


class TestFuseSourcesMergedText(unittest.TestCase):
    def test_merged_text_contains_labels(self):
        result = fuse_sources(WEB, MEM, KB, QUERY)
        self.assertIn("[KB]", result.merged_text)
        self.assertIn("[WEB]", result.merged_text)
        self.assertIn("[MEMORY]", result.merged_text)

    def test_merged_text_paragraphs_separated(self):
        result = fuse_sources(WEB, MEM, KB, QUERY)
        self.assertIn("\n\n", result.merged_text)

    def test_merged_text_empty_when_no_sources(self):
        result = fuse_sources(None, None, None, "test")
        self.assertEqual(result.merged_text, "")


# ---------------------------------------------------------------------------
# Tests: FusedContext dataclass
# ---------------------------------------------------------------------------


class TestFusedContextDataclass(unittest.TestCase):
    def test_default_values(self):
        ctx = FusedContext(merged_text="hello")
        self.assertEqual(ctx.merged_text, "hello")
        self.assertEqual(ctx.ranked_snippets, [])
        self.assertEqual(ctx.source_count, 0)
        self.assertEqual(ctx.conflict_notes, [])

    def test_fields_writable(self):
        ctx = FusedContext(
            merged_text="test",
            ranked_snippets=[{"source": "kb", "text": "x", "score": 0.5}],
            source_count=1,
            conflict_notes=["note"],
        )
        self.assertEqual(ctx.source_count, 1)
        self.assertEqual(len(ctx.conflict_notes), 1)


# ---------------------------------------------------------------------------
# Tests: source weights
# ---------------------------------------------------------------------------


class TestSourceWeights(unittest.TestCase):
    def test_kb_weight_highest(self):
        self.assertGreater(_SOURCE_WEIGHTS["kb"], _SOURCE_WEIGHTS["memory"])
        self.assertGreater(_SOURCE_WEIGHTS["kb"], _SOURCE_WEIGHTS["web"])

    def test_memory_weight_higher_than_web(self):
        self.assertGreater(_SOURCE_WEIGHTS["memory"], _SOURCE_WEIGHTS["web"])


if __name__ == "__main__":
    unittest.main()
