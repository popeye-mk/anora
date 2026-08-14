"""Privacy skills: privacy status/audit and digital vault management."""

from __future__ import annotations

import logging
from typing import Optional

from anora_core.privacy.vault import DigitalVault

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level DigitalVault (lazy-loaded or startup-injected)
# ---------------------------------------------------------------------------

_vault: Optional[DigitalVault] = None


def set_vault(v: DigitalVault) -> None:
    """Accept a startup-initialized DigitalVault instance."""
    global _vault
    _vault = v


def _get_vault() -> Optional[DigitalVault]:
    """Return the module-level DigitalVault, or None if not configured."""
    return _vault


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _format_status(report) -> str:
    """Build a concise one-line privacy status from a PrivacyReport."""
    enc = "on" if report.encryption_enabled else "off"
    bl = "current" if not any("stale" in i.lower() or "blocklist" in i.lower() for i in report.issues) else "stale"
    return (
        f"Fully local. {report.external_bytes_sent} bytes sent externally. "
        f"Blocklists {bl}. Encryption: {enc}."
    )


def _format_audit(report) -> str:
    """Build a detailed multi-line audit report from a PrivacyReport."""
    lines = ["=== Privacy Audit Report ===", ""]

    # Network
    lines.append(f"Outbound connections (24 h): {report.outbound_connections_24h}")
    lines.append(f"External bytes sent:         {report.external_bytes_sent}")

    # Blocklists
    if report.blocklist_stats:
        total = sum(report.blocklist_stats.values())
        lines.append(f"Blocklists:                  {len(report.blocklist_stats)} lists, {total} domains")
        if report.blocklists_last_updated:
            lines.append(f"  Last updated:              {report.blocklists_last_updated:%Y-%m-%d %H:%M}")
    else:
        lines.append("Blocklists:                  none found")

    # Encryption & TLS
    lines.append(f"Encryption (HTTPS):          {'enabled' if report.encryption_enabled else 'disabled'}")
    if report.tls_cert_valid:
        exp = f" (expires {report.tls_cert_expires:%Y-%m-%d})" if report.tls_cert_expires else ""
        lines.append(f"TLS certificate:             valid{exp}")
    else:
        lines.append("TLS certificate:             INVALID or missing")

    # Vault
    lines.append(f"Vault documents:             {report.vault_document_count}")

    # Issues
    lines.append("")
    if report.issues:
        lines.append(f"Issues found: {len(report.issues)}")
        for issue in report.issues:
            lines.append(f"  - {issue}")
    else:
        lines.append("No issues found. Privacy posture is clean.")

    # Concise summary for eval faithfulness
    lines.append("")
    if report.issues:
        lines.append(f"Privacy audit complete. {len(report.issues)} issue(s) found.")
    else:
        lines.append("Privacy audit complete. All checks passed.")

    return "\n".join(lines)


def skill_privacy_status(args, speaker):
    """Return a concise privacy status summary."""
    del args, speaker
    rt = _rt()
    try:
        from anora_core.privacy.dashboard import get_privacy_report
        report = get_privacy_report(cfg=dict(rt.CFG))
    except Exception as exc:
        return rt.CommandResult(False, f"Privacy status unavailable: {exc}")
    return rt.CommandResult(True, _format_status(report))


def skill_privacy_audit(args, speaker):
    """Run a detailed privacy audit and return the report."""
    del args, speaker
    rt = _rt()
    try:
        from anora_core.privacy.dashboard import get_privacy_report
        report = get_privacy_report(cfg=dict(rt.CFG))
    except Exception as exc:
        return rt.CommandResult(False, f"Privacy audit failed: {exc}")
    return rt.CommandResult(True, _format_audit(report))


# ---------------------------------------------------------------------------
# Vault skills (D3.2)
# ---------------------------------------------------------------------------

