"""Tests for anora_core.safety.scam_analyzer."""

import json
import os
import tempfile
import unittest

from anora_core.safety.scam_analyzer import ScamAnalyzer, ScamResult, _LLM_CONSULT_THRESHOLD


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PATTERNS_DIR: str = ""


def _write_patterns(patterns: dict) -> str:
    """Write patterns to a temp JSON file and return its path."""
    global _PATTERNS_DIR
    if not _PATTERNS_DIR:
        _PATTERNS_DIR = tempfile.mkdtemp()
    path = os.path.join(_PATTERNS_DIR, "scam_patterns.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(patterns, fh)
    return path


def _default_patterns() -> dict:
    """Return the standard pattern set used by most tests."""
    return {
        "urgency_phrases": [
            "urgent",
            "immediate action",
            "your account will be",
            "last chance",
            "within 24 hours",
            "dringend",
            "onmiddellijk actie ondernemen",
        ],
        "fake_bank_domains": [
            "kbc-online",
            "kbc-secure",
            "belfius-online",
            "belfius-secure",
            "bnpparibasfortis-",
            "ing-belgium-",
        ],
        "belgian_scam_patterns": [
            "itsme",
            "fod financien",
            "spf finances",
            "politie",
            "police federale",
            "myminfin",
        ],
        "prize_scam_phrases": [
            "you won",
            "u heeft gewonnen",
            "vous avez gagné",
            "congratulations",
            "lottery",
            "claim your",
        ],
        "fake_delivery_phrases": [
            "bpost",
            "postnl",
            "dhl",
            "delivery failed",
            "levering mislukt",
            "package waiting",
            "customs fee",
        ],
        "suspicious_url_patterns": [
            "bit.ly",
            "tinyurl.com",
            ".xyz",
            ".top",
            ".click",
            ".tk",
            ".ml",
        ],
    }


def _make_analyzer(patterns: dict | None = None) -> ScamAnalyzer:
    path = _write_patterns(patterns if patterns is not None else _default_patterns())
    return ScamAnalyzer(path)


# ===========================================================================
# Test classes
# ===========================================================================


class TestScamResultDataclass(unittest.TestCase):
    """ScamResult should be a well-behaved dataclass."""

    def test_defaults(self) -> None:
        r = ScamResult(is_scam=False, confidence=0.0, reason="clean")
        self.assertFalse(r.is_scam)
        self.assertEqual(r.confidence, 0.0)
        self.assertEqual(r.reason, "clean")
        self.assertEqual(r.matched_categories, [])

    def test_with_categories(self) -> None:
        r = ScamResult(
            is_scam=True,
            confidence=0.8,
            reason="phishing",
            matched_categories=["fake_bank", "urgency"],
        )
        self.assertTrue(r.is_scam)
        self.assertEqual(len(r.matched_categories), 2)


class TestAnalyzerInit(unittest.TestCase):
    """Constructor edge cases."""

    def test_missing_file(self) -> None:
        a = ScamAnalyzer("/nonexistent/path/patterns.json")
        result = a.analyze_text("hello")
        self.assertFalse(result.is_scam)

    def test_corrupt_json(self) -> None:
        path = _write_patterns({})
        with open(path, "w") as fh:
            fh.write("{{{bad json")
        a = ScamAnalyzer(path)
        result = a.analyze_text("hello")
        self.assertFalse(result.is_scam)

    def test_empty_patterns(self) -> None:
        a = _make_analyzer({})
        result = a.analyze_text("urgent kbc-online bit.ly")
        self.assertFalse(result.is_scam)

    def test_reload_patterns(self) -> None:
        path = _write_patterns({})
        a = ScamAnalyzer(path)
        self.assertFalse(a.analyze_text("urgent").is_scam)
        # Write real patterns and reload
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(_default_patterns(), fh)
        a.reload_patterns()
        result = a.analyze_text("urgent kbc-online.com click here")
        self.assertTrue(result.is_scam)


class TestEmptyAndNormalText(unittest.TestCase):
    """Clean / harmless input."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_empty_string(self) -> None:
        r = self.analyzer.analyze_text("")
        self.assertFalse(r.is_scam)
        self.assertEqual(r.confidence, 0.0)

    def test_whitespace_only(self) -> None:
        r = self.analyzer.analyze_text("   \n\t  ")
        self.assertFalse(r.is_scam)

    def test_normal_conversation(self) -> None:
        r = self.analyzer.analyze_text("Hey, how are you doing today?")
        self.assertFalse(r.is_scam)
        self.assertEqual(r.matched_categories, [])

    def test_normal_dutch(self) -> None:
        r = self.analyzer.analyze_text("Hallo, hoe gaat het met jou?")
        self.assertFalse(r.is_scam)

    def test_normal_french(self) -> None:
        r = self.analyzer.analyze_text("Bonjour, comment allez-vous?")
        self.assertFalse(r.is_scam)


class TestUrgencyDetection(unittest.TestCase):
    """Urgency language alone gives low-medium confidence."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_english_urgent(self) -> None:
        r = self.analyzer.analyze_text("URGENT: your account will be suspended!")
        self.assertIn("urgency", r.matched_categories)
        self.assertGreater(r.confidence, 0.0)

    def test_dutch_urgent(self) -> None:
        r = self.analyzer.analyze_text("Dringend: uw rekening wordt geblokkeerd")
        self.assertIn("urgency", r.matched_categories)

    def test_immediate_action(self) -> None:
        r = self.analyzer.analyze_text("Take immediate action or lose your data")
        self.assertIn("urgency", r.matched_categories)

    def test_last_chance(self) -> None:
        r = self.analyzer.analyze_text("Last chance to claim your reward!")
        self.assertIn("urgency", r.matched_categories)

    def test_urgency_alone_not_scam(self) -> None:
        # Single urgency phrase alone should not reach the scam threshold
        r = self.analyzer.analyze_text("This is urgent please help")
        self.assertFalse(r.is_scam)
        self.assertLessEqual(r.confidence, 0.3)


class TestFakeBankDomains(unittest.TestCase):
    """Fake bank domain patterns (Belgian banks)."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_kbc_phishing(self) -> None:
        r = self.analyzer.analyze_text(
            "Log in op kbc-online.com om uw rekening te verifiëren"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_bank", r.matched_categories)
        self.assertGreaterEqual(r.confidence, 0.45)

    def test_belfius_phishing(self) -> None:
        r = self.analyzer.analyze_text(
            "Klik hier: https://belfius-secure.xyz/login"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_bank", r.matched_categories)

    def test_bnp_phishing(self) -> None:
        r = self.analyzer.analyze_text(
            "Ga naar bnpparibasfortis-verify.com om uw account te herstellen"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_bank", r.matched_categories)

    def test_ing_phishing(self) -> None:
        r = self.analyzer.analyze_text(
            "Urgent: visit ing-belgium-login.top to verify"
        )
        self.assertTrue(r.is_scam)

    def test_real_bank_domain_clean(self) -> None:
        r = self.analyzer.analyze_text(
            "I logged into kbc.be and checked my balance"
        )
        self.assertNotIn("fake_bank", r.matched_categories)


class TestBelgianPatterns(unittest.TestCase):
    """Belgian-specific scam impersonation patterns."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_fake_itsme_with_url(self) -> None:
        r = self.analyzer.analyze_text(
            "Bevestig uw itsme account via https://itsme-verify.xyz"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("belgian_scam", r.matched_categories)

    def test_fake_fod_with_urgency(self) -> None:
        r = self.analyzer.analyze_text(
            "Dringend: FOD Financien vereist onmiddellijke bevestiging"
        )
        self.assertIn("belgian_scam", r.matched_categories)
        self.assertIn("urgency", r.matched_categories)

    def test_fake_police_with_url(self) -> None:
        r = self.analyzer.analyze_text(
            "Police federale: consultez votre dossier https://police-fed.tk/dossier"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("belgian_scam", r.matched_categories)

    def test_normal_itsme_mention(self) -> None:
        # Mentioning itsme without URL or urgency is normal
        r = self.analyzer.analyze_text("Ik heb mij aangemeld met itsme")
        self.assertNotIn("belgian_scam", r.matched_categories)

    def test_normal_fod_mention(self) -> None:
        r = self.analyzer.analyze_text(
            "De FOD Financien heeft nieuwe regels gepubliceerd"
        )
        self.assertNotIn("belgian_scam", r.matched_categories)


class TestSuspiciousUrls(unittest.TestCase):
    """Shortened and suspicious TLD detection."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_bitly(self) -> None:
        r = self.analyzer.analyze_text("Click here: https://bit.ly/3abc123")
        self.assertIn("suspicious_url", r.matched_categories)

    def test_tinyurl(self) -> None:
        r = self.analyzer.analyze_text("Visit tinyurl.com/abc for your prize")
        self.assertIn("suspicious_url", r.matched_categories)

    def test_xyz_tld(self) -> None:
        r = self.analyzer.analyze_text("https://login-bank.xyz/secure")
        self.assertIn("suspicious_url", r.matched_categories)

    def test_tk_tld(self) -> None:
        r = self.analyzer.analyze_text("Go to verify-account.tk now")
        self.assertIn("suspicious_url", r.matched_categories)

    def test_normal_url(self) -> None:
        r = self.analyzer.analyze_text(
            "Check https://www.kbc.be for the latest rates"
        )
        self.assertNotIn("suspicious_url", r.matched_categories)


class TestPrizeScams(unittest.TestCase):
    """Prize / lottery scam detection."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_you_won(self) -> None:
        r = self.analyzer.analyze_text(
            "Congratulations! You won a free iPhone! Claim your prize now."
        )
        self.assertIn("prize_scam", r.matched_categories)
        self.assertTrue(r.is_scam)

    def test_dutch_prize(self) -> None:
        r = self.analyzer.analyze_text(
            "U heeft gewonnen! Claim uw prijs op bit.ly/win"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("prize_scam", r.matched_categories)

    def test_french_prize(self) -> None:
        r = self.analyzer.analyze_text(
            "Vous avez gagné un voyage! Cliquez sur tinyurl.com/prix"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("prize_scam", r.matched_categories)

    def test_lottery_scam(self) -> None:
        r = self.analyzer.analyze_text(
            "You have been selected in the National Lottery draw. "
            "Claim your winnings within 24 hours."
        )
        self.assertTrue(r.is_scam)
        self.assertIn("prize_scam", r.matched_categories)


class TestFakeDelivery(unittest.TestCase):
    """Fake delivery notification detection."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_bpost_with_url(self) -> None:
        r = self.analyzer.analyze_text(
            "Uw bpost pakket wacht op u. Klik hier: https://bpost-track.xyz"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_delivery", r.matched_categories)

    def test_postnl_with_urgency(self) -> None:
        r = self.analyzer.analyze_text(
            "Urgent: PostNL delivery failed. Reschedule within 24 hours."
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_delivery", r.matched_categories)

    def test_dhl_customs_fee_with_link(self) -> None:
        r = self.analyzer.analyze_text(
            "DHL: customs fee required. Pay at https://dhl-pay.tk/customs"
        )
        self.assertTrue(r.is_scam)
        self.assertIn("fake_delivery", r.matched_categories)

    def test_normal_bpost_mention(self) -> None:
        # Talking about bpost without URL or urgency is normal
        r = self.analyzer.analyze_text("Mijn bpost pakket is aangekomen")
        self.assertNotIn("fake_delivery", r.matched_categories)

    def test_normal_dhl_mention(self) -> None:
        r = self.analyzer.analyze_text("I sent it via DHL yesterday")
        self.assertNotIn("fake_delivery", r.matched_categories)


class TestCombinedSignals(unittest.TestCase):
    """Multiple categories combine for higher confidence."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_urgency_plus_fake_bank(self) -> None:
        r = self.analyzer.analyze_text(
            "URGENT: Your KBC-online account will be blocked! "
            "Click kbc-secure.com to verify immediately."
        )
        self.assertTrue(r.is_scam)
        self.assertIn("urgency", r.matched_categories)
        self.assertIn("fake_bank", r.matched_categories)
        self.assertGreaterEqual(r.confidence, 0.7)

    def test_urgency_plus_url_plus_prize(self) -> None:
        r = self.analyzer.analyze_text(
            "Last chance! You won €5000. Claim your prize at bit.ly/claim"
        )
        self.assertTrue(r.is_scam)
        self.assertGreaterEqual(len(r.matched_categories), 3)
        self.assertGreaterEqual(r.confidence, 0.9)

    def test_belgian_phishing_combo(self) -> None:
        r = self.analyzer.analyze_text(
            "Dringend: uw itsme account is geblokkeerd. "
            "Ga naar https://itsme-heractiveer.xyz om te verifiëren."
        )
        self.assertTrue(r.is_scam)
        self.assertIn("belgian_scam", r.matched_categories)
        self.assertIn("suspicious_url", r.matched_categories)

    def test_delivery_plus_customs_plus_url(self) -> None:
        r = self.analyzer.analyze_text(
            "Urgent: bpost customs fee €1.99 required. "
            "Pay now at bit.ly/bpost-customs or package will be returned."
        )
        self.assertTrue(r.is_scam)
        self.assertGreaterEqual(len(r.matched_categories), 3)

    def test_confidence_capped_at_one(self) -> None:
        # Hit every category at once → confidence must not exceed 1.0
        r = self.analyzer.analyze_text(
            "Urgent! You won a prize from bpost! "
            "FOD Financien confirms: verify at kbc-secure.xyz "
            "via bit.ly/verify within 24 hours."
        )
        self.assertTrue(r.is_scam)
        self.assertLessEqual(r.confidence, 1.0)


class TestCaseInsensitivity(unittest.TestCase):
    """Patterns should match regardless of case."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_uppercase_urgent(self) -> None:
        r = self.analyzer.analyze_text("URGENT ACTION REQUIRED FOR KBC-ONLINE")
        self.assertIn("urgency", r.matched_categories)
        self.assertIn("fake_bank", r.matched_categories)

    def test_mixed_case_bank(self) -> None:
        r = self.analyzer.analyze_text("Go to Belfius-Secure.com now")
        self.assertIn("fake_bank", r.matched_categories)

    def test_uppercase_prize(self) -> None:
        r = self.analyzer.analyze_text(
            "CONGRATULATIONS YOU WON! Click bit.ly/win"
        )
        self.assertTrue(r.is_scam)


class TestReasonText(unittest.TestCase):
    """Reason strings should be informative."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_single_reason(self) -> None:
        r = self.analyzer.analyze_text("Visit kbc-online.com to verify")
        self.assertIn("Fake bank domain detected", r.reason)

    def test_multiple_reasons_semicolon(self) -> None:
        r = self.analyzer.analyze_text(
            "Urgent: kbc-secure.com verify now at bit.ly/x"
        )
        self.assertIn(";", r.reason)


# ===========================================================================
# LLM-assisted analysis tests (B1.2)
# ===========================================================================


def _mock_llm_scam(prompt: str) -> str:
    """Simulate LLM that flags the text as scam."""
    return json.dumps({"is_scam": True, "confidence": 0.85, "reason": "classic phishing"})


def _mock_llm_safe(prompt: str) -> str:
    """Simulate LLM that classifies text as safe."""
    return json.dumps({"is_scam": False, "confidence": 0.1, "reason": "normal message"})


def _mock_llm_unavailable(prompt: str) -> None:
    """Simulate LLM being offline."""
    return None


def _mock_llm_raises(prompt: str) -> str:
    """Simulate LLM callable that throws."""
    raise ConnectionError("LLM server unreachable")


def _mock_llm_garbage(prompt: str) -> str:
    """Simulate LLM returning unparseable output."""
    return "I cannot analyze this text properly, sorry."


def _mock_llm_markdown_fence(prompt: str) -> str:
    """Simulate LLM wrapping JSON in markdown code fences."""
    return '```json\n{"is_scam": true, "confidence": 0.9, "reason": "phishing link"}\n```'


class TestAnalyzeTextWithLlm(unittest.TestCase):
    """analyze_text_with_llm — happy paths."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_high_pattern_confidence_skips_llm(self) -> None:
        """When patterns are confident enough the LLM is NOT called."""
        called = []

        def spy_llm(prompt: str) -> str:
            called.append(prompt)
            return _mock_llm_scam(prompt)

        # This text hits fake_bank (0.45) + urgency (0.25) = 0.70 ≥ 0.6
        r = self.analyzer.analyze_text_with_llm(
            "Urgent action: verify kbc-online.com now", spy_llm,
        )
        self.assertEqual(called, [])  # LLM was never called
        self.assertTrue(r.is_scam)
        self.assertGreaterEqual(r.confidence, _LLM_CONSULT_THRESHOLD)

    def test_low_pattern_consults_llm_scam(self) -> None:
        """Low pattern score + LLM says scam → combined result is scam."""
        # "urgent" alone gives 0.25 — below threshold → LLM consulted
        r = self.analyzer.analyze_text_with_llm(
            "This is urgent please verify your identity", _mock_llm_scam,
        )
        self.assertTrue(r.is_scam)
        self.assertIn("llm_analysis", r.matched_categories)
        self.assertIn("LLM: classic phishing", r.reason)

    def test_low_pattern_llm_safe(self) -> None:
        """Low pattern score + LLM says safe → combined result below threshold."""
        # Urgency alone (0.25) + LLM safe (0.1): 0.4*0.25 + 0.6*0.1 = 0.16
        r = self.analyzer.analyze_text_with_llm(
            "This is urgent please help me", _mock_llm_safe,
        )
        self.assertFalse(r.is_scam)
        self.assertLess(r.confidence, 0.4)

    def test_no_pattern_llm_scam(self) -> None:
        """No pattern match (0.0) + LLM says scam → combined from LLM only."""
        r = self.analyzer.analyze_text_with_llm(
            "Please send me 500 euros via Western Union within 24h",
            _mock_llm_scam,
        )
        # 0.4*0.0 + 0.6*0.85 = 0.51 → is_scam
        self.assertTrue(r.is_scam)
        self.assertIn("llm_analysis", r.matched_categories)

    def test_no_pattern_llm_safe(self) -> None:
        """No pattern match + LLM safe → clean."""
        r = self.analyzer.analyze_text_with_llm(
            "Hey, how are you doing today?", _mock_llm_safe,
        )
        self.assertFalse(r.is_scam)


class TestLlmFallback(unittest.TestCase):
    """Fallback: LLM unavailable → pattern-only result."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_llm_returns_none(self) -> None:
        r = self.analyzer.analyze_text_with_llm(
            "This is urgent please verify", _mock_llm_unavailable,
        )
        # Should be identical to pattern-only result
        pattern_only = self.analyzer.analyze_text("This is urgent please verify")
        self.assertEqual(r.confidence, pattern_only.confidence)
        self.assertEqual(r.is_scam, pattern_only.is_scam)

    def test_llm_raises_exception(self) -> None:
        r = self.analyzer.analyze_text_with_llm(
            "This is urgent please verify", _mock_llm_raises,
        )
        pattern_only = self.analyzer.analyze_text("This is urgent please verify")
        self.assertEqual(r.confidence, pattern_only.confidence)

    def test_llm_returns_garbage(self) -> None:
        r = self.analyzer.analyze_text_with_llm(
            "This is urgent please verify", _mock_llm_garbage,
        )
        pattern_only = self.analyzer.analyze_text("This is urgent please verify")
        self.assertEqual(r.confidence, pattern_only.confidence)


class TestLlmResponseParsing(unittest.TestCase):
    """_parse_llm_response edge cases."""

    def test_valid_json(self) -> None:
        score, reason = ScamAnalyzer._parse_llm_response(
            '{"is_scam": true, "confidence": 0.7, "reason": "phishing"}'
        )
        self.assertAlmostEqual(score, 0.7)
        self.assertEqual(reason, "phishing")

    def test_markdown_fence(self) -> None:
        score, reason = ScamAnalyzer._parse_llm_response(
            '```json\n{"is_scam": true, "confidence": 0.9, "reason": "scam link"}\n```'
        )
        self.assertAlmostEqual(score, 0.9)
        self.assertEqual(reason, "scam link")

    def test_confidence_clamped_above_one(self) -> None:
        score, _ = ScamAnalyzer._parse_llm_response(
            '{"is_scam": true, "confidence": 1.5, "reason": "x"}'
        )
        self.assertLessEqual(score, 1.0)

    def test_confidence_clamped_below_zero(self) -> None:
        score, _ = ScamAnalyzer._parse_llm_response(
            '{"is_scam": false, "confidence": -0.3, "reason": "x"}'
        )
        self.assertGreaterEqual(score, 0.0)

    def test_missing_confidence_defaults_zero(self) -> None:
        score, _ = ScamAnalyzer._parse_llm_response(
            '{"is_scam": false, "reason": "fine"}'
        )
        self.assertAlmostEqual(score, 0.0)

    def test_no_json_returns_none(self) -> None:
        score, reason = ScamAnalyzer._parse_llm_response("no json here")
        self.assertIsNone(score)
        self.assertIsNone(reason)

    def test_empty_string_returns_none(self) -> None:
        score, reason = ScamAnalyzer._parse_llm_response("")
        self.assertIsNone(score)
        self.assertIsNone(reason)

    def test_invalid_confidence_type(self) -> None:
        score, reason = ScamAnalyzer._parse_llm_response(
            '{"is_scam": true, "confidence": "high", "reason": "x"}'
        )
        self.assertIsNone(score)


class TestCombineScores(unittest.TestCase):
    """_combine_scores weighting logic."""

    def test_pattern_only_no_llm_indicators(self) -> None:
        pattern = ScamResult(
            is_scam=False, confidence=0.25, reason="Urgency detected",
            matched_categories=["urgency"],
        )
        result = ScamAnalyzer._combine_scores(pattern, 0.0, "")
        # 0.4*0.25 + 0.6*0.0 = 0.10
        self.assertAlmostEqual(result.confidence, 0.10)
        self.assertFalse(result.is_scam)

    def test_llm_dominant(self) -> None:
        pattern = ScamResult(
            is_scam=False, confidence=0.0, reason="No scam indicators detected",
            matched_categories=[],
        )
        result = ScamAnalyzer._combine_scores(pattern, 0.9, "obvious scam")
        # 0.4*0.0 + 0.6*0.9 = 0.54
        self.assertAlmostEqual(result.confidence, 0.54)
        self.assertTrue(result.is_scam)
        self.assertIn("llm_analysis", result.matched_categories)

    def test_combined_capped_at_one(self) -> None:
        pattern = ScamResult(
            is_scam=True, confidence=0.95, reason="multi-signal",
            matched_categories=["urgency", "fake_bank"],
        )
        result = ScamAnalyzer._combine_scores(pattern, 1.0, "high risk")
        self.assertLessEqual(result.confidence, 1.0)

    def test_reasons_merged(self) -> None:
        pattern = ScamResult(
            is_scam=False, confidence=0.25, reason="Urgency language detected: urgent",
            matched_categories=["urgency"],
        )
        result = ScamAnalyzer._combine_scores(pattern, 0.7, "phishing link")
        self.assertIn("Urgency language detected", result.reason)
        self.assertIn("LLM: phishing link", result.reason)

    def test_llm_below_half_no_category(self) -> None:
        pattern = ScamResult(
            is_scam=False, confidence=0.0, reason="No scam indicators detected",
            matched_categories=[],
        )
        result = ScamAnalyzer._combine_scores(pattern, 0.3, "maybe ok")
        self.assertNotIn("llm_analysis", result.matched_categories)


class TestAnalyzeWithLlmMarkdownFence(unittest.TestCase):
    """End-to-end with LLM returning markdown-fenced JSON."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_markdown_fenced_response(self) -> None:
        r = self.analyzer.analyze_text_with_llm(
            "Transfer money to this account immediately",
            _mock_llm_markdown_fence,
        )
        # Pattern confidence < 0.6 so LLM was consulted
        self.assertTrue(r.is_scam)
        self.assertIn("llm_analysis", r.matched_categories)


class TestAnalyzeWithLlmEmptyText(unittest.TestCase):
    """Edge case: empty text passed to analyze_text_with_llm."""

    def setUp(self) -> None:
        self.analyzer = _make_analyzer()

    def test_empty_text_returns_clean(self) -> None:
        r = self.analyzer.analyze_text_with_llm("", _mock_llm_scam)
        self.assertFalse(r.is_scam)
        self.assertEqual(r.confidence, 0.0)


if __name__ == "__main__":
    unittest.main()
