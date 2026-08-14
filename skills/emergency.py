"""Emergency trigger skills: activate emergency protocols via voice commands."""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

from anora_core.safety.emergency import EmergencyManager
from anora_core.safety.panic import (
    DEFAULT_CONFIG_PATH as _PANIC_CONFIG_PATH,
    load_panic_config,
    register_panic_word,
    remove_panic_word,
)

logger = logging.getLogger(__name__)

# Default paths (relative to project root).
_PROTOCOLS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "data", "runtime", "emergency_protocols.json")
)
_CONTACTS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "data", "runtime", "emergency_contacts.json")
)

# Module-level EmergencyManager (lazy-loaded or startup-injected).
_manager: Optional[EmergencyManager] = None


def set_startup_manager(mgr: EmergencyManager) -> None:
    """Accept a startup-initialized EmergencyManager with real callbacks.

    Called from ``anora_core.runtime.startup`` so that emergency skills
    use an instance wired with speak_cb, send_alert_cb, audit_cb etc.
    """
    global _manager
    _manager = mgr


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_manager() -> EmergencyManager:
    """Return the module-level EmergencyManager.

    If ``set_startup_manager()`` was called (normal runtime), returns that
    fully-wired instance.  Otherwise falls back to a bare manager with no
    callbacks (unit-test / import-only scenarios).
    """
    global _manager
    if _manager is None:
        logger.warning("EmergencyManager not startup-initialized — creating bare fallback (no callbacks)")
        _manager = EmergencyManager(_PROTOCOLS_PATH, _CONTACTS_PATH)
    return _manager


# ---------------------------------------------------------------------------
# Trigger skills
# ---------------------------------------------------------------------------


def skill_emergency_gas(args: str, speaker) -> object:
    """Trigger the gas_leak emergency protocol."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    result = mgr.trigger("gas_leak")
    if result.get("ok"):
        return rt.CommandResult(
            True,
            "Gas leak protocol activated. Leave the building immediately. "
            "Do NOT use light switches. Call 112 once outside.",
        )
    return rt.CommandResult(False, f"Failed to trigger gas leak protocol: {result.get('error', 'unknown error')}")


def skill_emergency_fire(args: str, speaker) -> object:
    """Trigger the fire emergency protocol."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    result = mgr.trigger("fire")
    if result.get("ok"):
        return rt.CommandResult(
            True,
            "Fire protocol activated. Leave the building now. "
            "Emergency contacts have been notified.",
        )
    return rt.CommandResult(False, f"Failed to trigger fire protocol: {result.get('error', 'unknown error')}")


def skill_emergency_intruder(args: str, speaker) -> object:
    """Trigger the intruder emergency protocol (silent — no voice alert)."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    result = mgr.trigger("intruder")
    if result.get("ok"):
        return rt.CommandResult(
            True,
            "Intruder protocol activated. Doors locked, lights on. "
            "Emergency contacts have been notified.",
        )
    return rt.CommandResult(False, f"Failed to trigger intruder protocol: {result.get('error', 'unknown error')}")


def skill_emergency_medical(args: str, speaker) -> object:
    """Trigger the medical emergency protocol."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    result = mgr.trigger("medical")
    if result.get("ok"):
        return rt.CommandResult(
            True,
            "Medical emergency protocol activated. "
            "Emergency contacts have been notified. Stay calm.",
        )
    return rt.CommandResult(False, f"Failed to trigger medical protocol: {result.get('error', 'unknown error')}")


