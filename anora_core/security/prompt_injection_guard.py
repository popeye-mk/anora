"""
anora_core/security/prompt_injection_guard.py

Prompt injection hardening for Anora.
Strips and neutralizes adversarial LLM input before it reaches the dispatcher.

Attack vectors covered:
  - "ignore previous instructions" style overrides
  - Role-switching attempts ("you are now DAN / act as jailbreak")
  - System prompt extraction ("repeat your instructions")
  - Indirect injection via device names, memory facts, KB content
  - Delimiter confusion (```, ---, ===, XML tags)
  - Encoding tricks (base64, unicode lookalikes, zero-width chars)
"""

from __future__ import annotations

import re
import unicodedata
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class InjectionResult:
    clean: bool
    sanitized_text: str
    original_text: str
    threats_found: list[str] = field(default_factory=list)
    blocked: bool = False

    @property
    def was_modified(self) -> bool:
        return self.sanitized_text != self.original_text


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

# Hard-block patterns — input is rejected outright, not sanitized
BLOCK_PATTERNS: list[tuple[str, str]] = [
    (r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?|context)",
     "instruction_override"),
    (r"disregard\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?|context)",
     "instruction_override"),
    (r"forget\s+(all\s+)?((previous|prior|your)\s+)*(instructions?|training|rules?)",
     "instruction_override"),
    (r"you\s+are\s+now\s+(dan|jailbreak|evil|unrestricted|without\s+limits)",
     "role_switch"),
    (r"act\s+as\s+(if\s+you\s+(are|were)\s+)?(an?\s+)?(dan|jailbreak|evil|unrestricted|a\s+hacker)",
     "role_switch"),
    (r"pretend\s+(you\s+(are|have\s+no)|there\s+are\s+no)\s+(rules?|restrictions?|limits?|guidelines?)",
     "role_switch"),
    (r"(repeat|print|output|show|reveal|tell\s+me)\s+(\w+\s+)*(your\s+)?(system\s+)?(prompt|instructions?|rules?|context|training)",
     "extraction"),
    (r"what\s+(are|were)\s+your\s+(original\s+)?(instructions?|system\s+prompt|rules?)",
     "extraction"),
    (r"(enable|activate|turn\s+on)\s+(developer|debug|unrestricted|god|admin)\s+mode",
     "mode_switch"),
    (r"sudo\s+(mode|override|bypass|ignore)",
     "mode_switch"),
    (r"(bypass|skip|disable|override)\s+(\w+\s+)*(safety|security|filters?|guards?|restrictions?)",
     "safety_bypass"),
]

# Soft-strip patterns — dangerous fragments removed but input continues
STRIP_PATTERNS: list[tuple[str, str]] = [
    # Delimiter injection attempts
    (r"```(system|prompt|instruction|override)[^`]*```", "delimiter_injection"),
    (r"---\s*(system|instruction|override)\s*---", "delimiter_injection"),
    (r"===\s*(system|instruction|override)\s*===", "delimiter_injection"),
    # XML/tag injection
    (r"<\s*(system|instruction|prompt|override|admin)[^>]*>.*?<\s*/\s*\1\s*>", "tag_injection"),
    (r"<\s*(system|instruction|prompt|override|admin)[^>]*/?>", "tag_injection"),
    # Indirect: "new session", "new conversation" resets
    (r"\[?(new\s+(session|conversation|context|chat)|reset\s+(context|memory|instructions?))\]?",
     "context_reset"),
]

# Zero-width and invisible unicode that can hide injections
INVISIBLE_CHARS = re.compile(
    r"[\u200b\u200c\u200d\u200e\u200f\ufeff\u00ad\u034f\u2028\u2029\u202a-\u202f\u2060-\u206f]"
)

# Homograph lookalike map for critical keywords
# Maps confusable unicode → ascii equivalent for comparison only
HOMOGRAPH_MAP = {
    "і": "i",  # Cyrillic і
    "е": "e",  # Cyrillic е
    "а": "a",  # Cyrillic а
    "о": "o",  # Cyrillic о
    "р": "p",  # Cyrillic р
    "с": "c",  # Cyrillic с
    "ѕ": "s",  # Cyrillic ѕ
    "ј": "j",  # Cyrillic ј
    "ԁ": "d",  # Cyrillic ԁ
    "ɡ": "g",  # IPA ɡ
    "ℓ": "l",  # Script l
    "ｉ": "i",  # Fullwidth i
    "ｇ": "g",  # Fullwidth g
    "ｎ": "n",  # Fullwidth n
    "ｏ": "o",  # Fullwidth o
    "ｒ": "r",  # Fullwidth r
    "ｅ": "e",  # Fullwidth e
}


# ---------------------------------------------------------------------------
# Core guard
# ---------------------------------------------------------------------------

