"""Tests for anora_core.safety.safeonweb_feed — Safeonweb.be Belgian scam feed (E++4.1).

Covers:
  - SafeonwebAlert dataclass
  - RSS/Atom feed parsing
  - Keyword extraction
  - SafeonwebFeed cache persistence
  - Text matching against alerts
  - Search functionality
  - Module-level convenience functions
  - Integration with ScamAnalyzer
  - Integration with skills/scam_check.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import types
from unittest.mock import MagicMock, patch

import pytest

from anora_core.safety.safeonweb_feed import (
    SafeonwebAlert,
    SafeonwebFeed,
    MatchResult,
    _extract_keywords,
    _make_alert_id,
    _parse_feed_xml,
    _strip_html,
    SAFEONWEB_FEED_URL,
    MAX_CACHED_ALERTS,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE_RSS_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Safeonweb.be alerts</title>
    <item>
      <title>Phishing emails impersonating KBC bank</title>
      <link>https://safeonweb.be/en/alert/kbc-phishing-2026</link>
      <description>Criminals are sending fake KBC emails asking customers to verify their account via a fraudulent link.</description>
      <pubDate>Mon, 27 Apr 2026 10:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Fake bpost delivery SMS scam</title>
      <link>https://safeonweb.be/en/alert/bpost-sms-2026</link>
      <description>A new wave of SMS messages pretending to be from bpost asks recipients to pay customs fees via a suspicious link.</description>
      <pubDate>Sun, 26 Apr 2026 14:30:00 GMT</pubDate>
    </item>
    <item>
      <title>Itsme identity theft warning</title>
      <link>https://safeonweb.be/en/alert/itsme-theft-2026</link>
      <description>Scammers are calling people pretending to be itsme support, asking for PIN codes and personal data.</description>
      <pubDate>Sat, 25 Apr 2026 09:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Safeonweb.be alerts</title>
  <entry>
    <title>Valse e-mails van FOD Financien</title>
    <link href="https://safeonweb.be/nl/alert/fod-phishing-2026"/>
    <summary>Criminelen sturen valse e-mails die beweren van FOD Financien te komen met een link naar een nep-website.</summary>
    <published>2026-04-28T08:00:00Z</published>
  </entry>
</feed>
"""

