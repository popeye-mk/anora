"""Code Generator — wraps Ollama and Claude for LLM-based code generation.

Routes code generation requests to the appropriate model based on
complexity:
  - Simple (import fix, config)       → llama3.2:3b  (GPU, fast)
  - Medium (test fix, small refactor) → qwen2.5-coder:7b (CPU)
  - Complex (new logic, architecture) → Claude API (cost-controlled)

Example::

    gen = CodeGenerator()
    result = gen.generate_fix(
        issue_description="ImportError: cannot import 'foo' from 'bar'",
        file_content="from bar import foo\\n...",
        file_path="tests/test_example.py",
        error_context="ModuleNotFoundError: No module named 'bar.foo'",
    )
    print(result.code)
    print(result.explanation)
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


class Complexity(Enum):
    """Issue complexity level for model routing."""

    SIMPLE = "simple"    # import fix, config tweak, typo
    MEDIUM = "medium"    # test fix, small refactor, missing method
    COMPLEX = "complex"  # new logic, architecture change, multi-file


class ModelTier(Enum):
    """Available model tiers."""

    FAST = "fast"    # llama3.2:3b — GPU, quick
    CODE = "code"    # qwen2.5-coder:7b — CPU, code-focused
    API = "api"      # Claude — cloud, expensive


@dataclass
class GenerationResult:
    """Result of a code generation request."""

    code: str = ""                  # The generated/fixed code
    explanation: str = ""           # What was changed and why
    model_used: str = ""            # Which model produced this
    model_tier: str = ""            # fast / code / api
    prompt_tokens: int = 0          # Approximate input tokens
    completion_tokens: int = 0      # Approximate output tokens
    duration_seconds: float = 0.0   # Wall-clock time
    success: bool = False           # Whether generation succeeded
    error: str = ""                 # Error message if failed
    raw_response: str = ""          # Full model response (for debugging)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "explanation": self.explanation,
            "model_used": self.model_used,
            "model_tier": self.model_tier,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "duration_seconds": round(self.duration_seconds, 2),
            "success": self.success,
            "error": self.error,
        }


@dataclass
class ModelConfig:
    """Configuration for a specific model."""

    name: str                       # Model name (e.g. "llama3.2:3b")
    tier: ModelTier                 # Which tier this model belongs to
    base_url: str = "http://localhost:11434"  # Ollama API URL
    api_key: str = ""               # API key (for Claude)
    max_tokens: int = 4096          # Max output tokens
    temperature: float = 0.1        # Low temperature for code
    timeout: int = 120              # Request timeout in seconds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "tier": self.tier.value,
            "base_url": self.base_url,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "timeout": self.timeout,
        }


# ---------------------------------------------------------------------------
# Default model configurations
# ---------------------------------------------------------------------------

_DEFAULT_MODELS: Dict[str, ModelConfig] = {
    "fast": ModelConfig(
        name="llama3.2:3b",
        tier=ModelTier.FAST,
        max_tokens=2048,
        temperature=0.1,
        timeout=60,
    ),
    "code": ModelConfig(
        name="qwen2.5-coder:7b",
        tier=ModelTier.CODE,
        max_tokens=4096,
        temperature=0.1,
        timeout=180,
    ),
    "api": ModelConfig(
        name="claude-sonnet-4-20250514",
        tier=ModelTier.API,
        base_url="https://api.anthropic.com",
        max_tokens=4096,
        temperature=0.1,
        timeout=120,
    ),
}

# ---------------------------------------------------------------------------
# Complexity classification
# ---------------------------------------------------------------------------

# Keywords that suggest simple fixes
_SIMPLE_KEYWORDS = frozenset({
    "import", "importerror", "modulenotfounderror", "typo", "spelling",
    "missing comma", "syntax", "indentation", "indent", "config",
    "configuration", "path", "filepath", "missing colon",
})

# Keywords that suggest medium complexity
_MEDIUM_KEYWORDS = frozenset({
    "test", "assertion", "assertionerror", "fixture", "mock",
    "refactor", "rename", "method", "function", "parameter",
    "argument", "return", "type", "typeerror", "attributeerror",
    "keyerror", "valueerror", "indexerror",
})

# Keywords that suggest complex fixes
_COMPLEX_KEYWORDS = frozenset({
    "architecture", "redesign", "new feature", "new skill", "feature",
    "multi-file", "database", "migration", "security", "auth",
    "encryption", "protocol", "api design",
})


def classify_complexity(
    description: str,
    error_context: str = "",
    file_count: int = 1,
) -> Complexity:
    """Classify the complexity of a fix based on description and context.

    Args:
        description: What needs to be fixed.
        error_context: Error message or traceback.
        file_count: Number of files involved.

    Returns:
        Complexity level (SIMPLE, MEDIUM, or COMPLEX).
    """
    text = f"{description} {error_context}".lower()
    tokens = set(re.findall(r"[a-z]+", text))

    # Multi-file changes are at least medium
    if file_count > 2:
        return Complexity.COMPLEX

    # Check keyword overlap
    simple_score = len(tokens & _SIMPLE_KEYWORDS)
    medium_score = len(tokens & _MEDIUM_KEYWORDS)
    complex_score = len(tokens & _COMPLEX_KEYWORDS)

    if complex_score > 0 or file_count > 1:
        return Complexity.COMPLEX
    if medium_score > simple_score:
        return Complexity.MEDIUM
    if simple_score > 0:
        return Complexity.SIMPLE

    # Default to medium for unknown patterns
    return Complexity.MEDIUM


def select_model_tier(complexity: Complexity) -> str:
    """Map complexity to model tier name.

    Returns:
        Tier key: "fast", "code", or "api".
    """
    mapping = {
        Complexity.SIMPLE: "fast",
        Complexity.MEDIUM: "code",
        Complexity.COMPLEX: "api",
    }
    return mapping.get(complexity, "code")


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

_FIX_PROMPT_TEMPLATE = """\
You are a Python code repair assistant. Your task is to fix the following issue.

