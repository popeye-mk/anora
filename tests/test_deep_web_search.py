"""Tests for anora_core.knowledge.web.deep_web_search — multi-page research."""

import unittest
from unittest.mock import patch, MagicMock

from anora_core.knowledge.web import (
    deep_web_search,
    DeepWebResult,
    WebSource,
    _detect_conflicts,
    _extract_key_claims,
    _synthesize_sources,
)


class TestDeepWebSearchEmpty(unittest.TestCase):
    """Edge cases: empty / missing input."""

    def test_empty_query_returns_empty_result(self):
        result = deep_web_search("")
        self.assertIsInstance(result, DeepWebResult)
        self.assertEqual(result.sources, [])
        self.assertEqual(result.synthesis, "")
        self.assertEqual(result.conflicts, [])

    def test_none_query_returns_empty_result(self):
        result = deep_web_search(None)
        self.assertIsInstance(result, DeepWebResult)
        self.assertEqual(result.sources, [])

    @patch("anora_core.knowledge.web.web_search_with_snippets", return_value=[])
    def test_no_results_returns_empty(self, mock_search):
        result = deep_web_search("obscure topic xyz")
        self.assertEqual(result.sources, [])
        self.assertEqual(result.synthesis, "")
        mock_search.assert_called_once()


class TestDeepWebSearchBasic(unittest.TestCase):
    """Normal operation with mocked web results."""

    _MOCK_RESULTS = [
        {
            "title": "Page One",
            "href": "https://example.com/one",
            "snippet": "Page one snippet about Belgium population 11.5 million.",
            "content": "Belgium has a population of 11.5 million people. It is in Western Europe.",
        },
        {
            "title": "Page Two",
            "href": "https://example.com/two",
            "snippet": "Page two snippet about Belgium.",
            "content": "Belgium is known for chocolate and waffles. The capital is Brussels.",
        },
        {
            "title": "Page Three",
            "href": "https://example.com/three",
            "snippet": "Third source on Belgium.",
            "content": "Belgium has three official languages: Dutch, French, and German.",
        },
    ]

    @patch("anora_core.knowledge.web.web_search_with_snippets")
    def test_returns_structured_result(self, mock_search):
        mock_search.return_value = self._MOCK_RESULTS
        result = deep_web_search("Belgium facts", max_pages=3)

        self.assertIsInstance(result, DeepWebResult)
        self.assertEqual(result.query, "Belgium facts")
        self.assertEqual(len(result.sources), 3)
        self.assertIsInstance(result.sources[0], WebSource)
        self.assertEqual(result.sources[0].title, "Page One")
        self.assertEqual(result.sources[0].url, "https://example.com/one")

    @patch("anora_core.knowledge.web.web_search_with_snippets")
    def test_synthesis_contains_query(self, mock_search):
        mock_search.return_value = self._MOCK_RESULTS[:2]
        result = deep_web_search("Belgium facts", max_pages=2)

        self.assertIn("Belgium facts", result.synthesis)
        self.assertIn("Sources consulted: 2", result.synthesis)

    @patch("anora_core.knowledge.web.web_search_with_snippets")
    def test_max_pages_capped_at_5(self, mock_search):
        mock_search.return_value = []
        deep_web_search("test", max_pages=10)
        call_args = mock_search.call_args
        self.assertLessEqual(call_args.kwargs.get("max_results", call_args[1].get("max_results", 0)), 5)

    @patch("anora_core.knowledge.web.web_search_with_snippets")
    def test_max_pages_at_least_1(self, mock_search):
        mock_search.return_value = []
        deep_web_search("test", max_pages=0)
        call_args = mock_search.call_args
        self.assertGreaterEqual(call_args.kwargs.get("max_results", call_args[1].get("max_results", 0)), 1)

    @patch("anora_core.knowledge.web.web_search_with_snippets")
    def test_single_source_no_conflicts(self, mock_search):
        mock_search.return_value = [self._MOCK_RESULTS[0]]
        result = deep_web_search("Belgium population")
        self.assertEqual(result.conflicts, [])


class TestConflictDetection(unittest.TestCase):
    """Test _detect_conflicts for numeric disagreements."""

    def test_no_conflicts_when_agreeing(self):
        s1 = WebSource("A", "http://a", "", "Belgium population is 11.5 million people.")
        s2 = WebSource("B", "http://b", "", "Belgium population is 11.5 million people.")
        conflicts = _detect_conflicts([s1, s2])
        self.assertEqual(conflicts, [])

    def test_detects_numeric_conflict(self):
        s1 = WebSource("A", "http://a", "", "Belgium population is 11.5 million people.")
        s2 = WebSource("B", "http://b", "", "Belgium population is 12.1 million people.")
        conflicts = _detect_conflicts([s1, s2])
        self.assertGreater(len(conflicts), 0)
        self.assertIn("Source [1]", conflicts[0])
        self.assertIn("Source [2]", conflicts[0])

    def test_single_source_no_conflicts(self):
        s1 = WebSource("A", "http://a", "", "Some factual content here today.")
        conflicts = _detect_conflicts([s1])
        self.assertEqual(conflicts, [])

    def test_empty_sources_no_conflicts(self):
        conflicts = _detect_conflicts([])
        self.assertEqual(conflicts, [])

    def test_conflicts_capped_at_5(self):
        # Create many disagreeing claims
        content_a = ". ".join(
            f"The value of metric{i} is {100 + i} units reported" for i in range(20)
        ) + "."
        content_b = ". ".join(
            f"The value of metric{i} is {200 + i} units reported" for i in range(20)
        ) + "."
        s1 = WebSource("A", "http://a", "", content_a)
        s2 = WebSource("B", "http://b", "", content_b)
        conflicts = _detect_conflicts([s1, s2])
        self.assertLessEqual(len(conflicts), 5)


class TestExtractKeyClaims(unittest.TestCase):
    """Test _extract_key_claims helper."""

    def test_splits_sentences(self):
        text = "Belgium is in Europe. It has three languages. Brussels is the capital."
        claims = _extract_key_claims(text)
        self.assertEqual(len(claims), 3)

    def test_filters_short_claims(self):
        text = "Yes. No. Belgium is a country in Western Europe."
        claims = _extract_key_claims(text)
        self.assertEqual(len(claims), 1)

    def test_empty_input(self):
        self.assertEqual(_extract_key_claims(""), [])
        self.assertEqual(_extract_key_claims(None), [])


class TestSynthesizeSources(unittest.TestCase):
    """Test _synthesize_sources formatting."""

    def test_empty_sources(self):
        self.assertEqual(_synthesize_sources("q", [], []), "")

    def test_includes_source_titles_and_urls(self):
        sources = [
            WebSource("Title A", "http://a.com", "snip", "Content about topic."),
        ]
        result = _synthesize_sources("my query", sources, [])
        self.assertIn("Title A", result)
        self.assertIn("http://a.com", result)
        self.assertIn("my query", result)

    def test_includes_conflicts_section(self):
        sources = [WebSource("A", "http://a", "", "text")]
        conflicts = ["Source [1] says X vs Source [2] says Y"]
        result = _synthesize_sources("q", sources, conflicts)
        self.assertIn("Conflicting information detected:", result)
        self.assertIn("Source [1] says X", result)

    def test_long_content_truncated(self):
        long_content = "A" * 2000
        sources = [WebSource("A", "http://a", "", long_content)]
        result = _synthesize_sources("q", sources, [])
        # Should be significantly shorter than the original 2000-char content
        self.assertLess(len(result), 1500)


if __name__ == "__main__":
    unittest.main()