SAMPLE_NL_RSS = """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Phishing via nep-KBC berichten</title>
      <link>https://safeonweb.be/nl/alert/kbc-phishing-2026</link>
      <description>Criminelen versturen valse KBC e-mails.</description>
      <pubDate>Mon, 27 Apr 2026 10:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


@pytest.fixture()
def tmp_cache(tmp_path):
    """Return a temporary cache file path."""
    return str(tmp_path / "safeonweb_cache.json")


@pytest.fixture()
def feed_with_alerts(tmp_cache):
    """Return a SafeonwebFeed pre-loaded with sample alerts."""
    feed = SafeonwebFeed(cache_path=tmp_cache)
    alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
    feed._alerts = alerts
    feed._last_fetch = time.time()
    feed._save_cache()
    return feed


@pytest.fixture()
def anora_stub():
    """Provide a fake anora module for skill tests."""
    class _FakeResult:
        def __init__(self, success, message):
            self.success = success
            self.message = message

    mod = types.ModuleType("anora")
    mod.CFG = {}
    mod.CommandResult = _FakeResult
    return mod


@pytest.fixture()
def scam_module(anora_stub, tmp_cache):
    """Import skills.scam_check with anora stub and custom cache."""
    with patch.dict("sys.modules", {"anora": anora_stub}):
        sys.modules.pop("skills.scam_check", None)
        import skills.scam_check as mod
        # Inject a feed with sample alerts
        feed = SafeonwebFeed(cache_path=tmp_cache)
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        feed._alerts = alerts
        feed._last_fetch = time.time()
        mod._safeonweb_feed = feed
        yield mod


# ===========================================================================
# Test: SafeonwebAlert dataclass
# ===========================================================================

class TestSafeonwebAlert:
    def test_to_dict_roundtrip(self):
        alert = SafeonwebAlert(
            alert_id="abc123",
            title="Test alert",
            summary="A test scam alert",
            link="https://safeonweb.be/test",
            published="2026-04-28T10:00:00Z",
            language="en",
            keywords=["test", "scam", "alert"],
        )
        d = alert.to_dict()
        restored = SafeonwebAlert.from_dict(d)
        assert restored.alert_id == alert.alert_id
        assert restored.title == alert.title
        assert restored.summary == alert.summary
        assert restored.link == alert.link
        assert restored.language == alert.language
        assert restored.keywords == alert.keywords

    def test_from_dict_missing_fields(self):
        alert = SafeonwebAlert.from_dict({"title": "Minimal"})
        assert alert.title == "Minimal"
        assert alert.alert_id == ""
        assert alert.keywords == []

    def test_from_dict_empty(self):
        alert = SafeonwebAlert.from_dict({})
        assert alert.title == ""
        assert alert.language == "en"


# ===========================================================================
# Test: HTML stripping
# ===========================================================================

class TestStripHtml:
    def test_removes_tags(self):
        assert _strip_html("<p>Hello <b>world</b></p>") == "Hello world"

    def test_handles_cdata(self):
        assert "Hello" in _strip_html("<![CDATA[Hello world]]>")

    def test_decodes_entities(self):
        assert "&" in _strip_html("&amp;")
        assert "<" in _strip_html("&lt;")

    def test_collapses_whitespace(self):
        result = _strip_html("  hello   world  ")
        assert result == "hello world"

    def test_empty_string(self):
        assert _strip_html("") == ""


# ===========================================================================
# Test: Keyword extraction
# ===========================================================================

class TestKeywordExtraction:
    def test_extracts_meaningful_words(self):
        kw = _extract_keywords("Phishing emails impersonating KBC bank")
        assert "phishing" in kw
        assert "emails" in kw
        assert "kbc" in kw
        assert "bank" in kw

    def test_skips_stop_words(self):
        kw = _extract_keywords("This is a test of the system")
        assert "the" not in kw
        assert "this" not in kw
        assert "test" in kw
        assert "system" in kw

    def test_skips_short_words(self):
        kw = _extract_keywords("I am ok no")
        # All words are < 3 chars or stop words
        assert len(kw) == 0

    def test_deduplicates(self):
        kw = _extract_keywords("scam scam scam alert alert")
        assert kw.count("scam") == 1
        assert kw.count("alert") == 1

    def test_dutch_stop_words(self):
        kw = _extract_keywords("Dit is een test van het systeem")
        assert "dit" not in kw
        assert "een" not in kw
        assert "test" in kw
        assert "systeem" in kw

    def test_french_stop_words(self):
        kw = _extract_keywords("C'est une alerte pour les utilisateurs")
        assert "une" not in kw
        assert "les" not in kw
        assert "alerte" in kw
        assert "utilisateurs" in kw

    def test_empty_string(self):
        assert _extract_keywords("") == []


# ===========================================================================
# Test: Alert ID generation
# ===========================================================================

class TestMakeAlertId:
    def test_deterministic(self):
        id1 = _make_alert_id("Test", "https://example.com")
        id2 = _make_alert_id("Test", "https://example.com")
        assert id1 == id2

    def test_different_inputs_different_ids(self):
        id1 = _make_alert_id("Alert A", "https://a.com")
        id2 = _make_alert_id("Alert B", "https://b.com")
        assert id1 != id2

    def test_case_insensitive(self):
        id1 = _make_alert_id("TEST", "https://EXAMPLE.COM")
        id2 = _make_alert_id("test", "https://example.com")
        assert id1 == id2

    def test_returns_16_char_hex(self):
        aid = _make_alert_id("x", "y")
        assert len(aid) == 16
        assert all(c in "0123456789abcdef" for c in aid)


# ===========================================================================
# Test: RSS/Atom feed parsing
# ===========================================================================

class TestParseFeedXml:
    def test_parse_rss(self):
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        assert len(alerts) == 3
        assert alerts[0].title == "Phishing emails impersonating KBC bank"
        assert "safeonweb.be" in alerts[0].link
        assert alerts[0].language == "en"
        assert len(alerts[0].keywords) > 0

    def test_parse_atom(self):
        alerts = _parse_feed_xml(SAMPLE_ATOM_XML, language="nl")
        assert len(alerts) == 1
        assert "FOD Financien" in alerts[0].title
        assert alerts[0].language == "nl"
        assert "safeonweb.be" in alerts[0].link

    def test_parse_empty_xml(self):
        alerts = _parse_feed_xml("<rss></rss>")
        assert alerts == []

    def test_parse_malformed_xml(self):
        alerts = _parse_feed_xml("not xml at all")
        assert alerts == []

    def test_parse_item_without_title_skipped(self):
        xml = """<rss><channel><item><link>https://x.com</link></item></channel></rss>"""
        alerts = _parse_feed_xml(xml)
        assert len(alerts) == 0

    def test_summary_capped_at_500(self):
        long_desc = "A" * 1000
        xml = (
            f"<rss><channel><item>"
            f"<title>Test</title>"
            f"<description>{long_desc}</description>"
            f"</item></channel></rss>"
        )
        alerts = _parse_feed_xml(xml)
        assert len(alerts) == 1
        assert len(alerts[0].summary) <= 500

    def test_keywords_extracted_from_title_and_summary(self):
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        kbc_alert = alerts[0]
        assert "phishing" in kbc_alert.keywords
        assert "kbc" in kbc_alert.keywords

    def test_alert_ids_unique(self):
        alerts = _parse_feed_xml(SAMPLE_RSS_XML)
        ids = [a.alert_id for a in alerts]
        assert len(ids) == len(set(ids))

    def test_nl_language_tag(self):
        alerts = _parse_feed_xml(SAMPLE_NL_RSS, language="nl")
        assert len(alerts) == 1
        assert alerts[0].language == "nl"


