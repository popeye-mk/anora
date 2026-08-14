"""Tests for verify_answer_against_sources (Milestone 3B.1)."""
import unittest

from anora_core.knowledge.confidence import (
    VerifiedAnswer,
    verify_answer_against_sources,
    _extract_claims,
    _build_source_blob,
    _claim_is_supported,
    _extract_source_tokens,
    _flag_unsupported_sentence,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _src(text):
    """Build a minimal source dict."""
    return {"text": text}


# ---------------------------------------------------------------------------
# Tests: _extract_claims
# ---------------------------------------------------------------------------

class TestExtractClaims(unittest.TestCase):
    def test_splits_sentences(self):
        answer = "Python was created in 1991. It is a high-level language."
        claims = _extract_claims(answer)
        self.assertEqual(len(claims), 2)

    def test_filters_filler(self):
        answer = (
            "Sure, here's the answer. Python was created by Guido van Rossum. "
            "Hope this helps!"
        )
        claims = _extract_claims(answer)
        self.assertEqual(len(claims), 1)
        self.assertIn("Guido van Rossum", claims[0])

    def test_filters_short_fragments(self):
        answer = "Yes. Python is a programming language created by Guido van Rossum."
        claims = _extract_claims(answer)
        # "Yes" is too short to be a claim
        self.assertEqual(len(claims), 1)

    def test_empty_answer(self):
        self.assertEqual(_extract_claims(""), [])

    def test_filler_variants(self):
        fillers = [
            "Great question! Let me explain.",
            "Certainly, I'm happy to help.",
            "Of course, here is what I found.",
            "Let me know if you need more details.",
        ]
        for f in fillers:
            claims = _extract_claims(f)
            self.assertEqual(claims, [], f"Expected no claims from filler: {f!r}")


# ---------------------------------------------------------------------------
# Tests: _build_source_blob
# ---------------------------------------------------------------------------

class TestBuildSourceBlob(unittest.TestCase):
    def test_text_key(self):
        blob = _build_source_blob([_src("Belgium is in Europe")])
        self.assertIn("belgium", blob)
        self.assertIn("europe", blob)

    def test_content_key(self):
        blob = _build_source_blob([{"content": "The capital is Brussels"}])
        self.assertIn("brussels", blob)

    def test_value_key(self):
        blob = _build_source_blob([{"key": "capital", "value": "Brussels"}])
        self.assertIn("brussels", blob)
        self.assertIn("capital", blob)

    def test_plain_string(self):
        blob = _build_source_blob(["Some plain text source"])
        self.assertIn("plain text", blob)

    def test_empty_sources(self):
        self.assertEqual(_build_source_blob([]), "")

    def test_snippet_key(self):
        blob = _build_source_blob([{"snippet": "DNS resolves domain names"}])
        self.assertIn("dns", blob)


# ---------------------------------------------------------------------------
# Tests: _claim_is_supported
# ---------------------------------------------------------------------------

class TestClaimIsSupported(unittest.TestCase):
    def setUp(self):
        source_text = "Belgium is a country in Western Europe. Its capital is Brussels. The population is 11,500,000."
        self.blob = _build_source_blob([_src(source_text)])
        self.tokens = _extract_source_tokens(self.blob)

    def test_supported_claim(self):
        claim = "Belgium is a country in Western Europe."
        self.assertTrue(_claim_is_supported(claim, self.blob, self.tokens))

    def test_unsupported_claim(self):
        claim = "Belgium was founded by Julius Caesar in ancient times."
        self.assertFalse(_claim_is_supported(claim, self.blob, self.tokens))

    def test_number_must_match(self):
        claim = "The population is 11,500,000."
        self.assertTrue(_claim_is_supported(claim, self.blob, self.tokens))

    def test_wrong_number_rejected(self):
        claim = "The population is 25,000,000."
        self.assertFalse(_claim_is_supported(claim, self.blob, self.tokens))

    def test_trivial_claim(self):
        # Very short / empty claim → considered supported
        self.assertTrue(_claim_is_supported("", self.blob, self.tokens))


# ---------------------------------------------------------------------------
# Tests: _flag_unsupported_sentence
# ---------------------------------------------------------------------------

class TestFlagUnsupported(unittest.TestCase):
    def test_adds_marker(self):
        result = _flag_unsupported_sentence("The moon is made of cheese.")
        self.assertTrue(result.startswith("[unverified]"))
        self.assertIn("cheese", result)


# ---------------------------------------------------------------------------
# Tests: verify_answer_against_sources  (end-to-end)
# ---------------------------------------------------------------------------

class TestVerifyAnswerAgainstSources(unittest.TestCase):
    # --- Fully supported ---

    def test_fully_supported(self):
        answer = "Belgium is a country in Western Europe. Its capital is Brussels."
        sources = [_src("Belgium is a country in Western Europe. The capital of Belgium is Brussels.")]
        result = verify_answer_against_sources(answer, sources)

        self.assertIsInstance(result, VerifiedAnswer)
        self.assertTrue(result.is_fully_supported)
        self.assertEqual(len(result.unsupported_claims), 0)
        self.assertEqual(len(result.supported_claims), 2)
        self.assertEqual(result.verified_answer, answer)
        self.assertGreater(result.confidence_modifier, 0)

    # --- Partially supported ---

    def test_partially_supported_flagged(self):
        answer = (
            "Belgium is in Europe. "
            "It was founded by aliens from outer space in 3000 BC."
        )
        sources = [_src("Belgium is a country in Western Europe.")]
        result = verify_answer_against_sources(answer, sources)

        self.assertFalse(result.is_fully_supported)
        self.assertEqual(len(result.supported_claims), 1)
        self.assertEqual(len(result.unsupported_claims), 1)
        self.assertIn("[unverified]", result.verified_answer)
        self.assertLess(result.confidence_modifier, 0)

    def test_partially_supported_stripped(self):
        answer = (
            "Belgium is in Europe. "
            "It was founded by aliens from outer space in 3000 BC."
        )
        sources = [_src("Belgium is a country in Western Europe.")]
        result = verify_answer_against_sources(answer, sources, strip_unsupported=True)

        self.assertFalse(result.is_fully_supported)
        self.assertNotIn("aliens", result.verified_answer)
        self.assertIn("Belgium", result.verified_answer)

    # --- No sources ---

    def test_no_sources_all_unsupported(self):
        answer = "Python was created in 1991 by Guido van Rossum."
        result = verify_answer_against_sources(answer, [])

        self.assertFalse(result.is_fully_supported)
        self.assertEqual(len(result.unsupported_claims), 1)
        self.assertEqual(len(result.supported_claims), 0)
        self.assertLess(result.confidence_modifier, 0)

    # --- Empty answer ---

    def test_empty_answer(self):
        result = verify_answer_against_sources("", [_src("something")])
        self.assertTrue(result.is_fully_supported)
        self.assertEqual(result.verified_answer, "")

    def test_none_answer(self):
        result = verify_answer_against_sources(None, [_src("something")])
        self.assertTrue(result.is_fully_supported)

    # --- Filler-only answer ---

    def test_filler_only_answer(self):
        answer = "Sure, I'd be happy to help!"
        result = verify_answer_against_sources(answer, [_src("anything")])
        self.assertTrue(result.is_fully_supported)

    # --- Multiple sources ---

    def test_claims_across_multiple_sources(self):
        answer = (
            "Python was created by Guido van Rossum. "
            "Brussels is the capital of Belgium."
        )
        sources = [
            _src("Python was created by Guido van Rossum in 1991."),
            _src("Brussels is the capital of Belgium."),
        ]
        result = verify_answer_against_sources(answer, sources)
        self.assertTrue(result.is_fully_supported)
        self.assertEqual(len(result.supported_claims), 2)

    # --- Number verification ---

    def test_wrong_number_flagged(self):
        answer = "Belgium has a population of 50,000,000 people."
        sources = [_src("The population of Belgium is approximately 11,500,000.")]
        result = verify_answer_against_sources(answer, sources)
        self.assertFalse(result.is_fully_supported)
        self.assertEqual(len(result.unsupported_claims), 1)

    def test_correct_number_supported(self):
        answer = "Belgium has a population of 11,500,000."
        sources = [_src("The population of Belgium is approximately 11,500,000.")]
        result = verify_answer_against_sources(answer, sources)
        self.assertTrue(result.is_fully_supported)

    # --- Diverse source shapes ---

    def test_string_source(self):
        answer = "DNS resolves domain names to IP addresses."
        sources = ["DNS is the Domain Name System which resolves domain names to IP addresses."]
        result = verify_answer_against_sources(answer, sources)
        self.assertTrue(result.is_fully_supported)

    def test_memory_source_shape(self):
        answer = "The user lives in Belgium."
        sources = [{"key": "user_location", "value": "Belgium"}]
        result = verify_answer_against_sources(answer, sources)
        self.assertTrue(result.is_fully_supported)

    def test_snippet_source_shape(self):
        answer = "Python is a high-level programming language."
        sources = [{"snippet": "Python is a high-level, general-purpose programming language."}]
        result = verify_answer_against_sources(answer, sources)
        self.assertTrue(result.is_fully_supported)

    # --- Confidence modifier ranges ---

    def test_confidence_boost_when_fully_supported(self):
        answer = "Belgium is in Europe."
        sources = [_src("Belgium is a country in Western Europe.")]
        result = verify_answer_against_sources(answer, sources)
        self.assertGreater(result.confidence_modifier, 0)

    def test_confidence_penalty_when_mostly_unsupported(self):
        answer = (
            "The sky is polka-dotted. "
            "Gravity pulls things upward. "
            "Water flows uphill naturally."
        )
        sources = [_src("The sky is blue and water flows downhill.")]
        result = verify_answer_against_sources(answer, sources)
        self.assertLessEqual(result.confidence_modifier, -0.2)

    # --- Original answer preserved ---

    def test_original_answer_always_stored(self):
        answer = "Some answer with invented facts about quantum tunnelling in biology."
        sources = [_src("Quantum mechanics describes subatomic particles.")]
        result = verify_answer_against_sources(answer, sources)
        self.assertEqual(result.original_answer, answer)

    # --- VerifiedAnswer structure ---

    def test_verified_answer_dataclass_fields(self):
        result = verify_answer_against_sources("Test answer with enough words.", [_src("Test source")])
        self.assertIsInstance(result.supported_claims, list)
        self.assertIsInstance(result.unsupported_claims, list)
        self.assertIsInstance(result.confidence_modifier, float)
        self.assertIsInstance(result.is_fully_supported, bool)
        self.assertIsInstance(result.original_answer, str)
        self.assertIsInstance(result.verified_answer, str)


if __name__ == "__main__":
    unittest.main()
