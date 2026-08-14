"""Tests for anora_core.safety.proactive_scanner — combined proactive scanning."""

import pytest

from anora_core.safety.proactive_scanner import (
    ScanResult,
    FinancialFlag,
    AuthorityScamResult,
    UrgencyLevel,
    RomanceScamResult,
    extract_urls,
    scan_urls,
    detect_financial_discussion,
    detect_authority_impersonation,
    track_urgency_escalation,
    reset_urgency_session,
    detect_romance_scam,
    reset_romance_session,
    scan_input,
)


# ---------------------------------------------------------------------------
# URL extraction
# ---------------------------------------------------------------------------

class TestExtractUrls:
    def test_https_url(self):
        urls = extract_urls("Check https://example.com/page for info")
        assert len(urls) >= 1
        assert any("example.com" in u for u in urls)

    def test_www_url(self):
        urls = extract_urls("Visit www.kbc.be for banking")
        assert len(urls) >= 1

    def test_bare_domain(self):
        urls = extract_urls("Go to kbc.be for info")
        assert len(urls) >= 1

    def test_multiple_urls(self):
        urls = extract_urls("Check https://a.com and https://b.com")
        assert len(urls) >= 2

    def test_no_urls(self):
        urls = extract_urls("Hello, how are you today?")
        assert len(urls) == 0


# ---------------------------------------------------------------------------
# URL scanning
# ---------------------------------------------------------------------------

class TestScanUrls:
    def test_clean_url_no_threats(self):
        threats = scan_urls("Visit https://kbc.be for banking")
        assert len(threats) == 0

    def test_homograph_url_detected(self):
        # Cyrillic е in kbc.bе
        threats = scan_urls("Click https://kbc.b\u0435/login")
        assert len(threats) >= 1
        assert threats[0]["reason"] == "homograph_attack"
        assert threats[0]["risk_level"] == "high"

    def test_blocklisted_url(self):
        def mock_blocklist(domain):
            return domain == "evil.com"

        threats = scan_urls("Go to https://evil.com/phish", blocklist_check=mock_blocklist)
        assert len(threats) >= 1
        assert threats[0]["risk_level"] == "high"

    def test_guardian_alerted_for_homograph(self):
        threats = scan_urls("Check belf\u0456us.be/login")
        assert len(threats) >= 1
        assert threats[0]["homograph"] is not None
        assert threats[0]["homograph"].real_domain == "belfius.be"


# ---------------------------------------------------------------------------
# Financial discussion detection
# ---------------------------------------------------------------------------

class TestFinancialDetection:
    def test_gift_card_high_risk(self):
        result = detect_financial_discussion("Buy a Google Play card and send me the code")
        assert result.is_financial is True
        assert result.risk_level == "high"

    def test_crypto_high_risk(self):
        result = detect_financial_discussion("Send 0.5 bitcoin to this wallet")
        assert result.is_financial is True
        assert result.risk_level == "high"

    def test_western_union_high_risk(self):
        result = detect_financial_discussion("Wire money via Western Union")
        assert result.is_financial is True
        assert result.risk_level == "high"

    def test_large_amount_medium_risk(self):
        result = detect_financial_discussion("I need to transfer €5000 to this account")
        assert result.is_financial is True
        assert result.risk_level in ("medium", "high")

    def test_normal_banking_low_risk(self):
        result = detect_financial_discussion("What is my bank account number?")
        assert result.is_financial is True
        assert result.risk_level == "low"

    def test_non_financial_text(self):
        result = detect_financial_discussion("What's the weather like today?")
        assert result.is_financial is False

    def test_dutch_cadeaubon(self):
        result = detect_financial_discussion("Koop een cadeaubon en stuur de code")
        assert result.is_financial is True
        assert result.risk_level == "high"

    def test_french_carte_cadeau(self):
        result = detect_financial_discussion("Achetez une carte cadeau iTunes")
        assert result.is_financial is True
        assert result.risk_level == "high"

    def test_dutch_overschrijving(self):
        result = detect_financial_discussion("Doe een overschrijving naar dit nummer")
        assert result.is_financial is True


# ---------------------------------------------------------------------------
# Authority impersonation detection
# ---------------------------------------------------------------------------

class TestAuthorityImpersonation:
    def test_police_plus_urgency(self):
        text = "This is the police. Your account is blocked. Click here to verify."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True
        assert result.risk_level == "high"

    def test_bank_plus_pin_request(self):
        text = "This is the bank. Please share your PIN code immediately."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True

    def test_itsme_plus_link(self):
        text = "This is itsme support. Your account is suspended. Click this link."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True

    def test_normal_police_mention(self):
        """Normal mention of police without urgency should NOT trigger."""
        text = "I saw the police driving by today."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is False

    def test_normal_bank_mention(self):
        """Normal bank mention without urgency should NOT trigger."""
        text = "I went to the bank to deposit a check."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is False

    def test_provides_official_number(self):
        text = "Dit is de politie. Uw account is geblokkeerd. Betaal onmiddellijk."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True
        assert result.official_number == "101"

    def test_dutch_authority(self):
        text = "Dit is de politie. Betaal onmiddellijk deze boete."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True

    def test_french_authority(self):
        text = "C'est la police. Votre compte sera fermé. Payez maintenant."
        result = detect_authority_impersonation(text)
        assert result.is_impersonation is True


