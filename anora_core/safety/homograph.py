"""Homograph / IDN attack detection — catch look-alike domain names.

Detects mixed-script attacks where Cyrillic or other confusable characters
are substituted for Latin characters to create phishing domains:

* ``kbc.bе`` (Cyrillic е) vs ``kbc.be`` (Latin e)
* ``belfіus.be`` (Cyrillic і) vs ``belfius.be`` (Latin i)
* ``іtsme.be`` vs ``itsme.be``

Belgian bank focus: KBC, Belfius, ING, BNP Paribas Fortis, Argenta,
Crelan, Keytrade, itsme, FOD/SPF.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class HomographResult:
    """Result of a homograph check on a domain."""
    is_homograph: bool
    domain: str
    real_domain: Optional[str] = None
    confusable_chars: List[Dict[str, str]] = field(default_factory=list)
    warning: str = ""


# ---------------------------------------------------------------------------
# Confusable character map (Latin ↔ Cyrillic + Greek + other)
# ---------------------------------------------------------------------------

# Map of confusable characters → their Latin look-alike
_CONFUSABLES: Dict[str, str] = {
    # Cyrillic → Latin
    "\u0430": "a",  # а → a
    "\u0435": "e",  # е → e
    "\u0456": "i",  # і → i (Ukrainian i)
    "\u043e": "o",  # о → o
    "\u0440": "p",  # р → p
    "\u0441": "c",  # с → c
    "\u0443": "y",  # у → y
    "\u0445": "x",  # х → x
    "\u043a": "k",  # к → k (some fonts)
    "\u043d": "h",  # н → h (some fonts)
    "\u0442": "t",  # т → t (some fonts)
    "\u0432": "b",  # в → b (some fonts, stretch)
    "\u043c": "m",  # м → m (some fonts)
    "\u0410": "A",  # А → A
    "\u0412": "B",  # В → B
    "\u0415": "E",  # Е → E
    "\u041a": "K",  # К → K
    "\u041c": "M",  # М → M
    "\u041d": "H",  # Н → H
    "\u041e": "O",  # О → O
    "\u0420": "P",  # Р → P
    "\u0421": "C",  # С → C
    "\u0422": "T",  # Т → T
    "\u0425": "X",  # Х → X
    # Greek → Latin
    "\u03bf": "o",  # ο → o
    "\u03b1": "a",  # α → a (some fonts)
    "\u03c1": "p",  # ρ → p
    # Other
    "\u0131": "i",  # ı (Turkish dotless i)
    "\u2010": "-",  # ‐ (hyphen)
    "\u2011": "-",  # ‑ (non-breaking hyphen)
    "\u2012": "-",  # ‒ (figure dash)
    "\u2013": "-",  # – (en dash)
    "\u2014": "-",  # — (em dash)
    "\u2212": "-",  # − (minus sign)
    "\uff0d": "-",  # － (fullwidth hyphen-minus)
}

# ---------------------------------------------------------------------------
# Belgian bank / institution domains to protect
# ---------------------------------------------------------------------------

_BELGIAN_DOMAINS: Dict[str, str] = {
    "kbc": "kbc.be",
    "belfius": "belfius.be",
    "ing": "ing.be",
    "bnpparibasfortis": "bnpparibasfortis.be",
    "argenta": "argenta.be",
    "crelan": "crelan.be",
    "keytrade": "keytradebank.be",
    "itsme": "itsme.be",
    "fod": "belgium.be",
    "spf": "belgium.be",
    "politie": "politie.be",
    "police": "police.be",
    "myminfin": "myminfin.be",
    "taxonweb": "taxonweb.be",
    "safeonweb": "safeonweb.be",
}


# ---------------------------------------------------------------------------
# Core detection
# ---------------------------------------------------------------------------

def _extract_domain(text: str) -> str:
    """Extract domain from a URL or return text as-is if it's already a domain."""
    text = text.strip()
    if "://" in text:
        parsed = urlparse(text)
        return parsed.hostname or text
    # Remove path if present
    return text.split("/")[0].lower()


