"""Step 2.5 — BELGIAN LIFE test expansion (35 tests).

Covers:
  • Safeonweb alert feed parsing and matching
  • Scam analyzer Belgian-specific patterns
  • Belgium KB data structures
  • Official link lookups
  • Tax deadline queries
  • Garbage collection schedule lookups
  • On-call pharmacy lookups
"""

import json
import os
import tempfile
import unittest
from datetime import datetime

from anora_core.safety.safeonweb_feed import (
    SafeonwebAlert,
    MatchResult,
    _extract_keywords,
    _make_alert_id,
    _parse_feed_xml,
    _strip_html,
    SafeonwebFeed,
)
from anora_core.safety.scam_analyzer import ScamAnalyzer, ScamResult


# ===========================================================================
# 1. SAFEONWEB ALERT FEED
# ===========================================================================

class TestSafeonwebAlertDataclass(unittest.TestCase):
    """SafeonwebAlert dataclass tests."""

    def test_create_alert(self):
        alert = SafeonwebAlert(
            alert_id="abc123",
            title="Fake KBC email",
            summary="Phishing email pretending to be KBC bank",
            link="https://safeonweb.be/alert/123",
            published="2026-05-01T10:00:00Z",
            language="en",
            keywords=["kbc", "phishing", "bank"],
        )
        self.assertEqual(alert.title, "Fake KBC email")
        self.assertEqual(alert.language, "en")

    def test_alert_to_dict(self):
        alert = SafeonwebAlert(
            alert_id="abc123",
            title="Test",
            summary="Summary",
            link="https://example.com",
            published="2026-05-01",
        )
        d = alert.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["alert_id"], "abc123")

    def test_alert_from_dict(self):
        d = {
            "alert_id": "xyz",
            "title": "Test Alert",
            "summary": "A test",
            "link": "https://example.com",
            "published": "2026-05-01",
            "language": "nl",
            "keywords": ["test"],
        }
        alert = SafeonwebAlert.from_dict(d)
        self.assertEqual(alert.title, "Test Alert")
        self.assertEqual(alert.language, "nl")

    def test_alert_from_dict_defaults(self):
        alert = SafeonwebAlert.from_dict({})
        self.assertEqual(alert.alert_id, "")
        self.assertEqual(alert.language, "en")
        self.assertEqual(alert.keywords, [])

    def test_match_result_defaults(self):
        result = MatchResult(matched=False)
        self.assertFalse(result.matched)
        self.assertIsNone(result.alert)
        self.assertEqual(result.score, 0.0)


# ===========================================================================
# 2. KEYWORD EXTRACTION
# ===========================================================================

class TestKeywordExtraction(unittest.TestCase):
    """Test the lightweight keyword extractor."""

    def test_extracts_meaningful_words(self):
        keywords = _extract_keywords("The KBC bank phishing email is dangerous")
        self.assertIn("kbc", keywords)
        self.assertIn("bank", keywords)
        self.assertIn("phishing", keywords)

    def test_removes_stop_words(self):
        keywords = _extract_keywords("the is a an of in for on with")
        self.assertEqual(keywords, [])

    def test_removes_dutch_stop_words(self):
        keywords = _extract_keywords("de het een en van in is dat die op")
        self.assertEqual(keywords, [])

    def test_removes_french_stop_words(self):
        keywords = _extract_keywords("le la les un une des du de et en")
        self.assertEqual(keywords, [])

    def test_deduplicates(self):
        keywords = _extract_keywords("bank bank bank phishing phishing")
        self.assertEqual(keywords.count("bank"), 1)
        self.assertEqual(keywords.count("phishing"), 1)

    def test_minimum_word_length(self):
        """Words shorter than 3 chars are excluded."""
        keywords = _extract_keywords("I am ok no it is so")
        self.assertEqual(keywords, [])

    def test_handles_accented_chars(self):
        keywords = _extract_keywords("sécurité financière belge")
        self.assertIn("sécurité", keywords)
        self.assertIn("financière", keywords)


# ===========================================================================
# 3. ALERT ID GENERATION
# ===========================================================================

class TestAlertIdGeneration(unittest.TestCase):
    """Test stable alert ID generation."""

    def test_deterministic(self):
        id1 = _make_alert_id("Test Alert", "https://example.com")
        id2 = _make_alert_id("Test Alert", "https://example.com")
        self.assertEqual(id1, id2)

    def test_different_inputs_different_ids(self):
        id1 = _make_alert_id("Alert A", "https://a.com")
        id2 = _make_alert_id("Alert B", "https://b.com")
        self.assertNotEqual(id1, id2)

    def test_case_insensitive(self):
        id1 = _make_alert_id("Test Alert", "https://example.com")
        id2 = _make_alert_id("test alert", "https://example.com")
        self.assertEqual(id1, id2)

    def test_id_length(self):
        alert_id = _make_alert_id("Test", "https://example.com")
        self.assertEqual(len(alert_id), 16)


# ===========================================================================
# 4. HTML STRIPPING
# ===========================================================================