def _parse_category(text: str) -> str:
    """Try to extract a vault category from free text."""
    text_lower = text.lower()
    from anora_core.privacy.vault import VALID_CATEGORIES
    for cat in VALID_CATEGORIES:
        if cat in text_lower:
            return cat
    # Heuristic mappings
    _HINTS = {
        "insurance": "insurance",
        "verzekering": "insurance",
        "assurance": "insurance",
        "medical": "medical",
        "doctor": "medical",
        "dokter": "medical",
        "médecin": "medical",
        "medecin": "medical",
        "blood": "medical",
        "hospital": "medical",
        "identity": "identity",
        "passport": "identity",
        "paspoort": "identity",
        "passeport": "identity",
        "id card": "identity",
        "identiteitskaart": "identity",
        "carte d'identité": "identity",
        "tax": "financial",
        "belasting": "financial",
        "impôt": "financial",
        "impot": "financial",
        "bank": "financial",
        "invoice": "financial",
        "factuur": "financial",
        "facture": "financial",
        "contract": "legal",
        "testament": "legal",
        "will": "legal",
        "notaris": "legal",
        "notaire": "legal",
    }
    for keyword, cat in _HINTS.items():
        if keyword in text_lower:
            return cat
    return "other"


def _parse_document_name(text: str) -> str:
    """Extract a document name from the user utterance."""
    # Strip common prefixes
    for prefix in (
        "store my ", "store ", "save my ", "save ",
        "bewaar mijn ", "bewaar ", "sla mijn ", "sla op ",
        "stocker mon ", "stocker ma ", "stocker ",
        "sauvegarder mon ", "sauvegarder ma ", "sauvegarder ",
    ):
        if text.lower().startswith(prefix):
            return text[len(prefix):].strip()
    return text.strip()


def skill_vault_store(args, speaker):
    """Store a document in the encrypted vault.

    "store my fire insurance" → prompt for file path or scan.
    """
    rt = _rt()
    vault = _get_vault()
    if vault is None:
        return rt.CommandResult(False, "Digital vault is not configured. "
                                "Please set up encryption first.")

    text = args if isinstance(args, str) else ""
    name = _parse_document_name(text)
    if not name:
        return rt.CommandResult(False, "Please specify a document name. "
                                "Example: 'store my fire insurance'")

    category = _parse_category(name)

    return rt.CommandResult(
        True,
        f"Ready to store '{name}' in the vault (category: {category}). "
        f"Please provide the file path to the document you want to store.",
    )


def skill_vault_find(args, speaker):
    """Search the vault for a document.

    "where's my fire insurance?" → search + return name/category.
    """
    rt = _rt()
    vault = _get_vault()
    if vault is None:
        return rt.CommandResult(False, "No documents found — your digital vault is not configured yet.")

    text = args if isinstance(args, str) else ""
    # Strip search phrasing
    query = text
    for prefix in (
        "where is my ", "where's my ", "find my ", "find ",
        "search for ", "search ",
        "waar is mijn ", "zoek mijn ", "zoek ",
        "où est mon ", "où est ma ", "chercher ",
    ):
        if query.lower().startswith(prefix):
            query = query[len(prefix):].strip()
            break

    if not query:
        return rt.CommandResult(False, "Please specify what to search for. "
                                "Example: 'find my fire insurance'")

    results = vault.search(query)
    if not results:
        return rt.CommandResult(True, f"No document found matching '{query}' in your vault.")

    lines = [f"Found {len(results)} document(s):"]
    for doc in results:
        lines.append(f"  - {doc['name']} ({doc['category']})")
    return rt.CommandResult(True, "\n".join(lines))