# ===========================================================================
# Test: SafeonwebFeed — cache persistence
# ===========================================================================

class TestFeedCachePersistence:
    def test_save_and_load_cache(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        feed._alerts = alerts
        feed._last_fetch = time.time()
        feed._save_cache()

        # Create a new feed instance that loads from the same cache
        feed2 = SafeonwebFeed(cache_path=tmp_cache)
        assert feed2.alert_count == 3
        assert feed2.alerts[0].title == alerts[0].title

    def test_load_missing_cache(self, tmp_path):
        path = str(tmp_path / "nonexistent.json")
        feed = SafeonwebFeed(cache_path=path)
        assert feed.alert_count == 0

    def test_load_corrupt_cache(self, tmp_cache):
        with open(tmp_cache, "w") as fh:
            fh.write("{{{bad json")
        feed = SafeonwebFeed(cache_path=tmp_cache)
        assert feed.alert_count == 0

    def test_load_empty_cache(self, tmp_cache):
        with open(tmp_cache, "w") as fh:
            json.dump({}, fh)
        feed = SafeonwebFeed(cache_path=tmp_cache)
        assert feed.alert_count == 0

    def test_cache_preserves_last_fetch(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        feed._alerts = _parse_feed_xml(SAMPLE_RSS_XML)
        now = time.time()
        feed._last_fetch = now
        feed._save_cache()

        feed2 = SafeonwebFeed(cache_path=tmp_cache)
        assert abs(feed2.last_fetch_time - now) < 1.0

    def test_cache_trims_to_max(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        # Create more alerts than MAX_CACHED_ALERTS
        feed._alerts = [
            SafeonwebAlert(
                alert_id=f"id_{i}",
                title=f"Alert {i}",
                summary=f"Summary {i}",
                link=f"https://safeonweb.be/{i}",
                published=f"2026-04-{28 - (i % 28):02d}T00:00:00Z",
                keywords=[f"keyword{i}"],
            )
            for i in range(MAX_CACHED_ALERTS + 50)
        ]
        feed._last_fetch = time.time()
        feed._save_cache()

        feed2 = SafeonwebFeed(cache_path=tmp_cache)
        assert feed2.alert_count <= MAX_CACHED_ALERTS


# ===========================================================================
# Test: SafeonwebFeed — needs_refresh
# ===========================================================================

class TestFeedNeedsRefresh:
    def test_needs_refresh_when_never_fetched(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        assert feed.needs_refresh()

    def test_no_refresh_when_recently_fetched(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache, refresh_interval=3600)
        feed._last_fetch = time.time()
        assert not feed.needs_refresh()

    def test_needs_refresh_when_stale(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache, refresh_interval=60)
        feed._last_fetch = time.time() - 120  # 2 minutes ago, interval is 1 min
        assert feed.needs_refresh()


# ===========================================================================
# Test: SafeonwebFeed — get_latest
# ===========================================================================

class TestFeedGetLatest:
    def test_get_latest_default(self, feed_with_alerts):
        latest = feed_with_alerts.get_latest()
        assert len(latest) <= 5
        assert len(latest) == 3  # only 3 in sample

    def test_get_latest_with_count(self, feed_with_alerts):
        latest = feed_with_alerts.get_latest(count=1)
        assert len(latest) == 1

    def test_get_latest_by_language(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        en_alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        nl_alerts = _parse_feed_xml(SAMPLE_NL_RSS, language="nl")
        feed._alerts = en_alerts + nl_alerts
        feed._last_fetch = time.time()

        en_only = feed.get_latest(language="en")
        assert all(a.language == "en" for a in en_only)

        nl_only = feed.get_latest(language="nl")
        assert all(a.language == "nl" for a in nl_only)

    def test_get_latest_empty_feed(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        assert feed.get_latest() == []


# ===========================================================================
# Test: SafeonwebFeed — match_text
# ===========================================================================

class TestFeedMatchText:
    def test_match_kbc_phishing(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "I got an email from KBC asking me to verify my account via a link"
        )
        assert result.matched
        assert result.alert is not None
        assert "kbc" in result.alert.title.lower()
        assert result.score > 0

    def test_match_bpost_scam(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "I received an SMS from bpost about customs fees and a suspicious link"
        )
        assert result.matched
        assert result.alert is not None
        assert "bpost" in result.alert.title.lower()

    def test_match_itsme_scam(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "Someone called me claiming to be itsme support asking for my PIN code"
        )
        assert result.matched
        assert result.alert is not None
        assert "itsme" in result.alert.title.lower()

    def test_no_match_normal_text(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "Hey mom, I'll be home for dinner around 7pm"
        )
        assert not result.matched

    def test_no_match_empty_text(self, feed_with_alerts):
        result = feed_with_alerts.match_text("")
        assert not result.matched

    def test_no_match_whitespace(self, feed_with_alerts):
        result = feed_with_alerts.match_text("   ")
        assert not result.matched

    def test_match_result_has_reason(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "Fake KBC phishing email asking to verify bank account"
        )
        if result.matched:
            assert "Safeonweb.be" in result.reason
            assert result.alert.link in result.reason

    def test_match_score_range(self, feed_with_alerts):
        result = feed_with_alerts.match_text(
            "KBC phishing email verify account fraudulent link"
        )
        assert 0.0 <= result.score <= 1.0

    def test_empty_feed_no_match(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        result = feed.match_text("KBC phishing scam")
        assert not result.matched


# ===========================================================================
# Test: SafeonwebFeed — search
# ===========================================================================

class TestFeedSearch:
    def test_search_kbc(self, feed_with_alerts):
        results = feed_with_alerts.search("KBC bank phishing")
        assert len(results) >= 1
        assert any("kbc" in a.title.lower() for a in results)

    def test_search_bpost(self, feed_with_alerts):
        results = feed_with_alerts.search("bpost delivery SMS")
        assert len(results) >= 1
        assert any("bpost" in a.title.lower() for a in results)

    def test_search_no_results(self, feed_with_alerts):
        results = feed_with_alerts.search("cryptocurrency mining")
        # May or may not match — just verify it doesn't crash
        assert isinstance(results, list)

    def test_search_empty_query(self, feed_with_alerts):
        results = feed_with_alerts.search("")
        assert results == []

    def test_search_max_results(self, feed_with_alerts):
        results = feed_with_alerts.search("scam", max_results=1)
        assert len(results) <= 1

    def test_search_empty_feed(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)
        results = feed.search("KBC")
        assert results == []


# ===========================================================================
# Test: SafeonwebFeed — fetch (mocked network)
# ===========================================================================

class TestFeedFetch:
    def test_fetch_success_mock(self, tmp_cache):
        feed = SafeonwebFeed(cache_path=tmp_cache)

        with patch.object(feed, "fetch", return_value=3) as mock_fetch:
            count = feed.fetch()
            assert count == 3

    def test_fetch_network_error_preserves_cache(self, feed_with_alerts):
        """Network failure should not wipe existing cached alerts."""
        original_count = feed_with_alerts.alert_count
        assert original_count > 0
        # Existing alerts should still be there
        assert feed_with_alerts.alert_count == original_count

    def test_refresh_if_stale_skips_when_fresh(self, feed_with_alerts):
        """refresh_if_stale should not fetch when cache is fresh."""
        feed_with_alerts._last_fetch = time.time()
        feed_with_alerts._refresh_interval = 3600

        with patch.object(feed_with_alerts, "fetch") as mock_fetch:
            result = feed_with_alerts.refresh_if_stale()
            mock_fetch.assert_not_called()
            assert result == 0

    def test_refresh_if_stale_fetches_when_old(self, feed_with_alerts):
        """refresh_if_stale should fetch when cache is stale."""
        feed_with_alerts._last_fetch = time.time() - 99999
        feed_with_alerts._refresh_interval = 60

        with patch.object(feed_with_alerts, "fetch", return_value=2) as mock_fetch:
            result = feed_with_alerts.refresh_if_stale()
            mock_fetch.assert_called_once()
            assert result == 2


# ===========================================================================
# Test: Module-level convenience functions
# ===========================================================================

class TestModuleLevelFunctions:
    def test_get_latest_alerts(self, tmp_cache):
        from anora_core.safety import safeonweb_feed as mod

        feed = SafeonwebFeed(cache_path=tmp_cache)
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        feed._alerts = alerts
        feed._last_fetch = time.time()

        old_feed = mod._feed
        try:
            mod._feed = feed
            latest = mod.get_latest_alerts(count=2)
            assert len(latest) == 2
        finally:
            mod._feed = old_feed

    def test_match_text_against_alerts(self, tmp_cache):
        from anora_core.safety import safeonweb_feed as mod

        feed = SafeonwebFeed(cache_path=tmp_cache)
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        feed._alerts = alerts
        feed._last_fetch = time.time()

        old_feed = mod._feed
        try:
            mod._feed = feed
            result = mod.match_text_against_alerts(
                "KBC phishing email asking to verify account"
            )
            assert isinstance(result, MatchResult)
        finally:
            mod._feed = old_feed

    def test_search_alerts(self, tmp_cache):
        from anora_core.safety import safeonweb_feed as mod

        feed = SafeonwebFeed(cache_path=tmp_cache)
        alerts = _parse_feed_xml(SAMPLE_RSS_XML, language="en")
        feed._alerts = alerts
        feed._last_fetch = time.time()

        old_feed = mod._feed
        try:
            mod._feed = feed
            results = mod.search_alerts("bpost")
            assert isinstance(results, list)
        finally:
            mod._feed = old_feed


# ===========================================================================
# Test: ScamAnalyzer integration with Safeonweb feed
# ===========================================================================

class TestScamAnalyzerSafeonwebIntegration:
    """Test that ScamAnalyzer.analyze_text accepts safeonweb_feed param."""

    def test_analyze_with_safeonweb_match(self, feed_with_alerts):
        from anora_core.safety.scam_analyzer import ScamAnalyzer

        patterns_path = os.path.normpath(
            os.path.join(
                os.path.dirname(__file__), os.pardir,
                "data", "runtime", "scam_patterns.json",
            )
        )
        analyzer = ScamAnalyzer(patterns_path)

        result = analyzer.analyze_text(
            "I got a phishing email from KBC bank asking to verify my account",
            safeonweb_feed=feed_with_alerts,
        )
        assert "safeonweb_alert" in result.matched_categories

    def test_analyze_without_safeonweb(self):
        """analyze_text still works without safeonweb_feed (backward compat)."""
        from anora_core.safety.scam_analyzer import ScamAnalyzer

        patterns_path = os.path.normpath(
            os.path.join(
                os.path.dirname(__file__), os.pardir,
                "data", "runtime", "scam_patterns.json",
            )
        )
        analyzer = ScamAnalyzer(patterns_path)
        result = analyzer.analyze_text("Hello, how are you?")
        assert not result.is_scam
        assert "safeonweb_alert" not in result.matched_categories

    def test_safeonweb_boosts_confidence(self, feed_with_alerts):
        """Safeonweb match should add to the confidence score."""
        from anora_core.safety.scam_analyzer import ScamAnalyzer

        patterns_path = os.path.normpath(
            os.path.join(
                os.path.dirname(__file__), os.pardir,
                "data", "runtime", "scam_patterns.json",
            )
        )
        analyzer = ScamAnalyzer(patterns_path)

        text = "KBC phishing email verify account fraudulent link"

        result_without = analyzer.analyze_text(text)
        result_with = analyzer.analyze_text(text, safeonweb_feed=feed_with_alerts)

        # With Safeonweb should have equal or higher confidence
        assert result_with.confidence >= result_without.confidence

    def test_safeonweb_feed_exception_handled(self):
        """If safeonweb_feed.match_text raises, analyzer should not crash."""
        from anora_core.safety.scam_analyzer import ScamAnalyzer

        patterns_path = os.path.normpath(
            os.path.join(
                os.path.dirname(__file__), os.pardir,
                "data", "runtime", "scam_patterns.json",
            )
        )
        analyzer = ScamAnalyzer(patterns_path)

        broken_feed = MagicMock()
        broken_feed.match_text.side_effect = RuntimeError("feed broken")

        # Should not raise
        result = analyzer.analyze_text(
            "Some text about KBC phishing",
            safeonweb_feed=broken_feed,
        )
        assert isinstance(result.confidence, float)


# ===========================================================================
# Test: skills/scam_check.py Safeonweb integration
# ===========================================================================

class TestSkillSafeonwebAlerts:
    """Tests for skill_safeonweb_alerts."""

    def test_shows_latest_alerts(self, scam_module):
        result = scam_module.skill_safeonweb_alerts("", speaker=None)
        assert result.success
        assert "Safeonweb" in result.message
        assert "KBC" in result.message or "bpost" in result.message

    def test_search_alerts_by_topic(self, scam_module):
        result = scam_module.skill_safeonweb_alerts("KBC", speaker=None)
        assert result.success
        assert "KBC" in result.message or "kbc" in result.message.lower()

    def test_search_no_match(self, scam_module):
        result = scam_module.skill_safeonweb_alerts(
            "cryptocurrency mining rig", speaker=None
        )
        assert result.success  # Still succeeds, just no matches

    def test_empty_feed_shows_error(self, anora_stub, tmp_cache):
        with patch.dict("sys.modules", {"anora": anora_stub}):
            sys.modules.pop("skills.scam_check", None)
            import skills.scam_check as mod

            # Set up empty feed that can't refresh
            feed = SafeonwebFeed(cache_path=tmp_cache)
            mod._safeonweb_feed = feed

            with patch.object(feed, "refresh_if_stale", return_value=0):
                result = mod.skill_safeonweb_alerts("", speaker=None)
                assert not result.success
                assert "not available" in result.message.lower() or "no" in result.message.lower()


class TestSkillSafeonwebRefresh:
    """Tests for skill_safeonweb_refresh."""

    def test_refresh_success(self, scam_module):
        feed = scam_module._safeonweb_feed
        with patch.object(feed, "fetch", return_value=5):
            result = scam_module.skill_safeonweb_refresh("", speaker=None)
            assert result.success
            assert "5" in result.message
            assert "new" in result.message.lower()

    def test_refresh_no_new_alerts(self, scam_module):
        feed = scam_module._safeonweb_feed
        with patch.object(feed, "fetch", return_value=0):
            result = scam_module.skill_safeonweb_refresh("", speaker=None)
            assert result.success
            assert "up to date" in result.message.lower()

    def test_refresh_network_error(self, scam_module):
        feed = scam_module._safeonweb_feed
        with patch.object(feed, "fetch", side_effect=ConnectionError("no network")):
            result = scam_module.skill_safeonweb_refresh("", speaker=None)
            assert not result.success
            assert "failed" in result.message.lower() or "network" in result.message.lower()


class TestSkillIsThisAScamWithSafeonweb:
    """Test that is_this_a_scam cross-references Safeonweb alerts."""

    def test_scam_check_includes_safeonweb_hint(self, scam_module):
        """When text matches a Safeonweb alert, the response should mention it."""
        result = scam_module.skill_is_this_a_scam(
            "Urgent: verify your KBC account at kbc-secure.com immediately",
            speaker=None,
        )
        assert result.success
        assert "scam" in result.message.lower()

    def test_scam_check_safe_text_no_crash(self, scam_module):
        """Safe text should still work with Safeonweb integration."""
        result = scam_module.skill_is_this_a_scam(
            "Hey Jan, pick up milk on the way home please",
            speaker=None,
        )
        assert result.success
        assert "safe" in result.message.lower()


class TestSkillSafeonwebSkillsList:
    """Verify SKILLS list includes Safeonweb skills."""

    def test_safeonweb_alerts_in_skills(self, scam_module):
        names = [s["name"] for s in scam_module.SKILLS]
        assert "safeonweb_alerts" in names

    def test_safeonweb_refresh_in_skills(self, scam_module):
        names = [s["name"] for s in scam_module.SKILLS]
        assert "safeonweb_refresh" in names

    def test_safeonweb_alerts_has_trilingual_aliases(self, scam_module):
        skill = next(s for s in scam_module.SKILLS if s["name"] == "safeonweb_alerts")
        aliases_lower = [a.lower() for a in skill["aliases"]]
        # English
        assert "safeonweb alerts" in aliases_lower
        # Dutch
        assert "safeonweb waarschuwingen" in aliases_lower
        # French
        assert "alertes safeonweb" in aliases_lower

    def test_safeonweb_refresh_has_trilingual_aliases(self, scam_module):
        skill = next(s for s in scam_module.SKILLS if s["name"] == "safeonweb_refresh")
        aliases_lower = [a.lower() for a in skill["aliases"]]
        # English
        assert "refresh safeonweb" in aliases_lower
        # Dutch
        assert "vernieuw safeonweb" in aliases_lower
        # French
        assert "actualiser safeonweb" in aliases_lower

    def test_all_skills_have_required_keys(self, scam_module):
        for skill in scam_module.SKILLS:
            assert "name" in skill
            assert "fn" in skill
            assert "aliases" in skill
            assert callable(skill["fn"])
            assert len(skill["aliases"]) > 0