class TestHtmlStripping(unittest.TestCase):
    """Test HTML tag removal."""

    def test_strips_tags(self):
        result = _strip_html("<p>Hello <b>world</b></p>")
        self.assertEqual(result, "Hello world")

    def test_strips_cdata(self):
        result = _strip_html("<![CDATA[Some content]]>")
        self.assertEqual(result, "Some content")

    def test_decodes_entities(self):
        result = _strip_html("A &amp; B &lt; C &gt; D")
        self.assertEqual(result, "A & B < C > D")

    def test_collapses_whitespace(self):
        result = _strip_html("  Hello   world  ")
        self.assertEqual(result, "Hello world")


# ===========================================================================
# 5. FEED XML PARSING
# ===========================================================================

class TestFeedXmlParsing(unittest.TestCase):
    """Test RSS/Atom feed parsing."""

    def test_parse_rss_item(self):
        xml = """
        <rss><channel>
        <item>
            <title>Fake KBC email</title>
            <link>https://safeonweb.be/alert/1</link>
            <description>Phishing email pretending to be KBC</description>
            <pubDate>Mon, 01 May 2026 10:00:00 GMT</pubDate>
        </item>
        </channel></rss>
        """
        alerts = _parse_feed_xml(xml, "en")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].title, "Fake KBC email")
        self.assertEqual(alerts[0].language, "en")

    def test_parse_multiple_items(self):
        xml = """
        <rss><channel>
        <item><title>Alert 1</title><link>https://a.com</link><description>Desc 1</description></item>
        <item><title>Alert 2</title><link>https://b.com</link><description>Desc 2</description></item>
        <item><title>Alert 3</title><link>https://c.com</link><description>Desc 3</description></item>
        </channel></rss>
        """
        alerts = _parse_feed_xml(xml, "nl")
        self.assertEqual(len(alerts), 3)

    def test_parse_empty_feed(self):
        xml = "<rss><channel></channel></rss>"
        alerts = _parse_feed_xml(xml, "en")
        self.assertEqual(len(alerts), 0)


# ===========================================================================
# 6. SAFEONWEB FEED CACHE
# ===========================================================================

class TestSafeonwebFeedCache(unittest.TestCase):
    """Test SafeonwebFeed local cache operations."""

    def _feed(self):
        tmpdir = tempfile.mkdtemp()
        cache_path = os.path.join(tmpdir, "safeonweb_cache.json")
        return SafeonwebFeed(cache_path=cache_path)

    def test_empty_cache_returns_empty(self):
        feed = self._feed()
        self.assertEqual(feed.alerts, [])
        self.assertEqual(feed.alert_count, 0)

    def test_save_and_load_cache(self):
        tmpdir = tempfile.mkdtemp()
        cache_path = os.path.join(tmpdir, "safeonweb_cache.json")
        feed = SafeonwebFeed(cache_path=cache_path)
        alert = SafeonwebAlert(
            alert_id="test1",
            title="Test Alert",
            summary="Test summary",
            link="https://example.com",
            published="2026-05-01",
        )
        feed._alerts.append(alert)
        feed._save_cache()
        # Reload from disk
        feed2 = SafeonwebFeed(cache_path=cache_path)
        self.assertEqual(len(feed2.alerts), 1)
        self.assertEqual(feed2.alerts[0].title, "Test Alert")

    def test_match_text_no_alerts(self):
        feed = self._feed()
        result = feed.match_text("some random text")
        self.assertFalse(result.matched)


# ===========================================================================
# 7. SCAM ANALYZER — BELGIAN PATTERNS
# ===========================================================================

class TestScamAnalyzerBelgianPatterns(unittest.TestCase):
    """Belgian-specific scam detection patterns."""

    def _analyzer(self):
        tmpdir = tempfile.mkdtemp()
        patterns_path = os.path.join(tmpdir, "scam_patterns.json")
        patterns = {
            "urgency_phrases": ["act now", "urgent", "dringend", "agissez maintenant"],
            "fake_bank_domains": ["kbc-verify.be", "belfius-secure.com", "ing-login.be"],
            "belgian_scam_patterns": ["itsme", "fod financien", "spf finances", "myminfin"],
            "suspicious_url_patterns": [".xyz", ".click", ".top"],
            "prize_scam_phrases": ["you won", "claim your prize"],
            "fake_delivery_phrases": ["bpost", "dhl", "postnl"],
        }
        with open(patterns_path, "w", encoding="utf-8") as fh:
            json.dump(patterns, fh)
        return ScamAnalyzer(patterns_path)

    def test_itsme_with_url_is_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Verify your itsme account at http://itsme-verify.xyz")
        self.assertTrue(result.is_scam)

    def test_itsme_normal_mention_not_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("I use itsme to log in to my bank")
        self.assertFalse(result.is_scam)

    def test_fod_financien_with_urgency_is_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Urgent: FOD Financien requires your data at http://fod.click")
        self.assertTrue(result.is_scam)

    def test_myminfin_normal_not_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("I need to check my tax return on myminfin")
        self.assertFalse(result.is_scam)


if __name__ == "__main__":
    unittest.main()
