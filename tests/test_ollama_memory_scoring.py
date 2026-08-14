import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_services.memory_scorer import _extract_relevant_memory_snippets


class TestOllamaMemoryRetrievalScoring(unittest.TestCase):
    def test_prefers_exact_memory_key_match(self):
        memory = {
            "city": "Brussels",
            "favorite_food": "fries",
            "pet_name": "Milo",
        }
        snippets = _extract_relevant_memory_snippets(
            "What city do I live in?",
            memory,
            {},
            max_items=2,
        )

        self.assertGreaterEqual(len(snippets), 1)
        self.assertTrue(snippets[0].lower().startswith("city:"))

    def test_prefers_recent_knowledge_cache_when_semantically_tied(self):
        now = int(time.time())
        old = now - (35 * 24 * 3600)
        knowledge_cache = {
            "items": {
                "en:tax filing belgium": {
                    "answer": "Use Tax-on-web for filing.",
                    "ts": old,
                },
                "en:tax filing deadlines belgium": {
                    "answer": "Deadlines vary by filing method.",
                    "ts": now,
                },
            }
        }

        snippets = _extract_relevant_memory_snippets(
            "Tell me about tax filing deadlines in Belgium",
            {},
            knowledge_cache,
            max_items=1,
        )

        self.assertEqual(len(snippets), 1)
        self.assertIn("deadlines", snippets[0].lower())

    def test_ignores_non_matching_noise(self):
        memory = {
            "router_password_hint": "Check your sticker",
            "pet_name": "Milo",
        }
        knowledge_cache = {
            "items": {
                "en:best pizza oven": {
                    "answer": "Use a stone oven.",
                    "ts": int(time.time()),
                }
            }
        }

        snippets = _extract_relevant_memory_snippets(
            "How do I renew my Belgian residence card?",
            memory,
            knowledge_cache,
            max_items=3,
        )

        # Scorer keeps only positively ranked, somewhat relevant snippets.
        self.assertEqual(snippets, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
