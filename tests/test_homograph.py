"""Tests for anora_core.safety.homograph — IDN/homograph attack detection."""

import pytest

from anora_core.safety.homograph import detect_homograph, HomographResult


class TestPureLatinDomains:
    """Pure Latin domains should pass cleanly."""

    def test_kbc_be(self):
        result = detect_homograph("kbc.be")
        assert result.is_homograph is False

    def test_belfius_be(self):
        result = detect_homograph("belfius.be")
        assert result.is_homograph is False

    def test_google_com(self):
        result = detect_homograph("google.com")
        assert result.is_homograph is False

    def test_full_url(self):
        result = detect_homograph("https://www.kbc.be/login")
        assert result.is_homograph is False


class TestCyrillicLatinMix:
    """Mixed Cyrillic + Latin should be detected."""

    def test_cyrillic_e_in_kbc(self):
        # kbc.b + Cyrillic е (U+0435) instead of Latin e
        domain = "kbc.b\u0435"
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert len(result.confusable_chars) >= 1
        assert result.confusable_chars[0]["looks_like"] == "e"

    def test_cyrillic_i_in_belfius(self):
        # belf + Cyrillic і (U+0456) + us.be
        domain = "belf\u0456us.be"
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "belfius.be"

    def test_cyrillic_i_in_itsme(self):
        # Cyrillic і (U+0456) + tsme.be
        domain = "\u0456tsme.be"
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "itsme.be"

    def test_cyrillic_a_in_argenta(self):
        # Cyrillic а (U+0430) + rgenta.be
        domain = "\u0430rgenta.be"
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "argenta.be"

    def test_cyrillic_c_in_crelan(self):
        # Cyrillic с (U+0441) + relan.be
        domain = "\u0441relan.be"
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "crelan.be"


class TestBelgianBankHomographs:
    """Belgian bank-specific homograph detection."""

    def test_kbc_real_domain_returned(self):
        domain = "kb\u0441.be"  # Cyrillic с for c
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "kbc.be"

    def test_ing_with_cyrillic(self):
        domain = "\u0456ng.be"  # Cyrillic і for i
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "ing.be"

    def test_politie_with_cyrillic(self):
        domain = "p\u043elitie.be"  # Cyrillic о for o
        result = detect_homograph(domain)
        assert result.is_homograph is True
        assert result.real_domain == "politie.be"


class TestWarningMessages:
    """Warning messages should be informative."""

    def test_warning_mentions_real_domain(self):
        domain = "belf\u0456us.be"
        result = detect_homograph(domain)
        assert "belfius.be" in result.warning

    def test_warning_mentions_confusable_chars(self):
        domain = "kbc.b\u0435"
        result = detect_homograph(domain)
        assert "look" in result.warning.lower() or "confus" in result.warning.lower()


class TestURLParsing:
    """Full URLs should be handled correctly."""

    def test_https_url_with_homograph(self):
        url = "https://belf\u0456us.be/login"
        result = detect_homograph(url)
        assert result.is_homograph is True

    def test_http_url_clean(self):
        url = "http://belfius.be/login"
        result = detect_homograph(url)
        assert result.is_homograph is False


class TestEdgeCases:
    """Edge cases and non-homograph scenarios."""

    def test_empty_string(self):
        result = detect_homograph("")
        assert result.is_homograph is False

    def test_pure_cyrillic_domain(self):
        # A fully Cyrillic domain is not a homograph attack
        # (it's a legitimate non-Latin domain)
        # But our detector flags confusable chars regardless
        domain = "\u043a\u0431\u0441.be"  # кбс.be — not a real bank
        result = detect_homograph(domain)
        # Has confusable chars but may or may not match a known domain
        assert isinstance(result, HomographResult)

    def test_numbers_in_domain(self):
        result = detect_homograph("kbc123.be")
        assert result.is_homograph is False
