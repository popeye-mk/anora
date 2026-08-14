"""Proactive input scanner — scan every user input for scam indicators.

Combines multiple detection engines into a single entry point that the
dispatcher calls on every utterance:

1. URL extraction + homograph check + blocklist check
2. Financial discussion detection (gift cards, crypto, IBAN)
3. Authority impersonation detection (fake police, bank, FOD/SPF)
4. Urgency/pressure escalation tracking (per session)

All checks are local regex/pattern — <5ms total, no network calls.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from anora_core.safety.homograph import detect_homograph, HomographResult

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class ScanResult:
    """Result of scanning user input for threats."""
    has_threat: bool = False
    risk_level: str = "none"  # none, low, medium, high
    threats: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    should_intercept: bool = False  # True = block normal routing


# ---------------------------------------------------------------------------
# URL extraction
# ---------------------------------------------------------------------------

_URL_RE = re.compile(
    r"https?://[^\s<>\"']+|"
    r"www\.[^\s<>\"']+|"
    r"[\w.-]+\.(?:com|net|org|be|nl|fr|eu|xyz|info|biz|io|co|uk|de|ru|cn|top|site|online|click|link|zip|mov)\b[/\w.?=&%-]*",
    re.IGNORECASE,
)


def extract_urls(text: str) -> List[str]:
    """Extract all URLs from text."""
    return _URL_RE.findall(text)


# ---------------------------------------------------------------------------
# E++1.1 — Proactive URL scanning
# ---------------------------------------------------------------------------

def scan_urls(text: str, blocklist_check: Optional[Callable[[str], bool]] = None) -> List[Dict[str, Any]]:
    """Scan text for suspicious URLs.

    Parameters
    ----------
    text : str
        User input text.
    blocklist_check : callable, optional
        ``blocklist_check(domain) → bool`` — returns True if domain is blocked.

    Returns
    -------
    list of dict
        Each dict: ``{"url", "domain", "reason", "risk_level", "homograph": HomographResult|None}``
    """
    urls = extract_urls(text)
    results = []

    for url in urls:
        # Extract domain
        if "://" not in url and not url.startswith("www."):
            url_full = "http://" + url
        else:
            url_full = url if "://" in url else "http://" + url

        try:
            parsed = urlparse(url_full)
            domain = parsed.hostname or url
        except Exception:
            domain = url

        threat: Dict[str, Any] = {
            "url": url,
            "domain": domain,
            "reason": None,
            "risk_level": "none",
            "homograph": None,
        }

        # Check homograph
        hg = detect_homograph(domain)
        if hg.is_homograph:
            threat["reason"] = "homograph_attack"
            threat["risk_level"] = "high"
            threat["homograph"] = hg

        # Check blocklist
        if blocklist_check and domain:
            try:
                if blocklist_check(domain):
                    threat["reason"] = threat.get("reason") or "blocklisted"
                    threat["risk_level"] = "high"
            except Exception:
                pass

        if threat["reason"]:
            results.append(threat)

    return results


# ---------------------------------------------------------------------------
# E++2.2 — Financial discussion detection
# ---------------------------------------------------------------------------

@dataclass
class FinancialFlag:
    """Result of financial discussion detection."""
    is_financial: bool = False
    risk_level: str = "none"  # none, low, medium, high
    indicators: List[str] = field(default_factory=list)
    warning: str = ""


# High-risk payment methods (common in scams)
_HIGH_RISK_PAYMENT_RE = re.compile(
    r"\b("
    # English
    r"gift\s*card|itunes\s*card|google\s*play\s*card|amazon\s*card|"
    r"steam\s*card|crypto|bitcoin|btc|ethereum|eth|"
    r"western\s*union|moneygram|wire\s*transfer|"
    # Dutch
    r"cadeaubon|cadeaukaart|geschenkbon|"
    r"crypto|bitcoin|"
    # French
    r"carte\s*cadeau|bon\s*cadeau|"
    r"crypto|bitcoin"
    r")\b",
    re.IGNORECASE,
)

# Medium-risk: large amounts mentioned
_AMOUNT_RE = re.compile(
    r"€\s*(\d[\d.,]*)|"
    r"(\d[\d.,]*)\s*(?:euro|eur|€)|"
    r"(\d[\d.,]*)\s*(?:dollar|usd|\$)",
    re.IGNORECASE,
)

# Low-risk: normal banking words
_BANKING_RE = re.compile(
    r"\b("
    # English
    r"transfer|payment|bank\s*account|iban|bic|swift|"
    r"send\s*money|wire\s*money|pay|"
    # Dutch
    r"overschrijving|betaling|rekeningnummer|"
    r"geld\s*sturen|betalen|bancontact|"
    # French
    r"virement|paiement|numéro\s*de\s*compte|numero\s*de\s*compte|"
    r"envoyer\s*argent|payer"
    r")\b",
    re.IGNORECASE,
)


def detect_financial_discussion(text: str) -> FinancialFlag:
    """Detect when user discusses sending money or financial actions.

    Returns
    -------
    FinancialFlag
        With ``risk_level`` of ``"high"`` for gift cards/crypto,
        ``"medium"`` for large amounts, ``"low"`` for normal banking.
    """
    indicators = []

    # Check high-risk payment methods
    high_matches = _HIGH_RISK_PAYMENT_RE.findall(text)
    if high_matches:
        indicators.extend([f"high_risk_payment: {m}" for m in high_matches])

    # Check amounts
    amounts = _AMOUNT_RE.findall(text)
    parsed_amounts = []
    for groups in amounts:
        for g in groups:
            if g:
                try:
                    val = float(g.replace(",", ".").replace(" ", ""))
                    parsed_amounts.append(val)
                except ValueError:
                    pass

    large_amount = any(a >= 500 for a in parsed_amounts)
    if large_amount:
        indicators.append(f"large_amount: €{max(parsed_amounts):.0f}")

    # Check normal banking words
    banking_matches = _BANKING_RE.findall(text)
    if banking_matches:
        indicators.extend([f"banking_term: {m}" for m in banking_matches])

    if not indicators:
        return FinancialFlag()

    # Determine risk level
    if high_matches:
        risk = "high"
        warning = (
            "⚠️ Paying with gift cards or cryptocurrency is a common "
            "scam technique. Legitimate businesses never ask for this."
        )
    elif large_amount:
        risk = "medium"
        warning = (
            f"⚠️ A large financial amount was mentioned (€{max(parsed_amounts):.0f}). "
            "Take a moment to verify this is legitimate before proceeding."
        )
    else:
        risk = "low"
        warning = ""

    return FinancialFlag(
        is_financial=True,
        risk_level=risk,
        indicators=indicators,
        warning=warning,
    )


# ---------------------------------------------------------------------------
# E++3.2 — Authority impersonation detection
# ---------------------------------------------------------------------------

@dataclass
class AuthorityScamResult:
    """Result of authority impersonation detection."""
    is_impersonation: bool = False
    authority_claimed: str = ""
    risk_level: str = "none"
    warning: str = ""
    official_number: str = ""


# Authority claims (Belgian focus)
_AUTHORITY_CLAIMS_RE = re.compile(
    r"\b("
    # English
    r"this\s*is\s*(?:the\s*)?(?:police|bank|government|tax\s*office|"
    r"microsoft\s*support|apple\s*support|itsme\s*support|"
    r"energy\s*company|internet\s*provider)|"
    r"(?:police|bank|government)\s*(?:officer|agent|employee|representative)|"
    # Dutch
    r"dit\s*is\s*(?:de\s*)?(?:politie|bank|overheid|belastingdienst|"
    r"microsoft|apple|itsme|energieleverancier)|"
    r"(?:politie|bank)\s*(?:agent|medewerker)|"
    # French
    r"(?:c'est|ici)\s*(?:la\s*)?(?:police|banque|gouvernement|"
    r"administration\s*fiscale|support\s*microsoft|support\s*itsme)|"
    r"(?:agent|employé)\s*(?:de\s*)?(?:police|banque)"
    r")\b",
    re.IGNORECASE,
)

# Urgency + action demands (combined with authority = scam)
_URGENCY_ACTION_RE = re.compile(
    r"\b("
    # English
    r"account\s*(?:blocked|suspended|compromised|frozen)|"
    r"verify\s*(?:your\s*)?identity|confirm\s*(?:your\s*)?code|"
    r"(?:fine|arrest|warrant|legal\s*action)|"
    r"click\s*(?:here|this\s*link)|"
    r"share\s*(?:your\s*)?(?:pin|password|code)|"
    r"pay\s*(?:immediately|now|urgently)|"
    # Dutch
    r"account\s*(?:geblokkeerd|opgeschort|gehackt)|"
    r"verifieer\s*(?:uw\s*)?identiteit|bevestig\s*(?:uw\s*)?code|"
    r"(?:boete|arrestatie|dagvaarding)|"
    r"klik\s*(?:hier|op\s*deze\s*link)|"
    r"deel\s*(?:uw\s*)?(?:pin|wachtwoord|code)|"
    r"betaal\s*(?:onmiddellijk|nu|dringend)|"
    # French
    r"compte\s*(?:bloqué|suspendu|compromis)|"
    r"vérifiez?\s*(?:votre\s*)?identité|confirmez?\s*(?:votre\s*)?code|"
    r"(?:amende|arrestation|mandat)|"
    r"cliquez?\s*(?:ici|sur\s*ce\s*lien)|"
    r"partagez?\s*(?:votre\s*)?(?:pin|mot\s*de\s*passe|code)|"
    r"payez?\s*(?:immédiatement|maintenant|urgemment)"
    r")\b",
    re.IGNORECASE,
)

# Official Belgian numbers
_OFFICIAL_NUMBERS = {
    "police": "101",
    "politie": "101",
    "bank": "Check the number on your bank card",
    "banque": "Vérifiez le numéro sur votre carte bancaire",
    "itsme": "02 788 55 88",
    "fod": "02 572 57 57",
    "spf": "02 572 57 57",
    "government": "1700 (Flemish) / 1718 (Walloon)",
}


def detect_authority_impersonation(text: str) -> AuthorityScamResult:
    """Detect authority impersonation combined with urgency demands.

    Only triggers when BOTH an authority claim AND an urgency/action
    demand are present — reduces false positives on normal mentions
    of police or banks.

    Returns
    -------
    AuthorityScamResult
    """
    authority_match = _AUTHORITY_CLAIMS_RE.search(text)
    urgency_match = _URGENCY_ACTION_RE.search(text)

    if not authority_match:
        return AuthorityScamResult()

    if not urgency_match:
        # Authority mentioned but no urgency — not a scam pattern
        return AuthorityScamResult()

    # Both present — likely impersonation
    authority = authority_match.group(0).strip()

    # Find official number
    official = ""
    for key, number in _OFFICIAL_NUMBERS.items():
        if key in authority.lower():
            official = number
            break

    warning = (
        f"⚠️ Real {authority} will NEVER ask you to click a link, "
        f"share your PIN, or transfer money by phone. "
        f"Hang up and call the official number yourself."
    )
    if official:
        warning += f"\nOfficial number: {official}"

    return AuthorityScamResult(
        is_impersonation=True,
        authority_claimed=authority,
        risk_level="high",
        warning=warning,
        official_number=official,
    )


# ---------------------------------------------------------------------------
# E++3.3 — Urgency/pressure escalation tracker
# ---------------------------------------------------------------------------

@dataclass
class UrgencyLevel:
    """Current urgency escalation level for a session."""
    level: int = 0  # 0=normal, 1=noted, 2=warning, 3=guardian alert
    phrase_count: int = 0
    has_financial: bool = False
    warning: str = ""


_URGENCY_PHRASES_RE = re.compile(
    r"\b("
    # English
    r"do\s*it\s*now|hurry|last\s*chance|final\s*warning|"
    r"your\s*account\s*will\s*be\s*closed|"
    r"police\s*will\s*come|don'?t\s*tell\s*anyone|"
    r"this\s*is\s*confidential|act\s*(?:now|immediately|fast)|"
    r"time\s*is\s*running\s*out|limited\s*time|"
    r"don'?t\s*hang\s*up|stay\s*on\s*the\s*(?:line|phone)|"
    # Dutch
    r"doe\s*het\s*nu|haast\s*je|laatste\s*kans|"
    r"uw\s*account\s*wordt?\s*gesloten|"
    r"politie\s*komt|vertel\s*(?:het\s*)?niemand|"
    r"dit\s*is\s*vertrouwelijk|handel\s*(?:nu|onmiddellijk)|"
    # French
    r"faites-le\s*maintenant|dépêchez-vous|dernière\s*chance|"
    r"votre\s*compte\s*sera\s*fermé|"
    r"la\s*police\s*viendra|ne\s*dites?\s*(?:rien\s*à\s*)?personne|"
    r"c'?est\s*confidentiel|agissez?\s*(?:maintenant|immédiatement)"
    r")\b",
    re.IGNORECASE,
)

# Session-based urgency tracking
_session_urgency: Dict[str, List[datetime]] = {}


def track_urgency_escalation(
    text: str,
    session_id: str,
    has_financial: bool = False,
) -> UrgencyLevel:
    """Track urgency phrase accumulation across a conversation session.

    Parameters
    ----------
    text : str
        Current user input.
    session_id : str
        Session identifier for grouping.
    has_financial : bool
        Whether financial discussion was also detected.

    Returns
    -------
    UrgencyLevel
        Current escalation level (0-3).
    """
    matches = _URGENCY_PHRASES_RE.findall(text)
    now = datetime.now(timezone.utc)

    if session_id not in _session_urgency:
        _session_urgency[session_id] = []

    # Add new matches
    for _ in matches:
        _session_urgency[session_id].append(now)

    # Count phrases in last 10 minutes
    cutoff = now.timestamp() - 600  # 10 minutes
    recent = [t for t in _session_urgency[session_id] if t.timestamp() > cutoff]
    _session_urgency[session_id] = recent  # Clean old entries

    count = len(recent)

    if count >= 5 or (count >= 3 and has_financial):
        return UrgencyLevel(
            level=3,
            phrase_count=count,
            has_financial=has_financial,
            warning=(
                "⚠️ This conversation shows signs of high-pressure manipulation. "
                "Legitimate organizations never pressure you to act immediately. "
                "Take a moment to think, and consider calling someone you trust."
            ),
        )
    elif count >= 3:
        return UrgencyLevel(
            level=2,
            phrase_count=count,
            has_financial=has_financial,
            warning=(
                "I notice increasing urgency in this conversation. "
                "Remember: legitimate requests don't require immediate action."
            ),
        )
    elif count >= 1:
        return UrgencyLevel(level=1, phrase_count=count, has_financial=has_financial)
    else:
        return UrgencyLevel(level=0, phrase_count=0, has_financial=has_financial)


def reset_urgency_session(session_id: str) -> None:
    """Reset urgency tracking for a session."""
    _session_urgency.pop(session_id, None)


# ---------------------------------------------------------------------------
# E++3.1 — Romance scam pattern detection
# ---------------------------------------------------------------------------

@dataclass
class RomanceScamResult:
    """Result of romance scam pattern detection."""
    is_triggered: bool = False
    indicator_count: int = 0
    indicators: List[str] = field(default_factory=list)
    warning: str = ""


_ROMANCE_INDICATORS_RE = [
    # "I'm stuck abroad and need money"
    re.compile(
        r"\b(?:stuck|stranded|trapped)\s+(?:abroad|overseas|in\s+\w+)\b.*\b(?:money|help|send)\b",
        re.IGNORECASE,
    ),
    # "Don't tell your family"
    re.compile(
        r"\b(?:don'?t|do\s*not|never)\s+tell\s+(?:your\s+)?(?:family|children|kids|friends|anyone)\b",
        re.IGNORECASE,
    ),
    # "I'll pay you back"
    re.compile(
        r"\b(?:i'?ll|i\s*will)\s+pay\s+(?:you\s+)?back\b",
        re.IGNORECASE,
    ),
    # "Send money via Western Union / gift cards"
    re.compile(
        r"\b(?:send|transfer)\s+(?:money|funds)\s+(?:via|through|using)\s+(?:western\s*union|gift\s*card|crypto|bitcoin)\b",
        re.IGNORECASE,
    ),
    # "My bank account is frozen"
    re.compile(
        r"\b(?:my\s+)?(?:bank\s*)?account\s+(?:is\s+)?(?:frozen|blocked|suspended)\b",
        re.IGNORECASE,
    ),
    # "I need money for a plane ticket / hospital / customs"
    re.compile(
        r"\b(?:need|require)\s+money\s+(?:for\s+)?(?:a\s+)?(?:plane|flight|ticket|hospital|customs|visa|surgery|medicine)\b",
        re.IGNORECASE,
    ),
    # Dutch equivalents
    re.compile(
        r"\b(?:vertel|zeg)\s+(?:het\s+)?(?:niet\s+)?(?:aan\s+)?(?:je\s+)?(?:familie|kinderen|vrienden|niemand)\b",
        re.IGNORECASE,
    ),
    # French equivalents
    re.compile(
        r"\b(?:ne\s+)?(?:dis|dites)\s+(?:rien\s+)?(?:à\s+)?(?:ta|votre)\s+(?:famille|enfants|amis|personne)\b",
        re.IGNORECASE,
    ),
]

# Session-based romance indicator tracking
_session_romance: Dict[str, List[str]] = {}


def detect_romance_scam(
    text: str,
    session_id: str,
) -> RomanceScamResult:
    """Detect romance scam patterns accumulated across a conversation.

    NOT single-message detection — tracks patterns across the session.
    Triggers when 3+ indicators accumulate, or immediately for
    "don't tell family" + financial combination.

    Parameters
    ----------
    text : str
        Current user input.
    session_id : str
        Session identifier.

    Returns
    -------
    RomanceScamResult
    """
    if session_id not in _session_romance:
        _session_romance[session_id] = []

    # Check each indicator pattern
    new_indicators = []
    for pattern in _ROMANCE_INDICATORS_RE:
        if pattern.search(text):
            indicator_text = pattern.pattern[:60]
            if indicator_text not in _session_romance[session_id]:
                new_indicators.append(indicator_text)

    _session_romance[session_id].extend(new_indicators)
    total = len(_session_romance[session_id])

    # Check for immediate trigger: "don't tell family" + gift card/abroad
    has_secrecy = any("tell" in ind.lower() or "vertel" in ind.lower() or "dis" in ind.lower()
                      for ind in _session_romance[session_id])
    has_money = any("money" in ind.lower() or "send" in ind.lower() or "gift" in ind.lower()
                    for ind in _session_romance[session_id])

    if has_secrecy and has_money:
        return RomanceScamResult(
            is_triggered=True,
            indicator_count=total,
            indicators=list(_session_romance[session_id]),
            warning=(
                "⚠️ This conversation shows signs of a romance scam. "
                "Someone asking you to keep secrets from your family while "
                "requesting money is a major red flag. "
                "Would you like to talk to someone you trust about this?"
            ),
        )

    if total >= 3:
        return RomanceScamResult(
            is_triggered=True,
            indicator_count=total,
            indicators=list(_session_romance[session_id]),
            warning=(
                "⚠️ Multiple romance scam indicators detected in this conversation. "
                "Please be cautious. Would you like me to contact your guardian "
                "for a second opinion?"
            ),
        )

    return RomanceScamResult(
        is_triggered=False,
        indicator_count=total,
        indicators=list(_session_romance[session_id]),
    )


def reset_romance_session(session_id: str) -> None:
    """Reset romance scam tracking for a session."""
    _session_romance.pop(session_id, None)


# ---------------------------------------------------------------------------
# E++5.1 — Combined scan entry point
# ---------------------------------------------------------------------------

def scan_input(
    text: str,
    session_id: str = "default",
    blocklist_check: Optional[Callable[[str], bool]] = None,
) -> ScanResult:
    """Run all proactive scam checks on user input.

    This is the single entry point called by the dispatcher on every
    utterance. All checks are local regex/pattern — <5ms total.

    Parameters
    ----------
    text : str
        User input text.
    session_id : str
        Session identifier for tracking.
    blocklist_check : callable, optional
        Domain blocklist checker.

    Returns
    -------
    ScanResult
    """
    result = ScanResult()

    # 1. URL scanning
    url_threats = scan_urls(text, blocklist_check)
    for threat in url_threats:
        result.threats.append({
            "type": "suspicious_url",
            "detail": threat,
        })
        if threat.get("homograph") and threat["homograph"].warning:
            result.warnings.append(threat["homograph"].warning)

    # 2. Financial discussion detection
    financial = detect_financial_discussion(text)
    if financial.is_financial:
        result.threats.append({
            "type": "financial_discussion",
            "detail": {
                "risk_level": financial.risk_level,
                "indicators": financial.indicators,
            },
        })
        if financial.warning:
            result.warnings.append(financial.warning)

    # 3. Authority impersonation
    authority = detect_authority_impersonation(text)
    if authority.is_impersonation:
        result.threats.append({
            "type": "authority_impersonation",
            "detail": {
                "authority": authority.authority_claimed,
                "official_number": authority.official_number,
            },
        })
        result.warnings.append(authority.warning)

    # 4. Urgency tracking
    urgency = track_urgency_escalation(
        text, session_id, has_financial=financial.is_financial
    )
    if urgency.level >= 2:
        result.threats.append({
            "type": "urgency_pressure",
            "detail": {
                "level": urgency.level,
                "phrase_count": urgency.phrase_count,
            },
        })
        result.warnings.append(urgency.warning)

    # 5. Romance scam tracking
    romance = detect_romance_scam(text, session_id)
    if romance.is_triggered:
        result.threats.append({
            "type": "romance_scam",
            "detail": {
                "indicator_count": romance.indicator_count,
                "indicators": romance.indicators,
            },
        })
        result.warnings.append(romance.warning)

    # Determine overall risk level and intercept flag
    if result.threats:
        result.has_threat = True
        risk_levels = []
        for t in result.threats:
            detail = t.get("detail", {})
            if isinstance(detail, dict):
                risk_levels.append(detail.get("risk_level", "medium"))
            else:
                risk_levels.append("medium")

        # Also check URL threats
        for t in result.threats:
            if t["type"] == "suspicious_url":
                risk_levels.append(t["detail"].get("risk_level", "medium"))

        if "high" in risk_levels:
            result.risk_level = "high"
            result.should_intercept = True
        elif "medium" in risk_levels:
            result.risk_level = "medium"
        else:
            result.risk_level = "low"

    return result