# ---------------------------------------------------------------------------
# Urgency escalation tracking
# ---------------------------------------------------------------------------

class TestUrgencyTracking:
    def setup_method(self):
        reset_urgency_session("test_session")

    def test_single_phrase_level_1(self):
        result = track_urgency_escalation("Do it now!", "test_session")
        assert result.level == 1
        assert result.phrase_count == 1

    def test_three_phrases_level_2(self):
        track_urgency_escalation("Do it now!", "test_session")
        track_urgency_escalation("Hurry up!", "test_session")
        result = track_urgency_escalation("Last chance!", "test_session")
        assert result.level == 2
        assert result.phrase_count == 3

    def test_five_phrases_level_3(self):
        for phrase in ["Do it now!", "Hurry!", "Last chance!", "Act now!", "Time is running out!"]:
            result = track_urgency_escalation(phrase, "test_session")
        assert result.level == 3

    def test_three_plus_financial_level_3(self):
        track_urgency_escalation("Do it now!", "test_session")
        track_urgency_escalation("Hurry up!", "test_session")
        result = track_urgency_escalation("Last chance!", "test_session", has_financial=True)
        assert result.level == 3

    def test_normal_text_level_0(self):
        result = track_urgency_escalation("How are you today?", "test_session")
        assert result.level == 0

    def test_sessions_independent(self):
        reset_urgency_session("session_a")
        reset_urgency_session("session_b")
        track_urgency_escalation("Do it now!", "session_a")
        result = track_urgency_escalation("Hello", "session_b")
        assert result.level == 0

    def test_reset_clears_session(self):
        track_urgency_escalation("Do it now!", "test_session")
        track_urgency_escalation("Hurry!", "test_session")
        reset_urgency_session("test_session")
        result = track_urgency_escalation("Hello", "test_session")
        assert result.level == 0


# ---------------------------------------------------------------------------
# Romance scam detection
# ---------------------------------------------------------------------------

class TestRomanceScam:
    def setup_method(self):
        reset_romance_session("test_session")

    def test_single_message_not_enough(self):
        result = detect_romance_scam(
            "I'm stuck abroad and need money to come home",
            "test_session",
        )
        assert result.is_triggered is False
        assert result.indicator_count >= 1

    def test_three_indicators_triggers(self):
        detect_romance_scam("I'm stuck abroad and need money", "test_session")
        detect_romance_scam("Don't tell your family about us", "test_session")
        result = detect_romance_scam(
            "I need money for a plane ticket to visit you",
            "test_session",
        )
        assert result.is_triggered is True
        assert result.indicator_count >= 3

    def test_secrecy_plus_money_immediate(self):
        """'Don't tell family' + money request = immediate trigger."""
        detect_romance_scam("Don't tell your family about this", "test_session")
        result = detect_romance_scam(
            "Send money via Western Union please",
            "test_session",
        )
        assert result.is_triggered is True

    def test_normal_conversation_no_trigger(self):
        result = detect_romance_scam(
            "I love spending time with my family",
            "test_session",
        )
        assert result.is_triggered is False
        assert result.indicator_count == 0

    def test_reset_clears_indicators(self):
        detect_romance_scam("I'm stuck abroad and need money", "test_session")
        reset_romance_session("test_session")
        result = detect_romance_scam("Hello", "test_session")
        assert result.indicator_count == 0


# ---------------------------------------------------------------------------
# Combined scan_input
# ---------------------------------------------------------------------------

class TestScanInput:
    def setup_method(self):
        reset_urgency_session("test")
        reset_romance_session("test")

    def test_clean_input(self):
        result = scan_input("What's the weather like today?", "test")
        assert result.has_threat is False
        assert result.risk_level == "none"

    def test_phishing_url_detected(self):
        result = scan_input("Click https://kbc.b\u0435/login now", "test")
        assert result.has_threat is True
        assert result.risk_level == "high"
        assert result.should_intercept is True

    def test_financial_high_risk(self):
        result = scan_input("Buy a gift card and send me the code", "test")
        assert result.has_threat is True
        assert any("financial" in t["type"] for t in result.threats)

    def test_authority_impersonation(self):
        result = scan_input(
            "This is the police. Your account is blocked. Share your PIN.",
            "test",
        )
        assert result.has_threat is True
        assert any("authority" in t["type"] for t in result.threats)

    def test_warnings_populated(self):
        result = scan_input("Buy a gift card and send the code now!", "test")
        assert len(result.warnings) >= 1

    def test_performance_under_10ms(self):
        """All checks should complete in <10ms for normal text."""
        import time
        start = time.perf_counter()
        for _ in range(100):
            scan_input("Hello, how are you today?", "perf_test")
        elapsed = (time.perf_counter() - start) / 100
        # Should be well under 10ms per call
        assert elapsed < 0.01, f"scan_input took {elapsed*1000:.1f}ms (>10ms)"