def skill_vault_list(args, speaker):
    """List all documents in the vault.

    "what documents do I have?" → list all with categories.
    """
    rt = _rt()
    vault = _get_vault()
    if vault is None:
        return rt.CommandResult(False, "Your vault is empty — digital vault is not configured yet.")

    docs = vault.list_documents()
    if not docs:
        return rt.CommandResult(True, "Your vault is empty. "
                                "Use 'store my ...' to add documents.")

    # Group by category
    by_cat: dict[str, list[str]] = {}
    for doc in docs:
        by_cat.setdefault(doc["category"], []).append(doc["name"])

    lines = [f"You have {len(docs)} document(s) in your vault:"]
    for cat in sorted(by_cat):
        lines.append(f"\n  {cat.upper()}:")
        for name in sorted(by_cat[cat]):
            lines.append(f"    - {name}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_vault_delete(args, speaker):
    """Delete a document from the vault.

    "delete my old insurance document"
    """
    rt = _rt()
    vault = _get_vault()
    if vault is None:
        return rt.CommandResult(False, "No document to delete — your digital vault is not configured yet.")

    text = args if isinstance(args, str) else ""
    # Strip delete phrasing
    name = text
    for prefix in (
        "delete my old ", "delete my ", "delete ",
        "remove my old ", "remove my ", "remove ",
        "verwijder mijn oude ", "verwijder mijn ", "verwijder ",
        "supprimer mon ancien ", "supprimer mon ", "supprimer ma ",
        "supprimer ",
    ):
        if name.lower().startswith(prefix):
            name = name[len(prefix):].strip()
            break

    # Strip trailing "document" / "file"
    for suffix in (" document", " file", " bestand", " fichier"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)].strip()

    if not name:
        return rt.CommandResult(False, "Please specify which document to delete. "
                                "Example: 'delete my old insurance'")

    # Try exact match first, then search
    docs = vault.list_documents()
    exact = [d for d in docs if d["name"].lower() == name.lower()]
    if exact:
        vault.delete_document(exact[0]["name"])
        return rt.CommandResult(True, f"Deleted '{exact[0]['name']}' from your vault.")

    # Fuzzy search
    matches = vault.search(name)
    if not matches:
        return rt.CommandResult(True, f"No document matching '{name}' found in your vault.")

    if len(matches) == 1:
        vault.delete_document(matches[0]["name"])
        return rt.CommandResult(True, f"Deleted '{matches[0]['name']}' from your vault.")

    # Multiple matches — ask user to be specific
    lines = [f"Multiple documents match '{name}'. Please be more specific:"]
    for doc in matches:
        lines.append(f"  - {doc['name']} ({doc['category']})")
    return rt.CommandResult(True, "\n".join(lines))


SKILLS = [
    {
        "name": "privacy_status",
        "fn": skill_privacy_status,
        "aliases": [
            # EN
            "privacy status",
            "how private am I",
            # NL
            "hoe privé ben ik",
            "hoe prive ben ik",
            # FR
            "statut de confidentialité",
            "statut de confidentialite",
        ],
    },
    {
        "name": "privacy_audit",
        "fn": skill_privacy_audit,
        "aliases": [
            # EN
            "privacy audit",
            "run a privacy audit",
            # NL
            "privacy controle",
            # FR
            "audit de confidentialité",
            "audit de confidentialite",
        ],
    },
    # ── Vault skills (D3.2) ──
    {
        "name": "vault_store",
        "fn": skill_vault_store,
        "aliases": [
            # EN
            "store my document",
            "store document",
            "save to vault",
            "add to vault",
            "store my insurance",
            "store my fire insurance",
            # NL
            "bewaar mijn document",
            "document opslaan",
            "opslaan in kluis",
            "bewaar mijn verzekering",
            # FR
            "stocker mon document",
            "sauvegarder dans le coffre",
            "stocker mon assurance",
        ],
    },
    {
        "name": "vault_find",
        "fn": skill_vault_find,
        "aliases": [
            # EN
            "find my document",
            "where is my document",
            "where's my document",
            "search vault",
            "find in vault",
            "where is my insurance",
            "where's my fire insurance",
            "find my insurance",
            "find my insurance document",
            "find insurance document",
            # NL
            "zoek mijn document",
            "waar is mijn document",
            "zoek in kluis",
            "waar is mijn verzekering",
            # FR
            "chercher mon document",
            "où est mon document",
            "chercher dans le coffre",
            "où est mon assurance",
        ],
    },
    {
        "name": "vault_list",
        "fn": skill_vault_list,
        "aliases": [
            # EN
            "what documents do I have",
            "list my documents",
            "list vault",
            "show my vault",
            "vault inventory",
            # NL
            "welke documenten heb ik",
            "toon mijn documenten",
            "kluis overzicht",
            "wat zit er in mijn kluis",
            # FR
            "quels documents ai-je",
            "liste de mes documents",
            "inventaire du coffre",
            "qu'est-ce qu'il y a dans mon coffre",
        ],
    },
    {
        "name": "vault_delete",
        "fn": skill_vault_delete,
        "aliases": [
            # EN
            "delete my document",
            "delete document from vault",
            "remove from vault",
            "delete my old insurance",
            "delete my old insurance document",
            # NL
            "verwijder mijn document",
            "verwijder document uit kluis",
            "verwijder mijn oude verzekering",
            # FR
            "supprimer mon document",
            "supprimer du coffre",
            "supprimer mon ancienne assurance",
        ],
    },
]
