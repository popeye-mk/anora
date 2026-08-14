"""Tests for anora_core.knowledge.news — RSS headline fetching & episodic storage."""

import unittest
from unittest.mock import patch, MagicMock
from xml.etree import ElementTree as ET

from anora_core.knowledge.news import (
    NewsHeadline,
    DEFAULT_RSS_FEEDS,
    _parse_rss,
    _source_label,
    fetch_news_headlines,
    store_news_as_episodes,
    refresh_news,
)


# ---------------------------------------------------------------------------
# Sample RSS XML payloads
# ---------------------------------------------------------------------------

_RSS_SAMPLE = """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>Belgium wins Euro 2026</title>
      <link>https://example.com/euro2026</link>
      <description>Belgium defeated France 3-1 in the final.</description>
      <pubDate>Thu, 03 Apr 2026 10:00:00 GMT</pubDate>
    </item>
    <item>
      <title>New tram line opens in Brussels</title>
      <link>https://example.com/tram</link>
      <description>Line 10 connects Schaerbeek to ULB campus.</description>
      <pubDate>Thu, 03 Apr 2026 08:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Short</title>
      <link>https://example.com/short</link>
      <description>Tiny blurb.</description>
    </item>
  </channel>
</rss>
"""

_ATOM_SAMPLE = """\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Feed</title>
  <entry>
    <title>Atom headline one</title>
    <link href="https://atom.example.com/1"/>
    <summary>Summary of atom article one.</summary>
    <updated>2026-04-03T09:00:00Z</updated>
  </entry>
</feed>
"""

_INVALID_XML = "<not-valid-xml<>>"


# =========================================================================
# _parse_rss
# =========================================================================

class TestParseRss(unittest.TestCase):
    """Parse RSS and Atom XML into NewsHeadline lists."""

    def test_parses_rss_items(self):
        headlines = _parse_rss(_RSS_SAMPLE, "example.com")
        self.assertEqual(len(headlines), 3)
        self.assertEqual(headlines[0].title, "Belgium wins Euro 2026")
        self.assertEqual(headlines[0].url, "https://example.com/euro2026")
        self.assertIn("3-1", headlines[0].summary)
        self.assertEqual(headlines[0].source, "example.com")
        self.assertIn("news", headlines[0].tags)

    def test_parses_atom_entries(self):
        headlines = _parse_rss(_ATOM_SAMPLE, "atom.example.com")
        self.assertEqual(len(headlines), 1)
        self.assertEqual(headlines[0].title, "Atom headline one")
        self.assertEqual(headlines[0].url, "https://atom.example.com/1")
        self.assertIn("Summary of atom article one", headlines[0].summary)

    def test_invalid_xml_returns_empty(self):
        headlines = _parse_rss(_INVALID_XML, "bad")
        self.assertEqual(headlines, [])

    def test_empty_xml_returns_empty(self):
        headlines = _parse_rss("<rss><channel></channel></rss>", "empty")
        self.assertEqual(headlines, [])

    def test_strips_html_from_description(self):
        xml = """\
<rss version="2.0"><channel><item>
  <title>HTML desc</title>
  <link>https://x.com</link>
  <description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description>
</item></channel></rss>"""
        headlines = _parse_rss(xml, "x")
        self.assertNotIn("<", headlines[0].summary)

    def test_long_description_truncated(self):
        long_desc = "A" * 500
        xml = f"""\
<rss version="2.0"><channel><item>
  <title>Long</title>
  <link>https://x.com</link>
  <description>{long_desc}</description>
</item></channel></rss>"""
        headlines = _parse_rss(xml, "x")
        self.assertLessEqual(len(headlines[0].summary), 304)  # 300 + "..."


# =========================================================================
# _source_label
# =========================================================================

class TestSourceLabel(unittest.TestCase):

    def test_extracts_domain(self):
        self.assertEqual(_source_label("https://www.vrt.be/rss"), "vrt.be")

    def test_plain_url(self):
        self.assertEqual(_source_label("https://brusselstimes.com/feed"), "brusselstimes.com")


# =========================================================================
# fetch_news_headlines (mocked HTTP)
# =========================================================================

