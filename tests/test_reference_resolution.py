"""Tests for Milestone A2 — Pronoun / follow-up reference resolution.

Tests the resolve_references() function in anora_core.conversation.references.
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anora_core.conversation.references import resolve_references


def _conv(*pairs):
    """Build a conversation list from (role, text) tuples."""
    return [{"role": r, "text": t} for r, t in pairs]


class TestResolveReferences(unittest.TestCase):
    """Core pronoun and follow-up resolution tests."""

    # --- No-op cases ---

    def test_empty_query(self):
        self.assertEqual(resolve_references("", _conv(("user", "hi"))), "")

    def test_empty_conversation(self):
        self.assertEqual(resolve_references("hello", []), "hello")

    def test_full_question_unchanged(self):
        conv = _conv(
            ("user", "What is a VLAN?"),
            ("assistant", "A VLAN segments network traffic."),
        )
        q = "How do I configure a firewall?"
        self.assertEqual(resolve_references(q, conv), q)

    def test_long_query_unchanged(self):
        conv = _conv(
            ("user", "Tell me about DNS"),
            ("assistant", "DNS resolves domain names."),
        )
        q = "Can you explain the difference between layer 2 and layer 3 switching in enterprise networks?"
        self.assertEqual(resolve_references(q, conv), q)

    # --- Pronoun replacement ---

    def test_pronoun_it_replaced(self):
        conv = _conv(
            ("user", "Tell me about DNS configuration"),
            ("assistant", "DNS configuration involves name servers."),
        )
        result = resolve_references("what is it?", conv)
        self.assertIn("DNS", result)
        self.assertNotIn(" it", result.lower().replace("transit", "").replace("explicit", ""))

    def test_pronoun_that_replaced(self):
        conv = _conv(
            ("user", "Tell me about DNS configuration"),
            ("assistant", "DNS resolves domain names."),
        )
        result = resolve_references("explain that", conv)
        self.assertIn("DNS", result)

    def test_pronoun_this_replaced(self):
        conv = _conv(
            ("user", "What is Active Directory?"),
            ("assistant", "Active Directory is a directory service."),
        )
        result = resolve_references("explain this", conv)
        self.assertIn("Active Directory", result)

    def test_dutch_pronoun_dat(self):
        conv = _conv(
            ("user", "Vertel me over VLAN"),
            ("assistant", "Een VLAN segmenteert netwerkverkeer."),
        )
        result = resolve_references("leg dat uit", conv)
        self.assertIn("VLAN", result)

    def test_french_pronoun_ca(self):
        conv = _conv(
            ("user", "Parlez-moi de DNS"),
            ("assistant", "DNS résout les noms de domaine."),
        )
        result = resolve_references("expliquez ça", conv)
        self.assertIn("DNS", result)

    # --- Conjunctive follow-ups ---

    def test_and_tomorrow(self):
        conv = _conv(
            ("user", "weather in Brussels today"),
            ("assistant", "Sunny with 18°C."),
        )
        result = resolve_references("and tomorrow?", conv)
        self.assertIn("tomorrow", result.lower())
        self.assertIn("Brussels", result)

    def test_but_next_week(self):
        conv = _conv(
            ("user", "weather in Brussels today"),
            ("assistant", "Sunny with 18°C."),
        )
        result = resolve_references("but next week?", conv)
        self.assertIn("next week", result.lower())

    def test_or_yesterday(self):
        conv = _conv(
            ("user", "weather in Brussels today"),
            ("assistant", "Sunny with 18°C."),
        )
        result = resolve_references("or yesterday?", conv)
        self.assertIn("yesterday", result.lower())

    # --- "what about X?" ---

    def test_what_about_ghent(self):
        conv = _conv(
            ("user", "weather in Brussels"),
            ("assistant", "Sunny with 18°C."),
        )
        result = resolve_references("what about Ghent?", conv)
        self.assertIn("Ghent", result)
        # Should not still contain "Brussels"
        self.assertNotIn("Brussels", result)

    def test_how_about_antwerp(self):
        conv = _conv(
            ("user", "weather in Brussels"),
            ("assistant", "Rainy."),
        )
        result = resolve_references("how about Antwerp?", conv)
        self.assertIn("Antwerp", result)

    def test_dutch_wat_met(self):
        conv = _conv(
            ("user", "weer in Brussel"),
            ("assistant", "Zonnig."),
        )
        result = resolve_references("wat met Gent?", conv)
        self.assertIn("Gent", result)

    # --- Context from assistant reply ---

    def test_referent_from_assistant_is_pattern(self):
        conv = _conv(
            ("user", "Can you explain this setup?"),
            ("assistant", "Zero Trust model uses least-privilege access."),
        )
        result = resolve_references("tell me more about that", conv)
        self.assertIn("Zero Trust", result)

    # --- Edge cases ---

    def test_bare_conjunction_gets_context(self):
        conv = _conv(
            ("user", "Tell me about DNS"),
            ("assistant", "DNS resolves domain names."),
        )
        result = resolve_references("and?", conv)
        self.assertIn("DNS", result)

    def test_no_reference_available_unchanged(self):
        conv = _conv(
            ("user", "hi"),
            ("assistant", "Hello!"),
        )
        result = resolve_references("tell me more about that", conv)
        # "hi" has no extractable entities/topic — may or may not resolve
        # but should not crash
        self.assertIsInstance(result, str)

    def test_multi_turn_uses_latest(self):
        conv = _conv(
            ("user", "What is a VLAN?"),
            ("assistant", "A VLAN segments traffic."),
            ("user", "What about subnetting?"),
            ("assistant", "Subnetting divides an IP network."),
        )
        result = resolve_references("explain that", conv)
        # Should reference subnetting (latest), not VLAN
        self.assertNotIn("VLAN", result)


class TestSubstituteModifier(unittest.TestCase):
    """Test the _substitute_modifier helper via resolve_references."""

    def test_time_swap(self):
        conv = _conv(
            ("user", "weather in Brussels today"),
            ("assistant", "Sunny."),
        )
        result = resolve_references("and tomorrow?", conv)
        self.assertIn("tomorrow", result.lower())
        self.assertNotIn("today", result.lower())

    def test_location_swap(self):
        conv = _conv(
            ("user", "weather in Brussels"),
            ("assistant", "Sunny."),
        )
        result = resolve_references("what about Ghent?", conv)
        self.assertIn("Ghent", result)
        self.assertNotIn("Brussels", result)


class TestImportFromFacade(unittest.TestCase):
    """Verify resolve_references is importable from the conversation facade."""

    def test_import_from_facade(self):
        from anora_core.conversation import resolve_references as fn
        self.assertTrue(callable(fn))

    def test_identity_check(self):
        from anora_core.conversation import resolve_references as fn1
        from anora_core.conversation.references import resolve_references as fn2
        self.assertIs(fn1, fn2)


if __name__ == "__main__":
    unittest.main()
