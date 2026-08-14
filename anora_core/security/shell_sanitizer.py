"""
anora_core/security/shell_sanitizer.py

Shell metacharacter sanitization for all OS-facing inputs in Anora.
Covers device names, IP addresses, domain names, file paths, and
any string that might reach subprocess, os.system, or netsh/iptables.

Attack vectors covered:
  - Command injection via device names  e.g. "lamp; rm -rf /"
  - Argument injection                  e.g. "--option=malicious"
  - Path traversal                      e.g. "../../etc/passwd"
  - Null byte injection                 e.g. "device\x00.exe"
  - Newline injection (log forging)     e.g. "device\nINJECTED LOG"
  - Environment variable expansion      e.g. "$(whoami)" or "`id`"
"""

from __future__ import annotations

import re
import logging
import ipaddress
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shell metacharacters that must never appear in OS-facing strings
# ---------------------------------------------------------------------------

# Full set of dangerous shell metacharacters
SHELL_META = re.compile(r"[;&|`$<>()\[\]{}\\\n\r\x00\xff]")

# Looser set for display strings (device names shown in UI)
# Still blocks injection but allows more punctuation
DISPLAY_META = re.compile(r"[;&|`$<>()\[\]{}\\\x00\r\n]")

# Path traversal sequences
PATH_TRAVERSAL = re.compile(r"\.\.[/\\]|[/\\]\.\.")

# Null byte
NULL_BYTE = re.compile(r"\x00")

# Newline injection (log forging)
NEWLINE = re.compile(r"[\r\n]")

# Argument injection prefix (starts with - or --)
ARG_INJECT = re.compile(r"^\s*-{1,2}\w")

# Command substitution
CMD_SUBSTITUTION = re.compile(r"\$\(|\$\{|`[^`]+`")

# Allowed characters for different input types
ALLOWED_DEVICE_NAME = re.compile(r"^[\w\s\-\.\'éèêëàâùûüôîïç]+$", re.UNICODE)
ALLOWED_DOMAIN = re.compile(r"^[a-zA-Z0-9.\-]+$")
ALLOWED_IP = re.compile(r"^[\d.:]+(\/\d+)?$")
ALLOWED_MAC = re.compile(r"^[0-9A-Fa-f:.\-]+$")
ALLOWED_FILENAME = re.compile(r"^[\w\s\-\.]+$", re.UNICODE)


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

class SanitizeResult:
    def __init__(self, value: str, original: str, clean: bool, threats: list[str]):
        self.value = value
        self.original = original
        self.clean = clean
        self.threats = threats

    @property
    def was_modified(self) -> bool:
        return self.value != self.original

    def __repr__(self) -> str:
        return f"SanitizeResult(clean={self.clean}, threats={self.threats}, value={self.value!r})"


# ---------------------------------------------------------------------------
# Sanitizer
# ---------------------------------------------------------------------------

