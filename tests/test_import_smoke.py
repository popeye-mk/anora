"""Import smoke tests for top-level anora_core subdomain packages."""

import importlib
import unittest
import warnings


class TestAnoraCoreImportSmoke(unittest.TestCase):
    """Ensure top-level subdomain packages import without errors."""

    def test_top_level_subdomain_imports(self):
        warnings.filterwarnings(
            "ignore",
            message=r"builtin type (SwigPyPacked|SwigPyObject|swigvarlink) has no __module__ attribute",
            category=DeprecationWarning,
        )

        packages = [
            "anora_core.config",
            "anora_core.runtime",
            "anora_core.knowledge",
            "anora_core.memory",
            "anora_core.network",
            "anora_core.safety",
            "anora_core.smart_home",
            "anora_core.workflow",
            "anora_core.security",
            "anora_core.voice",
            "anora_core.conversation",
            "anora_core.profile",
            "anora_core.agents",
        ]

        for package in packages:
            with self.subTest(package=package):
                module = importlib.import_module(package)
                self.assertIsNotNone(module)

    def test_anora_core_init_exports_subpackages(self):
        """Verify network, safety, smart_home are re-exported from anora_core."""
        import anora_core

        for name in ("network", "safety", "smart_home"):
            with self.subTest(name=name):
                self.assertTrue(
                    hasattr(anora_core, name),
                    f"anora_core missing attribute '{name}'",
                )
                self.assertIn(name, anora_core.__all__)


if __name__ == "__main__":
    unittest.main(verbosity=2)
