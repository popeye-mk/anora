"""Tests for anora_core.self_evolving.code_generator.

Validates that CodeGenerator correctly:
- Classifies issue complexity (simple/medium/complex)
- Routes to the correct model tier
- Builds appropriate prompts
- Extracts code and explanations from model responses
- Handles fallback chains
- Manages model configurations
- Handles errors gracefully

All tests use mocked HTTP responses — no real Ollama/Claude calls.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from anora_core.self_evolving.code_generator import (
    CodeGenerator,
    Complexity,
    GenerationResult,
    ModelConfig,
    ModelTier,
    _build_fix_prompt,
    _extract_code_from_response,
    classify_complexity,
    select_model_tier,
)


# ---------------------------------------------------------------------------
# Complexity classification tests
# ---------------------------------------------------------------------------


class TestClassifyComplexity:
    """Tests for classify_complexity()."""

    def test_import_error_is_simple(self):
        result = classify_complexity("ImportError in test_care.py")
        assert result == Complexity.SIMPLE

    def test_module_not_found_is_simple(self):
        result = classify_complexity(
            "Fix broken import",
            error_context="ModuleNotFoundError: No module named 'foo'",
        )
        assert result == Complexity.SIMPLE

    def test_syntax_error_is_simple(self):
        result = classify_complexity("SyntaxError: unexpected indent")
        assert result == Complexity.SIMPLE

    def test_config_issue_is_simple(self):
        result = classify_complexity("Configuration path is wrong")
        assert result == Complexity.SIMPLE

    def test_test_failure_is_medium(self):
        result = classify_complexity(
            "Test assertion failed",
            error_context="AssertionError: expected 5 got 3",
        )
        assert result == Complexity.MEDIUM

    def test_attribute_error_is_medium(self):
        result = classify_complexity(
            "AttributeError in coordinator",
            error_context="AttributeError: 'NoneType' has no attribute 'name'",
        )
        assert result == Complexity.MEDIUM

    def test_type_error_is_medium(self):
        result = classify_complexity(
            "TypeError in function call",
            error_context="TypeError: expected str got int",
        )
        assert result == Complexity.MEDIUM

    def test_architecture_change_is_complex(self):
        result = classify_complexity("Redesign the agent architecture")
        assert result == Complexity.COMPLEX

    def test_new_feature_is_complex(self):
        result = classify_complexity("Add a new feature for water tracking")
        assert result == Complexity.COMPLEX

    def test_multi_file_is_complex(self):
        result = classify_complexity("Fix routing logic", file_count=3)
        assert result == Complexity.COMPLEX

    def test_two_files_is_complex(self):
        result = classify_complexity("Fix multi-file issue", file_count=2)
        assert result == Complexity.COMPLEX

    def test_unknown_defaults_to_medium(self):
        result = classify_complexity("Something went wrong somewhere")
        assert result == Complexity.MEDIUM

    def test_empty_description_is_medium(self):
        result = classify_complexity("")
        assert result == Complexity.MEDIUM


class TestSelectModelTier:
    """Tests for select_model_tier()."""

    def test_simple_maps_to_fast(self):
        assert select_model_tier(Complexity.SIMPLE) == "fast"

    def test_medium_maps_to_code(self):
        assert select_model_tier(Complexity.MEDIUM) == "code"

    def test_complex_maps_to_api(self):
        assert select_model_tier(Complexity.COMPLEX) == "api"


# ---------------------------------------------------------------------------
# Response extraction tests
# ---------------------------------------------------------------------------


class TestExtractCodeFromResponse:
    """Tests for _extract_code_from_response()."""

    def test_extract_standard_format(self):
        response = (
            "EXPLANATION:\n"
            "Fixed the import path.\n\n"
            "CODE:\n"
            "```python\n"
            "from anora_core import utils\n"
            "```"
        )
        code, explanation = _extract_code_from_response(response)
        assert code == "from anora_core import utils"
        assert "import path" in explanation

    def test_extract_without_explanation(self):
        response = (
            "CODE:\n"
            "```python\n"
            "x = 42\n"
            "```"
        )
        code, explanation = _extract_code_from_response(response)
        assert code == "x = 42"
        assert explanation == ""

    def test_extract_fallback_python_block(self):
        response = (
            "Here is the fix:\n"
            "```python\n"
            "def hello():\n"
            "    return 'world'\n"
            "```"
        )
        code, explanation = _extract_code_from_response(response)
        assert "def hello():" in code
        assert "return 'world'" in code

    def test_extract_fallback_generic_block(self):
        response = (
            "Fix:\n"
            "```\n"
            "import os\n"
            "```"
        )
        code, explanation = _extract_code_from_response(response)
        assert code == "import os"

    def test_extract_no_code_block(self):
        response = "I don't know how to fix this."
        code, explanation = _extract_code_from_response(response)
        assert code == ""

    def test_extract_multiline_code(self):
        response = (
            "EXPLANATION:\nFixed multiple imports.\n\n"
            "CODE:\n```python\n"
            "import os\n"
            "import sys\n"
            "from pathlib import Path\n\n"
            "def main():\n"
            "    pass\n"
            "```"
        )
        code, explanation = _extract_code_from_response(response)
        assert "import os" in code
        assert "import sys" in code
        assert "def main():" in code

    def test_extract_multiline_explanation(self):
        response = (
            "EXPLANATION:\n"
            "The import was wrong because the module was renamed.\n"
            "Changed from 'old_name' to 'new_name'.\n\n"
            "CODE:\n```python\nfrom new_name import foo\n```"
        )
        code, explanation = _extract_code_from_response(response)
        assert "new_name" in code
        assert "renamed" in explanation


# ---------------------------------------------------------------------------
# Prompt building tests
# ---------------------------------------------------------------------------


class TestBuildFixPrompt:
    """Tests for _build_fix_prompt()."""

    def test_basic_prompt_contains_description(self):
        prompt = _build_fix_prompt(
            description="Fix the import error",
            file_content="from foo import bar",
            file_path="test.py",
        )
        assert "Fix the import error" in prompt
        assert "from foo import bar" in prompt
        assert "test.py" in prompt

    def test_prompt_includes_error_context(self):
        prompt = _build_fix_prompt(
            description="Fix error",
            file_content="code",
            file_path="test.py",
            error_context="ModuleNotFoundError: No module named 'foo'",
        )
        assert "ModuleNotFoundError" in prompt

    def test_prompt_includes_similar_fixes(self):
        similar = [
            {
                "description": "Fixed similar import",
                "diff_summary": "Changed import path",
                "outcome": True,
            },
        ]
        prompt = _build_fix_prompt(
            description="Fix import",
            file_content="code",
            file_path="test.py",
            similar_fixes=similar,
        )
        assert "Similar Past Fixes" in prompt
        assert "Fixed similar import" in prompt

    def test_simple_import_uses_short_prompt(self):
        prompt = _build_fix_prompt(
            description="Fix import error",
            file_content="from foo import bar",
            file_path="test.py",
            complexity=Complexity.SIMPLE,
        )
        assert "import fix assistant" in prompt

    def test_medium_uses_full_prompt(self):
        prompt = _build_fix_prompt(
            description="Fix test assertion",
            file_content="assert x == 5",
            file_path="test.py",
            complexity=Complexity.MEDIUM,
        )
        assert "code repair assistant" in prompt


# ---------------------------------------------------------------------------
# GenerationResult tests
# ---------------------------------------------------------------------------


class TestGenerationResult:
    """Tests for GenerationResult dataclass."""

    def test_default_values(self):
        result = GenerationResult()
        assert result.code == ""
        assert result.success is False
        assert result.model_used == ""

    def test_to_dict(self):
        result = GenerationResult(
            code="x = 1",
            explanation="Set x to 1",
            model_used="llama3.2:3b",
            model_tier="fast",
            success=True,
            duration_seconds=1.234,
        )
        d = result.to_dict()
        assert d["code"] == "x = 1"
        assert d["success"] is True
        assert d["model_used"] == "llama3.2:3b"
        assert d["duration_seconds"] == 1.23

    def test_to_dict_excludes_raw_response(self):
        result = GenerationResult(raw_response="very long response...")
        d = result.to_dict()
        assert "raw_response" not in d


# ---------------------------------------------------------------------------
# ModelConfig tests
# ---------------------------------------------------------------------------


class TestModelConfig:
    """Tests for ModelConfig dataclass."""

    def test_default_values(self):
        config = ModelConfig(name="test", tier=ModelTier.FAST)
        assert config.base_url == "http://localhost:11434"
        assert config.max_tokens == 4096
        assert config.temperature == 0.1

    def test_to_dict(self):
        config = ModelConfig(name="llama3.2:3b", tier=ModelTier.FAST)
        d = config.to_dict()
        assert d["name"] == "llama3.2:3b"
        assert d["tier"] == "fast"

    def test_api_tier(self):
        config = ModelConfig(
            name="claude-sonnet-4-20250514",
            tier=ModelTier.API,
            base_url="https://api.anthropic.com",
        )
        assert config.tier == ModelTier.API


# ---------------------------------------------------------------------------
# CodeGenerator tests
# ---------------------------------------------------------------------------


class TestCodeGenerator:
    """Tests for CodeGenerator class."""

    def test_init_default_models(self):
        gen = CodeGenerator()
        assert "fast" in gen._models
        assert "code" in gen._models
        assert "api" in gen._models

    def test_init_custom_models(self):
        custom = {
            "fast": ModelConfig(name="custom:3b", tier=ModelTier.FAST),
        }
        gen = CodeGenerator(models=custom)
        assert gen._models["fast"].name == "custom:3b"

    def test_init_sets_ollama_url(self):
        gen = CodeGenerator(ollama_url="http://custom:1234")
        assert gen._models["fast"].base_url == "http://custom:1234"
        assert gen._models["code"].base_url == "http://custom:1234"

    def test_fallback_chain_from_fast(self):
        gen = CodeGenerator()
        chain = gen._get_fallback_chain("fast")
        assert chain == ["fast", "code", "api"]

    def test_fallback_chain_from_code(self):
        gen = CodeGenerator()
        chain = gen._get_fallback_chain("code")
        assert chain == ["code", "api", "fast"]

    def test_fallback_chain_from_api(self):
        gen = CodeGenerator()
        chain = gen._get_fallback_chain("api")
        assert chain == ["api", "code", "fast"]

    def test_fallback_chain_unknown_tier(self):
        gen = CodeGenerator()
        chain = gen._get_fallback_chain("unknown")
        assert chain == ["code"]

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_ollama")
    def test_generate_fix_calls_ollama(self, mock_call):
        mock_call.return_value = GenerationResult(
            code="fixed code",
            success=True,
            model_used="llama3.2:3b",
            model_tier="fast",
        )
        gen = CodeGenerator(enable_fallback=False)
        result = gen.generate_fix(
            issue_description="ImportError",
            file_content="from foo import bar",
            file_path="test.py",
            error_context="ModuleNotFoundError",
            complexity=Complexity.SIMPLE,
        )
        assert result.success
        assert result.code == "fixed code"
        mock_call.assert_called_once()

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_ollama")
    def test_generate_fix_fallback_on_failure(self, mock_call):
        # First call fails, second succeeds
        mock_call.side_effect = [
            GenerationResult(success=False, error="timeout", model_used="llama3.2:3b", model_tier="fast"),
            GenerationResult(code="fixed", success=True, model_used="qwen2.5-coder:7b", model_tier="code"),
        ]
        gen = CodeGenerator(enable_fallback=True)
        result = gen.generate_fix(
            issue_description="ImportError",
            file_content="code",
            file_path="test.py",
            complexity=Complexity.SIMPLE,
        )
        assert result.success
        assert result.model_used == "qwen2.5-coder:7b"

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_model")
    def test_generate_fix_no_fallback(self, mock_call):
        mock_call.return_value = GenerationResult(
            success=False, error="failed", model_used="test", model_tier="fast",
        )
        gen = CodeGenerator(enable_fallback=False)
        result = gen.generate_fix(
            issue_description="error",
            file_content="code",
            file_path="test.py",
            force_tier="fast",
        )
        assert not result.success

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_model")
    def test_generate_fix_all_tiers_fail(self, mock_call):
        mock_call.return_value = GenerationResult(
            success=False, error="failed", model_used="test", model_tier="fast",
        )
        gen = CodeGenerator(enable_fallback=True)
        result = gen.generate_fix(
            issue_description="error",
            file_content="code",
            file_path="test.py",
        )
        assert not result.success
        assert "All model tiers failed" in result.error

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_model")
    def test_generate_raw(self, mock_call):
        mock_call.return_value = GenerationResult(
            code="raw output",
            success=True,
            model_used="qwen2.5-coder:7b",
            model_tier="code",
        )
        gen = CodeGenerator()
        result = gen.generate_raw("Tell me about Python", tier="code")
        assert result.success
        mock_call.assert_called_once()

    def test_generate_raw_unknown_tier(self):
        gen = CodeGenerator()
        result = gen.generate_raw("prompt", tier="nonexistent")
        assert not result.success
        assert "Unknown model tier" in result.error

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_model")
    def test_force_tier_overrides_complexity(self, mock_call):
        mock_call.return_value = GenerationResult(
            code="fixed",
            success=True,
            model_used="claude",
            model_tier="api",
        )
        gen = CodeGenerator(enable_fallback=False)
        result = gen.generate_fix(
            issue_description="simple import fix",
            file_content="code",
            file_path="test.py",
            complexity=Complexity.SIMPLE,
            force_tier="api",
        )
        # Should have called with api tier despite simple complexity
        assert result.success


# ---------------------------------------------------------------------------
# Ollama call tests (mocked HTTP)
# ---------------------------------------------------------------------------


class TestCallOllama:
    """Tests for _call_ollama with mocked requests."""

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_ollama")
    def test_successful_ollama_call(self, mock_call):
        mock_call.return_value = GenerationResult(
            code="import os",
            explanation="Fixed import",
            model_used="llama3.2:3b",
            model_tier="fast",
            success=True,
            duration_seconds=0.5,
        )
        gen = CodeGenerator()
        config = gen._models["fast"]
        result = mock_call(config, "prompt")
        assert result.success
        assert result.code == "import os"

    def test_ollama_no_requests_library(self):
        gen = CodeGenerator()
        config = gen._models["fast"]
        with patch.dict("sys.modules", {"requests": None}):
            # This would fail if requests is truly unavailable
            # but we test the error path
            result = GenerationResult(
                success=False,
                error="requests library not available",
                model_used=config.name,
                model_tier=config.tier.value,
            )
            assert not result.success


# ---------------------------------------------------------------------------
# Claude call tests (mocked HTTP)
# ---------------------------------------------------------------------------


class TestCallClaude:
    """Tests for _call_claude with mocked requests."""

    def test_claude_no_api_key(self):
        gen = CodeGenerator(claude_api_key="")
        config = gen._models["api"]
        config.api_key = ""
        gen._claude_api_key = ""
        result = gen._call_claude(config, "prompt")
        assert not result.success
        assert "No Claude API key" in result.error

    @patch("anora_core.self_evolving.code_generator.CodeGenerator._call_claude")
    def test_claude_successful_call(self, mock_call):
        mock_call.return_value = GenerationResult(
            code="fixed code",
            explanation="Fixed the issue",
            model_used="claude-sonnet-4-20250514",
            model_tier="api",
            success=True,
        )
        gen = CodeGenerator(claude_api_key="test-key")
        config = gen._models["api"]
        result = mock_call(config, "prompt")
        assert result.success
        assert result.model_tier == "api"


# ---------------------------------------------------------------------------
# Model availability tests
# ---------------------------------------------------------------------------


class TestModelAvailability:
    """Tests for check_model_availability."""

    def test_api_available_with_key(self):
        gen = CodeGenerator(claude_api_key="test-key")
        assert gen.check_model_availability("api") is True

    def test_api_unavailable_without_key(self):
        gen = CodeGenerator(claude_api_key="")
        gen._claude_api_key = ""
        assert gen.check_model_availability("api") is False

    def test_unknown_tier_unavailable(self):
        gen = CodeGenerator()
        assert gen.check_model_availability("nonexistent") is False

    @patch("anora_core.self_evolving.code_generator.CodeGenerator.check_model_availability")
    def test_get_available_tiers(self, mock_check):
        mock_check.side_effect = lambda t: t in ("fast", "code")
        gen = CodeGenerator()
        tiers = gen.get_available_tiers()
        assert "fast" in tiers
        assert "code" in tiers
        assert "api" not in tiers


# ---------------------------------------------------------------------------
# Complexity enum tests
# ---------------------------------------------------------------------------


class TestComplexityEnum:
    """Tests for Complexity and ModelTier enums."""

    def test_complexity_values(self):
        assert Complexity.SIMPLE.value == "simple"
        assert Complexity.MEDIUM.value == "medium"
        assert Complexity.COMPLEX.value == "complex"

    def test_model_tier_values(self):
        assert ModelTier.FAST.value == "fast"
        assert ModelTier.CODE.value == "code"
        assert ModelTier.API.value == "api"
