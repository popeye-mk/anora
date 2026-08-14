import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import anora
import anora_core.runtime.app_facade as _app_facade


class TestLearningAutoApprove(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.pending_path = Path(self.temp_dir.name) / "pending.json"
        self.memory_path = Path(self.temp_dir.name) / "memory.json"
        self.config_path = Path(self.temp_dir.name) / "anora_config.json"

        self.original_pending_file = anora.CFG["pending_file"]
        self.original_memory_file = anora.CFG["memory_file"]
        self.original_auto_approve = anora.CFG.get("learn_auto_approve_enabled", False)
        self.original_config_file = anora.CONFIG_FILE
        self.original_facade_config_file = _app_facade.CONFIG_FILE

        anora.CFG["pending_file"] = str(self.pending_path)
        anora.CFG["memory_file"] = str(self.memory_path)
        anora.CFG["learn_auto_approve_enabled"] = False
        anora.CONFIG_FILE = str(self.config_path)
        _app_facade.CONFIG_FILE = str(self.config_path)

        anora.save_json(str(self.pending_path), {"items": []})
        anora.save_json(str(self.memory_path), {})

    def tearDown(self):
        anora.CFG["pending_file"] = self.original_pending_file
        anora.CFG["memory_file"] = self.original_memory_file
        anora.CFG["learn_auto_approve_enabled"] = self.original_auto_approve
        anora.CONFIG_FILE = self.original_config_file
        _app_facade.CONFIG_FILE = self.original_facade_config_file
        self.temp_dir.cleanup()

    def test_add_pending_fact_auto_approves_when_enabled(self):
        anora.CFG["learn_auto_approve_enabled"] = True

        with patch("anora.audit") as audit_mock:
            status = anora.add_pending_fact("city", "Brussels", source="auto", confidence=0.9)

        self.assertEqual(status, "approved")
        self.assertEqual(anora.load_json(str(self.memory_path), {}), {"city": "Brussels"})
        self.assertEqual(anora.load_json(str(self.pending_path), {"items": []}), {"items": []})

        event_types = [call.args[0].get("type") for call in audit_mock.call_args_list]
        self.assertIn("learn_auto_approved", event_types)

    def test_add_pending_fact_does_not_overwrite_conflicting_memory(self):
        anora.CFG["learn_auto_approve_enabled"] = True
        anora.save_json(str(self.memory_path), {"city": "Antwerp"})

        with patch("anora.audit") as audit_mock:
            status = anora.add_pending_fact("city", "Ghent", source="auto", confidence=0.9)

        self.assertEqual(status, "conflict_with_memory")
        self.assertEqual(anora.load_json(str(self.memory_path), {}), {"city": "Antwerp"})
        self.assertEqual(anora.load_json(str(self.pending_path), {"items": []}), {"items": []})

        event_types = [call.args[0].get("type") for call in audit_mock.call_args_list]
        self.assertIn("learn_auto_approved_conflict", event_types)

    def test_autolearn_command_persists_setting(self):
        speaker = SimpleNamespace(enabled=True, speak=lambda _text: None)

        with patch.object(anora, "_svc_classify_intent", None):
            enable_result = anora.handle_command(
                "autolearn on",
                speaker,
                typed_input=True,
                bypass_wake_word=True,
            )
        self.assertTrue(enable_result.ok, f"Expected ok=True, got message: {enable_result.message!r}")
        self.assertTrue(anora.CFG["learn_auto_approve_enabled"])
        self.assertTrue(anora.load_json(str(self.config_path), {}).get("learn_auto_approve_enabled"))

        with patch.object(anora, "_svc_classify_intent", None):
            disable_result = anora.handle_command(
                "autolearn off",
                speaker,
                typed_input=True,
                bypass_wake_word=True,
            )
        self.assertTrue(disable_result.ok, f"Expected ok=True, got message: {disable_result.message!r}")
        self.assertFalse(anora.CFG["learn_auto_approve_enabled"])
        self.assertFalse(anora.load_json(str(self.config_path), {}).get("learn_auto_approve_enabled"))


if __name__ == "__main__":
    unittest.main(verbosity=2)