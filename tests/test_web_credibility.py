"""Tests for anora_core.knowledge.web.score_source_credibility."""

import unittest

from anora_core.knowledge.web import score_source_credibility


class TestCredibilityEmpty(unittest.TestCase):
    """Edge cases: empty / invalid input."""

    def test_empty_string_returns_zero(self):
        self.assertEqual(score_source_credibility(""), 0.0)

    def test_none_returns_zero(self):
        self.assertEqual(score_source_credibility(None), 0.0)

    def test_whitespace_returns_zero(self):
        self.assertEqual(score_source_credibility("   "), 0.0)


class TestBelgianTrustedDomains(unittest.TestCase):
    """Belgian government & official portals score highest."""

    def test_belgium_be(self):
        self.assertGreaterEqual(score_source_credibility("https://www.belgium.be/en"), 0.90)

    def test_fgov_be(self):
        self.assertGreaterEqual(score_source_credibility("https://fgov.be/page"), 0.90)

    def test_vlaanderen_be(self):
        self.assertGreaterEqual(score_source_credibility("https://www.vlaanderen.be/info"), 0.90)

    def test_vrt_be_news(self):
        score = score_source_credibility("https://www.vrt.be/vrtnws/nl/article")
        self.assertGreaterEqual(score, 0.80)

    def test_standaard_be(self):
        score = score_source_credibility("https://www.standaard.be/article/123")
        self.assertGreaterEqual(score, 0.75)

    def test_subdomain_of_belgian_trusted(self):
        score = score_source_credibility("https://news.vrt.be/article")
        self.assertGreaterEqual(score, 0.80)

    def test_statbel(self):
        self.assertGreaterEqual(
            score_source_credibility("https://statbel.fgov.be/en/themes/population"),
            0.90,
        )


class TestInternationalTrustedDomains(unittest.TestCase):
    """Well-known international authoritative sources."""

    def test_wikipedia(self):
        score = score_source_credibility("https://en.wikipedia.org/wiki/Belgium")
        self.assertGreaterEqual(score, 0.75)

    def test_who(self):
        self.assertGreaterEqual(score_source_credibility("https://www.who.int/news"), 0.85)

    def test_reuters(self):
        self.assertGreaterEqual(score_source_credibility("https://www.reuters.com/world"), 0.80)

    def test_bbc(self):
        self.assertGreaterEqual(score_source_credibility("https://www.bbc.com/news"), 0.75)

    def test_nasa(self):
        self.assertGreaterEqual(score_source_credibility("https://www.nasa.gov/mission"), 0.85)

    def test_subdomain_of_international(self):
        score = score_source_credibility("https://news.bbc.co.uk/article")
        self.assertGreaterEqual(score, 0.75)


class TestTLDFallback(unittest.TestCase):
    """Unknown domains scored by TLD."""

    def test_gov_domain(self):
        score = score_source_credibility("https://www.some-agency.gov/data")
        self.assertGreaterEqual(score, 0.75)

    def test_edu_domain(self):
        score = score_source_credibility("https://university.edu/research")
        self.assertGreaterEqual(score, 0.70)

    def test_org_domain(self):
        score = score_source_credibility("https://somefoundation.org/report")
        self.assertGreaterEqual(score, 0.50)

    def test_com_domain_unknown(self):
        score = score_source_credibility("https://random-site-xyz.com/page")
        self.assertGreaterEqual(score, 0.40)
        self.assertLessEqual(score, 0.60)

    def test_io_domain(self):
        score = score_source_credibility("https://devtool.io/docs")
        self.assertLessEqual(score, 0.55)

    def test_blog_domain(self):
        score = score_source_credibility("https://myblog.blog/post")
        self.assertLessEqual(score, 0.45)


class TestBlockedDomains(unittest.TestCase):
    """Social media / blocked domains score low."""

    def test_youtube(self):
        self.assertLessEqual(score_source_credibility("https://www.youtube.com/watch?v=x"), 0.25)

    def test_reddit(self):
        self.assertLessEqual(score_source_credibility("https://www.reddit.com/r/belgium"), 0.25)

    def test_tiktok(self):
        self.assertLessEqual(score_source_credibility("https://www.tiktok.com/@user"), 0.25)

    def test_facebook(self):
        self.assertLessEqual(score_source_credibility("https://www.facebook.com/page"), 0.25)


class TestBareDomainsAndFormats(unittest.TestCase):
    """Various URL formats handled correctly."""

    def test_bare_domain(self):
        score = score_source_credibility("belgium.be")
        self.assertGreaterEqual(score, 0.90)

    def test_http_scheme(self):
        score = score_source_credibility("http://reuters.com/article")
        self.assertGreaterEqual(score, 0.80)

    def test_with_port(self):
        score = score_source_credibility("https://belgium.be:443/page")
        self.assertGreaterEqual(score, 0.90)

    def test_unknown_tld(self):
        score = score_source_credibility("https://something.xyz/page")
        self.assertEqual(score, 0.50)  # default


class TestScoreRange(unittest.TestCase):
    """All scores stay within [0.0, 1.0]."""

    _SAMPLE_URLS = [
        "https://belgium.be", "https://random.com", "https://reddit.com",
        "https://nasa.gov", "https://myblog.blog", "", None,
        "https://unknown.zz",
    ]

    def test_all_in_range(self):
        for url in self._SAMPLE_URLS:
            score = score_source_credibility(url)
            self.assertGreaterEqual(score, 0.0, f"Score <0 for {url!r}")
            self.assertLessEqual(score, 1.0, f"Score >1 for {url!r}")


if __name__ == "__main__":
    unittest.main()