def _has_mixed_scripts(text: str) -> bool:
    """Return True if text contains characters from multiple Unicode scripts."""
    scripts: Set[str] = set()
    for ch in text:
        if ch in ".-0123456789":
            continue  # Skip punctuation and digits
        cat = unicodedata.category(ch)
        if cat.startswith("L"):  # Letter
            try:
                script = unicodedata.name(ch).split()[0]
            except ValueError:
                script = "UNKNOWN"
            scripts.add(script)
    return len(scripts) > 1


def _find_confusable_chars(text: str) -> List[Dict[str, str]]:
    """Find all confusable characters in text and their Latin equivalents."""
    found = []
    for i, ch in enumerate(text):
        if ch in _CONFUSABLES:
            found.append({
                "position": str(i),
                "char": ch,
                "unicode_name": unicodedata.name(ch, "UNKNOWN"),
                "looks_like": _CONFUSABLES[ch],
            })
    return found


def _normalize_to_latin(text: str) -> str:
    """Replace all confusable characters with their Latin equivalents."""
    result = []
    for ch in text:
        if ch in _CONFUSABLES:
            result.append(_CONFUSABLES[ch])
        else:
            result.append(ch)
    return "".join(result)


def _match_belgian_domain(normalized: str) -> Optional[str]:
    """Check if the normalized domain matches a known Belgian institution."""
    # Remove TLD for matching
    parts = normalized.split(".")
    base = parts[0] if parts else normalized

    for key, real_domain in _BELGIAN_DOMAINS.items():
        if key in base:
            return real_domain
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def detect_homograph(domain_or_url: str) -> HomographResult:
    """Check a domain or URL for homograph / IDN attacks.

    Parameters
    ----------
    domain_or_url : str
        A domain name (e.g. ``"kbc.bе"``) or full URL.

    Returns
    -------
    HomographResult
        Contains ``is_homograph``, ``real_domain``, ``confusable_chars``,
        and a human-readable ``warning``.
    """
    domain = _extract_domain(domain_or_url)

    # Check for punycode (xn--) — decode first
    if domain.startswith("xn--") or ".xn--" in domain:
        try:
            domain = domain.encode("ascii").decode("idna")
        except (UnicodeError, UnicodeDecodeError):
            pass  # Keep as-is if decoding fails

    # Find confusable characters
    confusables = _find_confusable_chars(domain)

    if not confusables:
        return HomographResult(
            is_homograph=False,
            domain=domain,
        )

    # Has confusable chars — check if it's mixed script
    is_mixed = _has_mixed_scripts(domain)

    # Normalize to Latin and check against known domains
    normalized = _normalize_to_latin(domain)
    real_domain = _match_belgian_domain(normalized)

    if confusables and (is_mixed or real_domain):
        warning_parts = []
        if real_domain:
            warning_parts.append(
                f"That domain uses look-alike characters. "
                f"The real website is {real_domain}."
            )
        else:
            warning_parts.append(
                "That domain contains characters from multiple scripts "
                "(e.g. Cyrillic mixed with Latin). This is a common phishing technique."
            )

        char_desc = ", ".join(
            f"'{c['char']}' (U+{ord(c['char']):04X} {c['unicode_name']}) looks like '{c['looks_like']}'"
            for c in confusables[:3]  # Limit to 3 for readability
        )
        warning_parts.append(f"Confusable characters: {char_desc}")

        return HomographResult(
            is_homograph=True,
            domain=domain,
            real_domain=real_domain,
            confusable_chars=confusables,
            warning="\n".join(warning_parts),
        )

    # Has confusable chars but not mixed script and no known domain match
    # Still flag it as suspicious
    return HomographResult(
        is_homograph=True,
        domain=domain,
        confusable_chars=confusables,
        warning=(
            f"Domain '{domain}' contains non-Latin characters that look like "
            f"Latin letters. This may be a phishing attempt."
        ),
    )


def check_domain_safety(domain_or_url: str) -> HomographResult:
    """Convenience alias for :func:`detect_homograph`."""
    return detect_homograph(domain_or_url)