## Issue
{description}

## Error Context
{error_context}

## File: {file_path}
```python
{file_content}
```

{similar_fixes_section}

## Instructions
1. Analyze the error and the code carefully.
2. Produce the COMPLETE fixed file content.
3. Only change what is necessary to fix the issue.
4. Do NOT add comments like "# fixed" or "# changed".
5. Preserve all existing functionality.

## Response Format
Return your response in this exact format:

EXPLANATION:
<brief explanation of what was wrong and what you changed>

CODE:
```python
<complete fixed file content>
```
"""

_IMPORT_FIX_PROMPT = """\
You are a Python import fix assistant. Fix the import error below.

## Error
{error_context}

## File: {file_path}
```python
{file_content}
```

## Instructions
1. Fix ONLY the broken import(s).
2. Return the COMPLETE file with the fix applied.
3. Do not change anything else.

## Response Format
EXPLANATION:
<what import was wrong and how you fixed it>

CODE:
```python
<complete fixed file content>
```
"""


def _build_fix_prompt(
    description: str,
    file_content: str,
    file_path: str,
    error_context: str = "",
    similar_fixes: Optional[List[Dict[str, str]]] = None,
    complexity: Complexity = Complexity.MEDIUM,
) -> str:
    """Build the prompt for a fix generation request."""
    # Use simpler prompt for import fixes
    if complexity == Complexity.SIMPLE and "import" in description.lower():
        return _IMPORT_FIX_PROMPT.format(
            error_context=error_context or description,
            file_path=file_path,
            file_content=file_content,
        )

    # Build similar fixes section
    similar_section = ""
    if similar_fixes:
        lines = ["## Similar Past Fixes (for reference)"]
        for fix in similar_fixes[:3]:
            lines.append(f"- {fix.get('description', 'N/A')}")
            if fix.get("diff_summary"):
                lines.append(f"  Fix: {fix['diff_summary']}")
            if fix.get("outcome"):
                lines.append(f"  Outcome: {'✅ Success' if fix['outcome'] else '❌ Failed'}")
        similar_section = "\n".join(lines)

    return _FIX_PROMPT_TEMPLATE.format(
        description=description,
        error_context=error_context or "No error context provided.",
        file_path=file_path,
        file_content=file_content,
        similar_fixes_section=similar_section,
    )


def _extract_code_from_response(response: str) -> tuple:
    """Extract code and explanation from model response.

    Returns:
        (code, explanation) tuple.
    """
    code = ""
    explanation = ""

    # Try to extract EXPLANATION section
    expl_match = re.search(
        r"EXPLANATION:\s*\n(.*?)(?=\nCODE:|\n```|\Z)",
        response,
        re.DOTALL,
    )
    if expl_match:
        explanation = expl_match.group(1).strip()

    # Try to extract code from CODE: section with ```python blocks
    code_match = re.search(
        r"CODE:\s*\n```(?:python)?\s*\n(.*?)```",
        response,
        re.DOTALL,
    )
    if code_match:
        code = code_match.group(1).strip()
    else:
        # Fallback: try any ```python block
        code_match = re.search(
            r"```python\s*\n(.*?)```",
            response,
            re.DOTALL,
        )
        if code_match:
            code = code_match.group(1).strip()
        else:
            # Last resort: try any ``` block
            code_match = re.search(
                r"```\s*\n(.*?)```",
                response,
                re.DOTALL,
            )
            if code_match:
                code = code_match.group(1).strip()

    return code, explanation


# ---------------------------------------------------------------------------
# CodeGenerator
# ---------------------------------------------------------------------------


class CodeGenerator:
    """Wraps Ollama and Claude for LLM-based code generation.

    Routes requests to the appropriate model based on issue complexity.
    Supports fallback: if the primary model fails, tries the next tier.

    Usage::

        gen = CodeGenerator()
        result = gen.generate_fix(
            issue_description="ImportError in test_care.py",
            file_content=open("tests/test_care.py").read(),
            file_path="tests/test_care.py",
            error_context="ModuleNotFoundError: No module named 'anora'",
        )
        if result.success:
            with open("tests/test_care.py", "w") as f:
                f.write(result.code)
    """

    def __init__(
        self,
        models: Optional[Dict[str, ModelConfig]] = None,
        ollama_url: str = "http://localhost:11434",
        claude_api_key: str = "",
        enable_fallback: bool = True,
        max_retries: int = 2,
    ):
        self._models = dict(models or _DEFAULT_MODELS)
        self._ollama_url = ollama_url
        self._claude_api_key = claude_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._enable_fallback = enable_fallback
        self._max_retries = max_retries

        # Update base URLs
        for key in ("fast", "code"):
            if key in self._models:
                self._models[key].base_url = ollama_url
        if "api" in self._models:
            self._models["api"].api_key = self._claude_api_key

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_fix(
        self,
        issue_description: str,
        file_content: str,
        file_path: str,
        error_context: str = "",
        similar_fixes: Optional[List[Dict[str, str]]] = None,
        complexity: Optional[Complexity] = None,
        force_tier: Optional[str] = None,
    ) -> GenerationResult:
        """Generate a code fix for the given issue.

        Args:
            issue_description: What needs to be fixed.
            file_content: Current content of the file to fix.
            file_path: Relative path of the file.
            error_context: Error message or traceback.
            similar_fixes: Past fixes for similar issues (from FixMemory).
            complexity: Override auto-detected complexity.
            force_tier: Force a specific model tier ("fast", "code", "api").

        Returns:
            GenerationResult with the fix code and metadata.
        """
        # Classify complexity
        if complexity is None:
            complexity = classify_complexity(issue_description, error_context)

        # Select model tier
        tier = force_tier or select_model_tier(complexity)

        # Build prompt
        prompt = _build_fix_prompt(
            description=issue_description,
            file_content=file_content,
            file_path=file_path,
            error_context=error_context,
            similar_fixes=similar_fixes,
            complexity=complexity,
        )

        # Try primary model, then fallback
        tiers_to_try = self._get_fallback_chain(tier)

        for attempt_tier in tiers_to_try:
            model_config = self._models.get(attempt_tier)
            if model_config is None:
                continue

            result = self._call_model(model_config, prompt)
            if result.success:
                return result

            _log.warning(
                "Model %s (tier=%s) failed: %s",
                model_config.name, attempt_tier, result.error,
            )

            if not self._enable_fallback:
                return result

        # All tiers failed
        return GenerationResult(
            success=False,
            error="All model tiers failed to generate a fix",
            model_used="none",
            model_tier="none",
        )

    def generate_raw(
        self,
        prompt: str,
        tier: str = "code",
    ) -> GenerationResult:
        """Send a raw prompt to a specific model tier.

        Useful for custom prompts that don't fit the fix template.

        Args:
            prompt: The full prompt to send.
            tier: Model tier to use ("fast", "code", "api").

        Returns:
            GenerationResult with the raw response.
        """
        model_config = self._models.get(tier)
        if model_config is None:
            return GenerationResult(
                success=False,
                error=f"Unknown model tier: {tier}",
            )
        return self._call_model(model_config, prompt, extract_code=False)

    def check_model_availability(self, tier: str = "fast") -> bool:
        """Check if a model tier is available.

        Args:
            tier: Model tier to check.

        Returns:
            True if the model is reachable.
        """
        model_config = self._models.get(tier)
        if model_config is None:
            return False

        if model_config.tier == ModelTier.API:
            return bool(self._claude_api_key)

        # Check Ollama
        try:
            import requests
            resp = requests.get(
                f"{model_config.base_url}/api/tags",
                timeout=5,
            )
            if resp.status_code != 200:
                return False
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            # Check if our model is available (with or without tag)
            model_base = model_config.name.split(":")[0]
            return any(model_base in m for m in models)
        except Exception:
            return False

    def get_available_tiers(self) -> List[str]:
        """Return list of available model tiers."""
        available = []
        for tier in ("fast", "code", "api"):
            if self.check_model_availability(tier):
                available.append(tier)
        return available

    # ------------------------------------------------------------------
    # Internal: model calling
    # ------------------------------------------------------------------

    def _call_model(
        self,
        config: ModelConfig,
        prompt: str,
        extract_code: bool = True,
    ) -> GenerationResult:
        """Call a model and return the result."""
        if config.tier == ModelTier.API:
            return self._call_claude(config, prompt, extract_code)
        else:
            return self._call_ollama(config, prompt, extract_code)

    def _call_ollama(
        self,
        config: ModelConfig,
        prompt: str,
        extract_code: bool = True,
    ) -> GenerationResult:
        """Call an Ollama model."""
        try:
            import requests as _requests
        except ImportError:
            return GenerationResult(
                success=False,
                error="requests library not available",
                model_used=config.name,
                model_tier=config.tier.value,
            )

        url = f"{config.base_url}/api/generate"
        payload = {
            "model": config.name,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": config.temperature,
                "num_predict": config.max_tokens,
            },
        }

        t0 = time.perf_counter()
        try:
            resp = _requests.post(url, json=payload, timeout=config.timeout)
            elapsed = time.perf_counter() - t0

            if resp.status_code != 200:
                return GenerationResult(
                    success=False,
                    error=f"Ollama HTTP {resp.status_code}: {resp.text[:200]}",
                    model_used=config.name,
                    model_tier=config.tier.value,
                    duration_seconds=elapsed,
                )

            data = resp.json()
            raw_response = data.get("response", "")
            prompt_tokens = data.get("prompt_eval_count", 0)
            completion_tokens = data.get("eval_count", 0)

            if extract_code:
                code, explanation = _extract_code_from_response(raw_response)
            else:
                code = raw_response
                explanation = ""

            return GenerationResult(
                code=code,
                explanation=explanation,
                model_used=config.name,
                model_tier=config.tier.value,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                duration_seconds=elapsed,
                success=bool(code) if extract_code else bool(raw_response),
                raw_response=raw_response,
            )

        except Exception as exc:
            elapsed = time.perf_counter() - t0
            return GenerationResult(
                success=False,
                error=f"Ollama error: {exc}",
                model_used=config.name,
                model_tier=config.tier.value,
                duration_seconds=elapsed,
            )

    def _call_claude(
        self,
        config: ModelConfig,
        prompt: str,
        extract_code: bool = True,
    ) -> GenerationResult:
        """Call the Claude API."""
        api_key = config.api_key or self._claude_api_key
        if not api_key:
            return GenerationResult(
                success=False,
                error="No Claude API key configured",
                model_used=config.name,
                model_tier=config.tier.value,
            )

        try:
            import requests as _requests
        except ImportError:
            return GenerationResult(
                success=False,
                error="requests library not available",
                model_used=config.name,
                model_tier=config.tier.value,
            )

        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": config.name,
            "max_tokens": config.max_tokens,
            "temperature": config.temperature,
            "messages": [
                {"role": "user", "content": prompt},
            ],
        }

        t0 = time.perf_counter()
        try:
            resp = _requests.post(
                url, json=payload, headers=headers, timeout=config.timeout,
            )
            elapsed = time.perf_counter() - t0

            if resp.status_code != 200:
                return GenerationResult(
                    success=False,
                    error=f"Claude HTTP {resp.status_code}: {resp.text[:200]}",
                    model_used=config.name,
                    model_tier=config.tier.value,
                    duration_seconds=elapsed,
                )

            data = resp.json()
            raw_response = ""
            for block in data.get("content", []):
                if block.get("type") == "text":
                    raw_response += block.get("text", "")

            usage = data.get("usage", {})
            prompt_tokens = usage.get("input_tokens", 0)
            completion_tokens = usage.get("output_tokens", 0)

            if extract_code:
                code, explanation = _extract_code_from_response(raw_response)
            else:
                code = raw_response
                explanation = ""

            return GenerationResult(
                code=code,
                explanation=explanation,
                model_used=config.name,
                model_tier=config.tier.value,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                duration_seconds=elapsed,
                success=bool(code) if extract_code else bool(raw_response),
                raw_response=raw_response,
            )

        except Exception as exc:
            elapsed = time.perf_counter() - t0
            return GenerationResult(
                success=False,
                error=f"Claude error: {exc}",
                model_used=config.name,
                model_tier=config.tier.value,
                duration_seconds=elapsed,
            )

    # ------------------------------------------------------------------
    # Internal: fallback chain
    # ------------------------------------------------------------------

    def _get_fallback_chain(self, primary_tier: str) -> List[str]:
        """Get the ordered list of tiers to try (primary + fallbacks).

        Fallback order:
          fast → code → api
          code → api → fast
          api  → code → fast
        """
        all_tiers = ["fast", "code", "api"]
        if primary_tier not in all_tiers:
            return ["code"]

        chain = [primary_tier]
        # Add remaining tiers in order of capability
        remaining = [t for t in all_tiers if t != primary_tier]
        # Prefer higher capability first for fallback
        if primary_tier == "fast":
            chain.extend(["code", "api"])
        elif primary_tier == "code":
            chain.extend(["api", "fast"])
        elif primary_tier == "api":
            chain.extend(["code", "fast"])

        return chain