def skill_emergency_flood(args: str, speaker) -> object:
    """Trigger the flood emergency protocol."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    result = mgr.trigger("flood")
    if result.get("ok"):
        return rt.CommandResult(
            True,
            "Flood protocol activated. Water valve shut-off requested. "
            "Emergency contacts have been notified.",
        )
    return rt.CommandResult(False, f"Failed to trigger flood protocol: {result.get('error', 'unknown error')}")


# ---------------------------------------------------------------------------
# Contact management skills
# ---------------------------------------------------------------------------

# Pattern: "name, email" or "name email" — flexible natural-language parsing.
_CONTACT_RE = re.compile(
    r"(?:is\s+)?(?P<name>[A-Za-zÀ-ÿ][\w\s\-'À-ÿ]*?)\s*[,;]\s*(?P<email>[^\s@]+@[^\s@]+\.[^\s@]+)",
)


def _parse_contact(text: str):
    """Extract (name, email) from natural language input.

    Accepted forms:
      "Jan, jan@example.com"
      "my emergency contact is Jan, jan@example.com"
    Returns ``(name, email)`` or ``(None, None)`` on failure.
    """
    m = _CONTACT_RE.search(text)
    if m:
        name = m.group("name").strip()
        # Strip leading filler words that might be captured.
        name = re.sub(r"^(?:my\s+emergency\s+contact\s+is|contact)\s+", "", name, flags=re.IGNORECASE).strip()
        return name, m.group("email").strip()
    return None, None


def skill_set_emergency_contact(args: str, speaker) -> object:
    """Set / add an emergency contact.  Parse name + email from natural language."""
    del speaker
    rt = _rt()
    name, email = _parse_contact(args)
    if not name or not email:
        return rt.CommandResult(
            False,
            "I couldn't parse a name and email. Please say something like: "
            "'my emergency contact is Jan, jan@example.com'.",
        )
    mgr = _get_manager()
    result = mgr.add_contact(name, email)
    if result.get("ok"):
        return rt.CommandResult(True, f"Emergency contact added: {name} ({email}).")
    return rt.CommandResult(False, result.get("error", "Failed to add contact."))


def skill_list_emergency_contacts(args: str, speaker) -> object:
    """List all configured emergency contacts."""
    del args, speaker
    rt = _rt()
    mgr = _get_manager()
    contacts = mgr.list_contacts()
    if not contacts:
        return rt.CommandResult(False, "No emergency contacts configured.")
    lines = []
    for c in contacts:
        parts = [c.get("name", "?")]
        if c.get("email"):
            parts.append(c["email"])
        if c.get("phone"):
            parts.append(c["phone"])
        lines.append(" — ".join(parts))
    return rt.CommandResult(True, "Emergency contacts:\n" + "\n".join(lines))


def skill_remove_emergency_contact(args: str, speaker) -> object:
    """Remove an emergency contact by name."""
    del speaker
    rt = _rt()
    name = args.strip()
    if not name:
        return rt.CommandResult(False, "Please specify the contact name to remove.")
    mgr = _get_manager()
    result = mgr.remove_contact(name)
    if result.get("ok"):
        return rt.CommandResult(True, f"Emergency contact removed: {name}.")
    return rt.CommandResult(False, result.get("error", "Failed to remove contact."))


# ---------------------------------------------------------------------------
# Panic management skills
# ---------------------------------------------------------------------------

# Pattern: "set panic word 'WORD' to trigger PROTOCOL"
_PANIC_SET_RE = re.compile(
    r"""(?:set\s+panic\s+word|stel\s+paniekwoord\s+in|définir\s+mot\s+de\s+panique)\s+"""
    r"""['"]?(?P<word>[^'"]+?)['"]?\s+"""
    r"""(?:to\s+trigger|voor|pour)\s+(?P<protocol>\w+)""",
    re.IGNORECASE,
)


def skill_set_panic_word(args: str, speaker) -> object:
    """Register a new panic word mapped to an emergency protocol.

    Expected input forms:
      "set panic word 'help help help' to trigger medical"
      "stel paniekwoord in 'noodgeval' voor intruder"
      "définir mot de panique 'alerte' pour medical"
    """
    del speaker
    rt = _rt()
    m = _PANIC_SET_RE.search(args)
    if not m:
        return rt.CommandResult(
            False,
            "I couldn't parse the panic word and protocol. "
            "Please say something like: set panic word 'help help help' to trigger medical",
        )
    word = m.group("word").strip()
    protocol = m.group("protocol").strip().lower()
    if not word:
        return rt.CommandResult(False, "The panic word cannot be empty.")
    register_panic_word(word, protocol, _PANIC_CONFIG_PATH)
    return rt.CommandResult(True, f"Panic word '{word}' registered to trigger protocol '{protocol}'.")


def skill_list_panic_words(args: str, speaker) -> object:
    """List all configured panic words and their associated protocols."""
    del args, speaker
    rt = _rt()
    cfg = load_panic_config(_PANIC_CONFIG_PATH)
    words = cfg.get("words", {})
    if not words:
        return rt.CommandResult(False, "No panic words configured.")
    lines = [f"  {word} → {protocol}" for word, protocol in sorted(words.items())]
    return rt.CommandResult(True, "Configured panic words:\n" + "\n".join(lines))


def skill_remove_panic_word(args: str, speaker) -> object:
    """Remove a panic word from the configuration."""
    del speaker
    rt = _rt()
    word = args.strip().strip("'\"")
    if not word:
        return rt.CommandResult(False, "Please specify the panic word to remove.")
    cfg = load_panic_config(_PANIC_CONFIG_PATH)
    if word.lower() not in cfg.get("words", {}):
        return rt.CommandResult(False, f"Panic word '{word}' not found.")
    remove_panic_word(word, _PANIC_CONFIG_PATH)
    return rt.CommandResult(True, f"Panic word '{word}' removed.")


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover_skills() picks this up automatically.
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "emergency_gas",
        "fn": skill_emergency_gas,
        "aliases": [
            # English
            "i smell gas", "gas leak", "there is a gas leak",
            "i think there is a gas leak",
            # Dutch
            "ik ruik gas", "gaslek", "er is een gaslek",
            # French
            "je sens du gaz", "fuite de gaz", "il y a une fuite de gaz",
        ],
    },
    {
        "name": "emergency_fire",
        "fn": skill_emergency_fire,
        "aliases": [
            # English
            "there's a fire", "there is a fire", "fire", "the house is on fire",
            # Dutch
            "er is brand", "brand", "het huis staat in brand",
            # French
            "il y a un incendie", "incendie", "au feu",
            "la maison est en feu",
        ],
    },
    {
        "name": "emergency_intruder",
        "fn": skill_emergency_intruder,
        "aliases": [
            # English
            "someone broke in", "there is an intruder", "intruder",
            "someone is in the house", "break in",
            # Dutch
            "er is ingebroken", "inbreker", "er is iemand in huis",
            # French
            "quelqu'un est entré", "intrus", "cambriolage",
            "il y a quelqu'un dans la maison",
        ],
    },
    {
        "name": "emergency_medical",
        "fn": skill_emergency_medical,
        "aliases": [
            # English
            "call for help", "medical emergency", "call an ambulance",
            "i need help", "someone is hurt",
            # Dutch
            "help me", "medisch noodgeval", "bel een ambulance",
            "ik heb hulp nodig",
            # French
            "à l'aide", "urgence médicale", "appelez une ambulance",
            "j'ai besoin d'aide",
        ],
    },
    {
        "name": "emergency_flood",
        "fn": skill_emergency_flood,
        "aliases": [
            # English
            "water leak", "there is a flood", "flooding",
            "the basement is flooding", "water everywhere",
            "water on the floor", "there is water on the floor",
            # Dutch
            "waterlek", "overstroming", "de kelder staat onder water",
            "er is een waterlek", "water op de vloer",
            # French
            "fuite d'eau", "inondation", "il y a une inondation",
            "la cave est inondée", "de l'eau sur le sol",
        ],
    },
    # ── Contact management skills ──
    {
        "name": "set_emergency_contact",
        "fn": skill_set_emergency_contact,
        "aliases": [
            # English
            "set emergency contact", "add emergency contact",
            "my emergency contact is",
            # Dutch
            "noodcontact instellen", "noodcontact toevoegen",
            # French
            "définir contact d'urgence", "ajouter contact d'urgence",
        ],
    },
    {
        "name": "list_emergency_contacts",
        "fn": skill_list_emergency_contacts,
        "aliases": [
            # English
            "list emergency contacts", "show emergency contacts",
            "who are my emergency contacts",
            # Dutch
            "toon noodcontacten", "wie zijn mijn noodcontacten",
            # French
            "lister contacts d'urgence", "afficher contacts d'urgence",
        ],
    },
    {
        "name": "remove_emergency_contact",
        "fn": skill_remove_emergency_contact,
        "aliases": [
            # English
            "remove emergency contact", "delete emergency contact",
            # Dutch
            "noodcontact verwijderen",
            # French
            "supprimer contact d'urgence",
        ],
    },
    # ── Panic management skills ──
    {
        "name": "set_panic_word",
        "fn": skill_set_panic_word,
        "aliases": [
            # English
            "set panic word", "add panic word", "register panic word",
            # Dutch
            "stel paniekwoord in", "paniekwoord toevoegen",
            # French
            "définir mot de panique", "ajouter mot de panique",
        ],
    },
    {
        "name": "list_panic_words",
        "fn": skill_list_panic_words,
        "aliases": [
            # English
            "list panic words", "show panic words", "what are the panic words",
            # Dutch
            "toon paniekwoorden", "welke paniekwoorden",
            # French
            "lister mots de panique", "afficher mots de panique",
        ],
    },
    {
        "name": "remove_panic_word",
        "fn": skill_remove_panic_word,
        "aliases": [
            # English
            "remove panic word", "delete panic word",
            # Dutch
            "paniekwoord verwijderen",
            # French
            "supprimer mot de panique",
        ],
    },
]
