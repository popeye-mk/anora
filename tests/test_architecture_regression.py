"""Architecture regression tests (Phase 0D.1).

Verify that:
- anora.py can import its startup/runtime dependencies without circular imports.
- server.py can assemble sync data through the public API boundary
  (assemble_sync_data) without importing private domain internals.
"""

import importlib
import sys
import unittest
import warnings


# Suppress SWIG deprecation noise that leaks from native extensions.
warnings.filterwarnings(
    "ignore",
    message=r"builtin type (SwigPyPacked|SwigPyObject|swigvarlink) has no __module__ attribute",
    category=DeprecationWarning,
)


class TestAnoraImportNoCycles(unittest.TestCase):
    """anora.py must import all runtime/startup deps without circular errors."""

    def test_anora_core_config_schema(self):
        mod = importlib.import_module("anora_core.config.schema")
        self.assertTrue(hasattr(mod, "build_defaults"))

    def test_anora_core_utils(self):
        mod = importlib.import_module("anora_core.utils")
        for name in ("load_json", "save_json", "now_ts", "data_path"):
            self.assertTrue(hasattr(mod, name), f"Missing {name}")

    def test_anora_core_resilience(self):
        mod = importlib.import_module("anora_core.resilience")
        self.assertTrue(hasattr(mod, "classify_error"))

    def test_anora_core_runtime_routing_patterns(self):
        mod = importlib.import_module("anora_core.runtime.routing_patterns")
        self.assertIsNotNone(mod)

    def test_anora_core_runtime_app_facade(self):
        mod = importlib.import_module("anora_core.runtime.app_facade")
        self.assertIsNotNone(mod)

    def test_anora_core_runtime_request_context(self):
        mod = importlib.import_module("anora_core.runtime.request_context")
        self.assertTrue(hasattr(mod, "RequestContext"))

    def test_anora_core_knowledge_resolver(self):
        mod = importlib.import_module("anora_core.knowledge.resolver")
        self.assertIsNotNone(mod)

    def test_anora_core_reporting(self):
        mod = importlib.import_module("anora_core.reporting")
        self.assertTrue(hasattr(mod, "report_error"))

    def test_anora_core_memory_facade(self):
        mod = importlib.import_module("anora_core.memory")
        self.assertTrue(hasattr(mod, "memory_all"))

    def test_anora_core_workflow_approval(self):
        mod = importlib.import_module("anora_core.workflow.approval")
        for name in ("approval_risk", "require_approval"):
            self.assertTrue(hasattr(mod, name), f"Missing {name}")

    def test_anora_core_workflow_notes(self):
        mod = importlib.import_module("anora_core.workflow.notes")
        self.assertTrue(hasattr(mod, "notes_all"))

    def test_anora_core_workflow_task_management(self):
        mod = importlib.import_module("anora_core.workflow.task_management")
        for name in ("task_list", "reminder_list"):
            self.assertTrue(hasattr(mod, name), f"Missing {name}")

    def test_anora_core_security(self):
        mod = importlib.import_module("anora_core.security")
        self.assertIsNotNone(mod)

    def test_anora_core_knowledge_facade(self):
        mod = importlib.import_module("anora_core.knowledge")
        self.assertIsNotNone(mod)

    def test_anora_core_voice_facade(self):
        mod = importlib.import_module("anora_core.voice")
        self.assertIsNotNone(mod)

    def test_all_anora_runtime_deps_import_together(self):
        """Import the same deps anora.py imports, in the same order."""
        modules = [
            "anora_core.config.schema",
            "anora_core.utils",
            "anora_core.resilience",
            "anora_core.runtime.routing_patterns",
            "anora_core.knowledge.resolver",
            "anora_core.reporting",
            "anora_core.runtime.app_facade",
            "anora_core.security",
            "anora_core.config.runtime",
            "anora_core.runtime.request_context",
            "anora_core.memory",
            "anora_core.workflow.approval",
            "anora_core.workflow.notes",
            "anora_core.workflow.task_management",
            "anora_core.knowledge",
            "anora_core.voice",
            "anora_core.knowledge.query",
            "anora_core.knowledge.belgium_kb",
        ]
        for mod_name in modules:
            with self.subTest(module=mod_name):
                importlib.import_module(mod_name)


class TestServerSyncAPIBoundary(unittest.TestCase):
    """server.py must assemble sync data via the public boundary only."""

    def test_sync_module_imports_cleanly(self):
        mod = importlib.import_module("anora_core.runtime.sync")
        self.assertTrue(hasattr(mod, "assemble_sync_data"))

    def test_assemble_sync_data_returns_expected_keys(self):
        from anora_core.runtime.sync import assemble_sync_data

        result = assemble_sync_data()
        self.assertIsInstance(result, dict)
        self.assertTrue(result.get("ok"))
        for key in ("notes", "tasks", "reminders", "memory", "config"):
            self.assertIn(key, result, f"Missing key: {key}")

    def test_assemble_sync_data_with_config_callback(self):
        from anora_core.runtime.sync import assemble_sync_data

        sentinel = {"test_flag": True}
        result = assemble_sync_data(get_config_cb=lambda: sentinel)
        self.assertEqual(result["config"], sentinel)

    def test_server_does_not_import_private_domain_modules(self):
        """server.py should use the sync boundary, not direct domain imports."""
        import ast
        import pathlib

        server_path = pathlib.Path(__file__).resolve().parent.parent / "server.py"
        with open(server_path, "r", encoding="utf-8-sig") as f:
            tree = ast.parse(f.read(), filename="server.py")

        private_domains = {
            "anora_core.workflow.notes",
            "anora_core.workflow.task_management",
            "anora_core.memory",
        }

        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                module = None
                if isinstance(node, ast.ImportFrom) and node.module:
                    module = node.module
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        module = alias.name
                if module in private_domains:
                    self.fail(
                        f"server.py imports '{module}' directly; "
                        f"use anora_core.runtime.sync.assemble_sync_data instead"
                    )

    def test_server_imports_sync_from_public_path(self):
        """server.py must import assemble_sync_data from the public path."""
        import ast
        import pathlib

        server_path = pathlib.Path(__file__).resolve().parent.parent / "server.py"
        with open(server_path, "r", encoding="utf-8-sig") as f:
            tree = ast.parse(f.read(), filename="server.py")

        found = False
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "anora_core.runtime.sync"
            ):
                names = [alias.name for alias in node.names]
                if "assemble_sync_data" in names:
                    found = True
                    break

        self.assertTrue(found, "server.py should import assemble_sync_data from anora_core.runtime.sync")


if __name__ == "__main__":
    unittest.main(verbosity=2)