class TestFetchNewsHeadlines(unittest.TestCase):

    @patch("anora_core.knowledge.news.web_breaker")
    @patch("anora_core.knowledge.news.httpx")
    def test_fetches_from_feeds(self, mock_httpx, mock_breaker):
        mock_breaker.allow_request.return_value = True
        resp = MagicMock()
        resp.status_code = 200
        resp.text = _RSS_SAMPLE
        mock_httpx.get.return_value = resp

        headlines = fetch_news_headlines(
            feeds=["https://example.com/rss"],
            max_per_feed=2,
        )
        self.assertEqual(len(headlines), 2)
        self.assertEqual(headlines[0].title, "Belgium wins Euro 2026")

    @patch("anora_core.knowledge.news.web_breaker")
    def test_circuit_breaker_open_returns_empty(self, mock_breaker):
        mock_breaker.allow_request.return_value = False
        headlines = fetch_news_headlines(feeds=["https://example.com/rss"])
        self.assertEqual(headlines, [])

    @patch("anora_core.knowledge.news.web_breaker")
    @patch("anora_core.knowledge.news.httpx")
    def test_http_error_skips_feed(self, mock_httpx, mock_breaker):
        mock_breaker.allow_request.return_value = True
        resp = MagicMock()
        resp.status_code = 503
        mock_httpx.get.return_value = resp

        headlines = fetch_news_headlines(feeds=["https://bad.com/rss"])
        self.assertEqual(headlines, [])

    @patch("anora_core.knowledge.news.web_breaker")
    @patch("anora_core.knowledge.news.httpx")
    def test_exception_records_failure(self, mock_httpx, mock_breaker):
        mock_breaker.allow_request.return_value = True
        mock_httpx.get.side_effect = ConnectionError("timeout")

        headlines = fetch_news_headlines(feeds=["https://down.com/rss"])
        self.assertEqual(headlines, [])
        mock_breaker.record_failure.assert_called()

    @patch("anora_core.knowledge.news.web_breaker")
    @patch("anora_core.knowledge.news.httpx")
    def test_max_per_feed_clamped(self, mock_httpx, mock_breaker):
        mock_breaker.allow_request.return_value = True
        resp = MagicMock()
        resp.status_code = 200
        resp.text = _RSS_SAMPLE
        mock_httpx.get.return_value = resp

        headlines = fetch_news_headlines(feeds=["https://x.com/rss"], max_per_feed=0)
        # Should clamp to 1
        self.assertEqual(len(headlines), 1)


# =========================================================================
# store_news_as_episodes
# =========================================================================

class TestStoreNewsAsEpisodes(unittest.TestCase):

    @patch("anora_core.memory.episodic_store.episodic_add")
    def test_stores_headlines(self, mock_add):
        headlines = [
            NewsHeadline(title="Headline A", url="http://a.com", source="a.com"),
            NewsHeadline(title="Headline B", url="http://b.com", source="b.com"),
        ]
        count = store_news_as_episodes(headlines)
        self.assertEqual(count, 2)
        self.assertEqual(mock_add.call_count, 2)

        # Verify first call
        call_kw = mock_add.call_args_list[0]
        self.assertEqual(call_kw[1]["event_type"], "news")
        self.assertIn("Headline A", call_kw[1]["summary"])
        self.assertIn("news", call_kw[1]["tags"])

    @patch("anora_core.memory.episodic_store.episodic_add")
    def test_empty_list_returns_zero(self, mock_add):
        count = store_news_as_episodes([])
        self.assertEqual(count, 0)
        mock_add.assert_not_called()

    @patch("anora_core.memory.episodic_store.episodic_add", side_effect=Exception("db error"))
    def test_failure_doesnt_crash(self, mock_add):
        headlines = [NewsHeadline(title="Fail", source="x")]
        count = store_news_as_episodes(headlines)
        self.assertEqual(count, 0)


# =========================================================================
# refresh_news (integration of fetch + store)
# =========================================================================

class TestRefreshNews(unittest.TestCase):

    @patch("anora_core.knowledge.news.store_news_as_episodes", return_value=3)
    @patch("anora_core.knowledge.news.fetch_news_headlines")
    def test_refresh_calls_both(self, mock_fetch, mock_store):
        mock_fetch.return_value = [
            NewsHeadline(title=f"H{i}") for i in range(3)
        ]
        count = refresh_news(feeds=["https://x.com/rss"], max_per_feed=3)
        self.assertEqual(count, 3)
        mock_fetch.assert_called_once()
        mock_store.assert_called_once()


# =========================================================================
# DEFAULT_RSS_FEEDS constant
# =========================================================================

class TestDefaults(unittest.TestCase):

    def test_default_feeds_are_belgian(self):
        self.assertGreater(len(DEFAULT_RSS_FEEDS), 0)
        # At least one Belgian domain
        belgian = [f for f in DEFAULT_RSS_FEEDS if ".be" in f]
        self.assertGreater(len(belgian), 0)


if __name__ == "__main__":
    unittest.main()
