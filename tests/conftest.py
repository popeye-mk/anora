"""Shared fixtures for Anora test suite.

Provides automatic ``sys.modules`` isolation for skill test files that
inject fake modules.  Each test file that defines ``_FAKE_SYS_MODULES``
(dict mapping module name → fake module object) and ``_SKILL_REBINDS``
(dict mapping skill module name → list of public names to re-bind) will
have its fakes injected before tests and restored afterwards.

Also provides session-wide isolation for episodic memory so that
integration tests (handle_command, dispatcher) never pollute the real
``data/memory/memory_episodic.json`` file.
"""

import importlib
import json
import os
import sys
import tempfile

import pytest


@pytest.fixture(autouse=True, scope="module")
def _isolate_skill_test_modules(request):
    """Inject per-module fakes and reload cached skill modules.

    Test files that stub ``sys.modules`` should define two module-level dicts:

    ``_FAKE_SYS_MODULES``
        ``{module_name: fake_module}`` — entries to force into
        ``sys.modules`` before this module's tests run.

    ``_SKILL_REBINDS``
        ``{skill_module_name: [name1, name2, ...]}`` — skill modules to
        reload so their top-level bindings pick up the fakes, plus the
        names to re-bind in the test module's namespace.
    """
    mod = request.module
    fakes = getattr(mod, "_FAKE_SYS_MODULES", None)
    if fakes is None:
        yield
        return

    # 1. Save originals for every key we will touch.
    saved = {}
    for key in fakes:
        saved[key] = sys.modules.get(key)

    skill_rebinds = getattr(mod, "_SKILL_REBINDS", {})
    for sk in skill_rebinds:
        saved[sk] = sys.modules.get(sk)

    # 2. Inject fakes.
    for key, val in fakes.items():
        sys.modules[key] = val

    # 3. Pop cached skill modules and re-import so their top-level bindings
    #    resolve against the fakes.  Then update the test module's references.
    for sk, names in skill_rebinds.items():
        sys.modules.pop(sk, None)
        importlib.import_module(sk)
        skill_mod = sys.modules[sk]
        for name in names:
            if hasattr(skill_mod, name):
                mod.__dict__[name] = getattr(skill_mod, name)

    yield

    # 4. Restore originals so later test modules are not affected.
    for key, orig in saved.items():
        if orig is not None:
            sys.modules[key] = orig
        elif key in sys.modules:
            del sys.modules[key]

    # 5. Force-reload core modules that may have been corrupted by fakes.
    #    This prevents test pollution where a fake module leaks into later
    #    test modules that import from the real package.
    _core_modules_to_heal = [
        "anora",
        "anora_core",
        "anora_core.memory",
        "anora_core.memory.entity_tags",
        "anora_core.memory.learning",
        "anora_core.memory.write_protection",
        "anora_core.memory.store",
        "anora_core.memory.episodic_store",
        "anora_core.utils",
        "anora_core.security",
        "anora_core.knowledge",
        "anora_core.workflow",
        "anora_core.workflow.approval",
    ]
    for mod_name in _core_modules_to_heal:
        mod = sys.modules.get(mod_name)
        if mod is not None and not hasattr(mod, "__file__"):
            # This is a fake module (no __file__) — remove it so the next
            # import triggers a fresh load from disk.
            del sys.modules[mod_name]


# ---------------------------------------------------------------------------
# Episodic memory isolation — redirect writes to a temp file so integration
# tests that call handle_command() / episodic_add() never corrupt or bloat
# the real data/memory/memory_episodic.json.
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True, scope="session")
def _isolate_episodic_memory(tmp_path_factory):
    """Redirect episodic memory to a disposable temp file for the session."""
    tmp_dir = tmp_path_factory.mktemp("episodic")
    tmp_file = str(tmp_dir / "memory_episodic.json")
    with open(tmp_file, "w", encoding="utf-8") as fh:
        json.dump([], fh)

    # Patch CFG *after* anora has been imported (lazy — only if loaded).
    anora_mod = sys.modules.get("anora")
    original_value = None
    patched = False

    if anora_mod is not None and hasattr(anora_mod, "CFG"):
        original_value = anora_mod.CFG.get("memory_episodic_file")
        anora_mod.CFG["memory_episodic_file"] = tmp_file
        patched = True

    yield

    if patched and anora_mod is not None and hasattr(anora_mod, "CFG"):
        if original_value is not None:
            anora_mod.CFG["memory_episodic_file"] = original_value
        else:
            anora_mod.CFG.pop("memory_episodic_file", None)