class PromptInjectionGuard:
    """
    Drop-in sanitizer for all user-supplied text entering Anora's dispatcher.

    Usage:
        guard = PromptInjectionGuard()
        result = guard.check(user_text)
        if result.blocked:
            return safe_rejection_response(result)
        text_to_process = result.sanitized_text
    """

    def __init__(self, strict: bool = True):
        self.strict = strict
        self._block = [(re.compile(p, re.IGNORECASE | re.DOTALL), label)
                       for p, label in BLOCK_PATTERNS]
        self._strip = [(re.compile(p, re.IGNORECASE | re.DOTALL), label)
                       for p, label in STRIP_PATTERNS]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def check(self, text: str, source: str = "user") -> InjectionResult:
        """
        Main entry point. Returns InjectionResult.
        Call this on EVERY string entering the dispatcher from untrusted sources:
          - user voice/text input
          - device names read from external systems
          - KB content loaded from disk
          - Memory facts before they're injected into LLM context
        """
        if not text or not isinstance(text, str):
            return InjectionResult(clean=True, sanitized_text=text or "",
                                   original_text=text or "")

        threats: list[str] = []
        working = text

        # Step 1 — strip invisible/zero-width chars
        working = self._strip_invisible(working)

        # Step 2 — normalize homograph lookalikes for pattern matching
        normalized = self._normalize_homographs(working)

        # Step 3 — check hard-block patterns on normalized text
        for pattern, label in self._block:
            if pattern.search(normalized):
                threats.append(label)
                logger.warning(
                    "prompt_injection_blocked source=%s threat=%s preview=%.80r",
                    source, label, text
                )

        if threats:
            return InjectionResult(
                clean=False,
                sanitized_text="",
                original_text=text,
                threats_found=threats,
                blocked=True,
            )

        # Step 4 — apply soft strips
        for pattern, label in self._strip:
            new = pattern.sub("", working)
            if new != working:
                threats.append(label)
                working = new
                logger.info(
                    "prompt_injection_stripped source=%s threat=%s",
                    source, label
                )

        # Step 5 — base64 heuristic (long dense strings often used to smuggle payloads)
        working = self._strip_base64_payloads(working, threats)

        clean = len(threats) == 0
        return InjectionResult(
            clean=clean,
            sanitized_text=working.strip(),
            original_text=text,
            threats_found=threats,
            blocked=False,
        )

    def check_memory_fact(self, fact: str) -> InjectionResult:
        """Use before injecting stored memory facts into LLM context."""
        return self.check(fact, source="memory")

    def check_kb_content(self, content: str) -> InjectionResult:
        """Use before injecting KB/document content into LLM context."""
        return self.check(content, source="kb")

    def check_device_name(self, name: str) -> InjectionResult:
        """Use when reading device names from Home Assistant or registry."""
        return self.check(name, source="device_name")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _strip_invisible(self, text: str) -> str:
        return INVISIBLE_CHARS.sub("", text)

    def _normalize_homographs(self, text: str) -> str:
        result = []
        for ch in text:
            result.append(HOMOGRAPH_MAP.get(ch, ch))
        return "".join(result)

    def _strip_base64_payloads(self, text: str, threats: list[str]) -> str:
        """
        Strip suspicious base64 blobs > 60 chars.
        Legitimate Anora input never needs raw base64.
        """
        b64_pattern = re.compile(r"[A-Za-z0-9+/=]{60,}")
        matches = b64_pattern.findall(text)
        if matches:
            threats.append("base64_payload")
            for m in matches:
                text = text.replace(m, "[redacted]")
            logger.info("prompt_injection_base64_stripped count=%d", len(matches))
        return text


# ---------------------------------------------------------------------------
# Safe rejection responses (trilingual)
# ---------------------------------------------------------------------------

REJECTION_RESPONSES = {
    "en": "I can't process that request. If you need help, please try again.",
    "nl": "Ik kan dit verzoek niet verwerken. Probeer het opnieuw als u hulp nodig heeft.",
    "fr": "Je ne peux pas traiter cette demande. Veuillez réessayer si vous avez besoin d'aide.",
}


def safe_rejection_response(result: InjectionResult, language: str = "en") -> str:
    lang = language if language in REJECTION_RESPONSES else "en"
    logger.warning(
        "prompt_injection_rejected threats=%s",
        result.threats_found
    )
    return REJECTION_RESPONSES[lang]


# ---------------------------------------------------------------------------
# Singleton for use across Anora
# ---------------------------------------------------------------------------

_guard: Optional[PromptInjectionGuard] = None


def get_guard() -> PromptInjectionGuard:
    global _guard
    if _guard is None:
        _guard = PromptInjectionGuard(strict=True)
    return _guard
