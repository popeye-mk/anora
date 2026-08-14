"""Tests for anora_core/config/persistence.py — load, save, validation, GUI filtering."""

import json
import os
import tempfile
import unittest

from anora_core.config.schema import CONFIG_SCHEMA, PROTECTED_KEYS


# ── Helpers ──────────────────────────────────────────────────────────────

_audit_log: list = []


def _fake_audit(event):
    _audit_log.append(event)


def _fake_save_json(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)


class TestLoadPersistedConfig(unittest.TestCase):
    """Tests for load_persisted_config()."""

    def setUp(self):
        _audit_log.clear()
        self.tmpdir = tempfile.mkdtemp()
        self.config_file = os.path.join(self.tmpdir, "anora_config.json")

    def tearDown(self):
        for name in os.listdir(self.tmpdir):
            os.unlink(os.path.join(self.tmpdir, name))
        os.rmdir(self.tmpdir)

    def _write_config(self, data):
        with open(self.config_file, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_load_valid_config(self):
        from anora_core.config.persistence import load_persisted_config

        self._write_config({"tts_enabled": False, "listen_timeout_seconds": 10})
        cfg = {"tts_enabled": True, "listen_timeout_seconds": 6}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        self.assertFalse(cfg["tts_enabled"])
        self.assertEqual(cfg["listen_timeout_seconds"], 10)
        audit_types = [e["type"] for e in _audit_log]
        self.assertIn("config_loaded_from_file", audit_types)

    def test_load_skips_protected_keys(self):
        from anora_core.config.persistence import load_persisted_config

        self._write_config({"pin": "9999", "tts_enabled": False})
        cfg = {"pin": "1234", "tts_enabled": True}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        # Protected key "pin" must not be overwritten
        self.assertEqual(cfg["pin"], "1234")
        # Non-protected key applied
        self.assertFalse(cfg["tts_enabled"])

    def test_load_missing_file_is_noop(self):
        from anora_core.config.persistence import load_persisted_config

        cfg = {"tts_enabled": True}
        missing = os.path.join(self.tmpdir, "does_not_exist.json")
        load_persisted_config(cfg, missing, PROTECTED_KEYS, _fake_audit)

        self.assertTrue(cfg["tts_enabled"])
        self.assertEqual(_audit_log, [])

    def test_load_corrupt_json_audits_error(self):
        from anora_core.config.persistence import load_persisted_config

        with open(self.config_file, "w", encoding="utf-8") as fh:
            fh.write("{not valid json!!!")
        cfg = {"tts_enabled": True}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        # Config unchanged
        self.assertTrue(cfg["tts_enabled"])
        audit_types = [e["type"] for e in _audit_log]
        self.assertIn("config_load_error", audit_types)

    def test_load_with_unknown_keys_accepted(self):
        from anora_core.config.persistence import load_persisted_config

        self._write_config({"future_feature_xyz": 42, "tts_enabled": False})
        cfg = {"tts_enabled": True}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        # Unknown key passes through (forward-compat)
        self.assertEqual(cfg["future_feature_xyz"], 42)
        self.assertFalse(cfg["tts_enabled"])

    def test_load_invalid_value_replaced_with_schema_default(self):
        from anora_core.config.persistence import load_persisted_config

        # listen_timeout_seconds has min=1; -5 violates that
        self._write_config({"listen_timeout_seconds": -5})
        cfg = {"listen_timeout_seconds": 6}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        schema_default = CONFIG_SCHEMA["listen_timeout_seconds"]["default"]
        self.assertEqual(cfg["listen_timeout_seconds"], schema_default)

        # Audit should mention invalid keys
        loaded_evt = next(e for e in _audit_log if e["type"] == "config_loaded_from_file")
        self.assertIn("listen_timeout_seconds", loaded_evt.get("invalid_keys", []))

    def test_load_wrong_type_replaced_with_schema_default(self):
        from anora_core.config.persistence import load_persisted_config

        # tts_enabled should be bool, not string
        self._write_config({"tts_enabled": "yes_please"})
        cfg = {"tts_enabled": True}
        load_persisted_config(cfg, self.config_file, PROTECTED_KEYS, _fake_audit)

        schema_default = CONFIG_SCHEMA["tts_enabled"]["default"]
        self.assertEqual(cfg["tts_enabled"], schema_default)


class TestSaveConfigToFile(unittest.TestCase):
    """Tests for save_config_to_file()."""

    def setUp(self):
        _audit_log.clear()
        self.tmpdir = tempfile.mkdtemp()
        self.config_file = os.path.join(self.tmpdir, "anora_config.json")

    def tearDown(self):
        for name in os.listdir(self.tmpdir):
            os.unlink(os.path.join(self.tmpdir, name))
        os.rmdir(self.tmpdir)

    def test_save_and_reload_round_trip(self):
        from anora_core.config.persistence import save_config_to_file, load_persisted_config

        cfg = {"tts_enabled": True, "listen_timeout_seconds": 6}
        ok, msg = save_config_to_file(
            {"tts_enabled": False}, cfg, self.config_file, PROTECTED_KEYS, _fake_save_json, _fake_audit,
        )
        self.assertTrue(ok)
        self.assertFalse(cfg["tts_enabled"])

        # Reload into a fresh dict
        cfg2 = {"tts_enabled": True}
        _audit_log.clear()
        load_persisted_config(cfg2, self.config_file, PROTECTED_KEYS, _fake_audit)
        self.assertFalse(cfg2["tts_enabled"])

    def test_save_rejects_protected_keys(self):
        from anora_core.config.persistence import save_config_to_file

        cfg = {"pin": "1234"}
        ok, msg = save_config_to_file(
            {"pin": "hack"}, cfg, self.config_file, PROTECTED_KEYS, _fake_save_json, _fake_audit,
        )
        self.assertFalse(ok)
        self.assertIn("protected", msg.lower())
        # Value unchanged
        self.assertEqual(cfg["pin"], "1234")

    def test_save_validates_values(self):
        from anora_core.config.persistence import save_config_to_file

        cfg = {"listen_timeout_seconds": 6}
        # min=1, so -10 should be rejected
        ok, msg = save_config_to_file(
            {"listen_timeout_seconds": -10}, cfg, self.config_file, PROTECTED_KEYS, _fake_save_json, _fake_audit,
        )
        self.assertFalse(ok)
        self.assertIn("validation", msg.lower())
        # Value unchanged
        self.assertEqual(cfg["listen_timeout_seconds"], 6)

    def test_save_partial_rejection(self):
        from anora_core.config.persistence import save_config_to_file

        cfg = {"tts_enabled": True, "listen_timeout_seconds": 6}
        # tts_enabled=False is valid; listen_timeout_seconds=-10 is invalid
        ok, msg = save_config_to_file(
            {"tts_enabled": False, "listen_timeout_seconds": -10},
            cfg, self.config_file, PROTECTED_KEYS, _fake_save_json, _fake_audit,
        )
        # Should succeed (partial — valid keys saved)
        self.assertTrue(ok)
        self.assertFalse(cfg["tts_enabled"])
        # Invalid key unchanged
        self.assertEqual(cfg["listen_timeout_seconds"], 6)

    def test_save_audits_event(self):
        from anora_core.config.persistence import save_config_to_file

        cfg = {"tts_enabled": True}
        save_config_to_file(
            {"tts_enabled": False}, cfg, self.config_file, PROTECTED_KEYS, _fake_save_json, _fake_audit,
        )
        audit_types = [e["type"] for e in _audit_log]
        self.assertIn("config_saved_to_file", audit_types)


class TestGetConfigForGui(unittest.TestCase):
    """Tests for get_config_for_gui()."""

    def test_excludes_protected_keys(self):
        from anora_core.config.persistence import get_config_for_gui

        cfg = {"pin": "1234", "tts_enabled": True, "assistant_name": "Anora"}
        result = get_config_for_gui(cfg, PROTECTED_KEYS)
        self.assertNotIn("pin", result)
        self.assertIn("tts_enabled", result)
        self.assertIn("assistant_name", result)

    def test_excludes_sensitive_infra_keys(self):
        from anora_core.config.persistence import get_config_for_gui

        cfg = {"ollama_url": "http://localhost:11434", "tts_enabled": True}
        result = get_config_for_gui(cfg, PROTECTED_KEYS)
        self.assertNotIn("ollama_url", result)
        self.assertIn("tts_enabled", result)

    def test_excludes_underscore_prefixed_keys(self):
        from anora_core.config.persistence import get_config_for_gui

        cfg = {"_internal_flag": True, "tts_enabled": True}
        result = get_config_for_gui(cfg, PROTECTED_KEYS)
        self.assertNotIn("_internal_flag", result)
        self.assertIn("tts_enabled", result)


if __name__ == "__main__":
    unittest.main()