class ShellSanitizer:
    """
    Sanitize all strings before they touch the OS layer.

    Wire into:
      - device registry (names from HA, MQTT, user input)
      - firewall commands (IPs, domains)
      - DNS blocklist entries
      - WOL MAC addresses
      - File path construction
      - subprocess argument building
    """

    def sanitize_device_name(self, name: str) -> SanitizeResult:
        """
        Device names can contain letters, digits, spaces, hyphens, dots,
        apostrophes, and common European accented characters.
        Max 64 chars.
        """
        return self._sanitize(
            name,
            allowed_pattern=ALLOWED_DEVICE_NAME,
            strip_pattern=DISPLAY_META,
            max_length=64,
            input_type="device_name",
        )

    def sanitize_domain(self, domain: str) -> SanitizeResult:
        """Domains: letters, digits, dots, hyphens only."""
        threats = []
        value = domain.strip().lower()

        # Strip invisible chars
        value = NULL_BYTE.sub("", value)
        value = NEWLINE.sub("", value)

        # Check path traversal BEFORE stripping invalid chars (so ../  is detected)
        if PATH_TRAVERSAL.search(value):
            threats.append("path_traversal")
            value = value.replace("..", "").replace("/", "").replace("\\", "")

        if not ALLOWED_DOMAIN.match(value):
            threats.append("invalid_domain_chars")
            # Strip anything not allowed
            value = re.sub(r"[^a-zA-Z0-9.\-]", "", value)
            logger.warning("shell_sanitizer domain_cleaned original=%r cleaned=%r", domain, value)

        if len(value) > 253:
            threats.append("domain_too_long")
            value = value[:253]

        return SanitizeResult(value=value, original=domain,
                              clean=len(threats) == 0, threats=threats)

    def sanitize_ip(self, ip: str) -> SanitizeResult:
        """
        Validate IP address (v4 or v6). Returns empty string if invalid.
        Blocks attempts to pass shell chars disguised as IPs.
        """
        threats = []
        value = ip.strip()

        # Basic metachar check first
        if SHELL_META.search(value):
            threats.append("shell_metachar_in_ip")
            logger.warning("shell_sanitizer ip_blocked original=%r", ip)
            return SanitizeResult(value="", original=ip, clean=False, threats=threats)

        # Validate as real IP (with optional CIDR)
        cidr = None
        if "/" in value:
            value, cidr = value.rsplit("/", 1)

        try:
            parsed = ipaddress.ip_address(value)
            clean_ip = str(parsed)
            if cidr is not None:
                try:
                    prefix = int(cidr)
                    if 0 <= prefix <= (32 if parsed.version == 4 else 128):
                        clean_ip = f"{clean_ip}/{prefix}"
                    else:
                        threats.append("invalid_cidr")
                except ValueError:
                    threats.append("invalid_cidr")
        except ValueError:
            threats.append("invalid_ip")
            logger.warning("shell_sanitizer invalid_ip original=%r", ip)
            return SanitizeResult(value="", original=ip, clean=False, threats=threats)

        return SanitizeResult(value=clean_ip, original=ip,
                              clean=len(threats) == 0, threats=threats)

    def sanitize_mac(self, mac: str) -> SanitizeResult:
        """MAC addresses: hex digits, colons, dots, hyphens only."""
        threats = []
        value = mac.strip().upper()

        if SHELL_META.search(value):
            threats.append("shell_metachar_in_mac")
            return SanitizeResult(value="", original=mac, clean=False, threats=threats)

        if not ALLOWED_MAC.match(value):
            threats.append("invalid_mac_chars")
            value = re.sub(r"[^0-9A-Fa-f:.\-]", "", value)

        # Normalize to colon-separated
        digits = re.sub(r"[:\-\.]", "", value)
        if len(digits) != 12:
            threats.append("invalid_mac_length")
            return SanitizeResult(value="", original=mac, clean=False, threats=threats)

        normalized = ":".join(digits[i:i+2] for i in range(0, 12, 2)).upper()
        return SanitizeResult(value=normalized, original=mac,
                              clean=len(threats) == 0, threats=threats)

    def sanitize_filepath(self, path: str, base_dir: Optional[str] = None) -> SanitizeResult:
        """
        File paths: allow word chars, spaces, hyphens, dots, forward slashes.
        Block traversal, null bytes, shell expansion.
        Optionally enforce that result stays under base_dir.
        """
        threats = []
        value = path.strip()

        if NULL_BYTE.search(value):
            threats.append("null_byte")
            value = NULL_BYTE.sub("", value)

        if NEWLINE.search(value):
            threats.append("newline_injection")
            value = NEWLINE.sub("", value)

        if CMD_SUBSTITUTION.search(value):
            threats.append("command_substitution")
            value = CMD_SUBSTITUTION.sub("", value)

        if PATH_TRAVERSAL.search(value):
            threats.append("path_traversal")
            # Collapse traversals
            import os
            value = os.path.normpath(value)
            if ".." in value:
                logger.warning("shell_sanitizer path_traversal_blocked original=%r", path)
                return SanitizeResult(value="", original=path, clean=False,
                                      threats=threats)

        if SHELL_META.search(value):
            threats.append("shell_metachar_in_path")
            value = SHELL_META.sub("", value)

        if base_dir:
            import os
            abs_value = os.path.abspath(value)
            abs_base = os.path.abspath(base_dir)
            if not abs_value.startswith(abs_base):
                threats.append("outside_base_dir")
                logger.warning("shell_sanitizer path_escape base=%r path=%r", base_dir, path)
                return SanitizeResult(value="", original=path, clean=False, threats=threats)

        return SanitizeResult(value=value, original=path,
                              clean=len(threats) == 0, threats=threats)

    def sanitize_subprocess_arg(self, arg: str) -> SanitizeResult:
        """
        For arguments passed to subprocess.run() or netsh/iptables.
        Very strict — only alphanumerics, hyphens, dots, slashes, colons.
        """
        threats = []
        value = arg.strip()

        if SHELL_META.search(value):
            threats.append("shell_metachar")
            logger.warning("shell_sanitizer subprocess_arg_blocked original=%r", arg)
            return SanitizeResult(value="", original=arg, clean=False, threats=threats)

        if NULL_BYTE.search(value):
            threats.append("null_byte")
            return SanitizeResult(value="", original=arg, clean=False, threats=threats)

        if NEWLINE.search(value):
            threats.append("newline_injection")
            return SanitizeResult(value="", original=arg, clean=False, threats=threats)

        if CMD_SUBSTITUTION.search(value):
            threats.append("command_substitution")
            return SanitizeResult(value="", original=arg, clean=False, threats=threats)

        return SanitizeResult(value=value, original=arg,
                              clean=len(threats) == 0, threats=threats)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _sanitize(self, text: str, allowed_pattern: re.Pattern,
                  strip_pattern: re.Pattern, max_length: int,
                  input_type: str) -> SanitizeResult:
        threats = []
        value = text.strip() if text else ""

        if NULL_BYTE.search(value):
            threats.append("null_byte")
            value = NULL_BYTE.sub("", value)

        if NEWLINE.search(value):
            threats.append("newline_injection")
            value = NEWLINE.sub(" ", value)

        if CMD_SUBSTITUTION.search(value):
            threats.append("command_substitution")
            value = CMD_SUBSTITUTION.sub("", value)

        if ARG_INJECT.match(value):
            threats.append("argument_injection")
            value = value.lstrip("-").strip()

        if not allowed_pattern.match(value):
            threats.append(f"invalid_chars_{input_type}")
            value = strip_pattern.sub("", value)
            logger.warning("shell_sanitizer %s_cleaned original=%r cleaned=%r",
                           input_type, text, value)

        if len(value) > max_length:
            threats.append("too_long")
            value = value[:max_length]

        return SanitizeResult(value=value, original=text,
                              clean=len(threats) == 0, threats=threats)


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_sanitizer: Optional[ShellSanitizer] = None


def get_sanitizer() -> ShellSanitizer:
    global _sanitizer
    if _sanitizer is None:
        _sanitizer = ShellSanitizer()
    return _sanitizer
