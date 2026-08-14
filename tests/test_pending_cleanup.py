import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import anora


class TestPendingCleanup(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.pending_path = Path(self.temp_dir.name) / "pending.json"
        self.memory_path = Path(self.temp_dir.name) / "memory.json"

        self.original_pending_file = anora.CFG["pending_file"]
        self.original_memory_file = anora.CFG["memory_file"]

        anora.CFG["pending_file"] = str(self.pending_path)
        anora.CFG["memory_file"] = str(self.memory_path)

        anora.save_json(str(self.pending_path), {"items": []})
        anora.save_json(str(self.memory_path), {})

    def tearDown(self):
        anora.CFG["pending_file"] = self.original_pending_file
        anora.CFG["memory_file"] = self.original_memory_file
        self.temp_dir.cleanup()

    def test_clean_pending_removes_sensitive_and_conflicting_auto_items(self):
        pending = {
            "items": [
                {
                    "id": 1,
                    "key": "city",
                    "value": "Brussels",
                    "source": "explicit",
                    "confidence": 1.0,
                    "ts": "2026-01-01T00:00:00",
                },
                {
                    "id": 2,
                    "key": "password",
                    "value": "TopSecret123",
                    "source": "auto",
                    "confidence": 0.99,
                    "ts": "2026-01-01T00:00:00",
                },
                {
                    "id": 3,
                    "key": "city",
                    "value": "Ghent",
                    "source": "auto",
                    "confidence": 0.98,
                    "ts": "2026-01-01T00:00:00",
                },
                {
                    "id": 4,
                    "key": "city",
                    "value": "Brussels",
                    "source": "auto",
                    "confidence": 0.98,
                    "ts": "2026-01-01T00:00:00",
                },
            ]
        }
        anora.save_json(str(self.pending_path), pending)
        anora.save_json(str(self.memory_path), {"city": "Antwerp"})

        with patch("anora.audit") as audit_mock:
            removed, message = anora.clean_pending_facts(triggered_by="test")

        self.assertEqual(removed, 3)
        self.assertIn("Removed 3 pending item(s)", message)

        remaining = anora.load_json(str(self.pending_path), {"items": []})["items"]
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["id"], 1)

        event_types = [call.args[0].get("type") for call in audit_mock.call_args_list]
        self.assertIn("learn_pending_removed", event_types)
        self.assertIn("learn_pending_cleanup_summary", event_types)

    def test_cleanpending_command_routes_and_cleans(self):
        anora.save_json(
            str(self.pending_path),
            {
                "items": [
                    {
                        "id": 9,
                        "key": "api_key",
                        "value": "sk-abcdefghijklmnop123456",
                        "source": "explicit",
                        "confidence": 1.0,
                        "ts": "2026-01-01T00:00:00",
                    }
                ]
            },
        )

        speaker = SimpleNamespace(enabled=True, speak=lambda _text: None)
        with patch.object(anora, "_svc_classify_intent", None):
            result = anora.handle_command(
                "cleanpending",
                speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        self.assertTrue(result.ok, f"Expected ok=True, got message: {result.message!r}")
        self.assertIn("Removed 1 pending item(s)", result.message)

        remaining = anora.load_json(str(self.pending_path), {"items": []})["items"]
        self.assertEqual(remaining, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
