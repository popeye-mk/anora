"""
Privacy domain agent — privacy audits, encryption, and digital vault.

Responsibilities:
- Privacy status / self-audit reports
- Encryption status and management
- Digital vault document queries
- Deep privacy & security auditing

This agent has priority=6 — between ProfileAgent (5) and SmartHomeAgent (8).

Collaboration flows:
    PrivacyAgent → MemoryAgent  (audit memory encryption status)
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_PRIVACY_KEYWORDS = (
    # English
    "privacy status", "how private am i", "privacy report",
    "privacy check", "am i private", "privacy overview",
    # Dutch
    "privacy status", "hoe privé ben ik", "privacy rapport",
    "privacy controle", "ben ik privé", "privacy overzicht",
    # French
    "statut de confidentialité", "statut confidentialité",
    "rapport de confidentialité", "confidentialité",
    "suis-je protégé",
)

_AUDIT_KEYWORDS = (
    # English
    "privacy audit", "run a privacy audit", "security audit",
    "run audit", "full audit", "deep audit",
    # Dutch
    "privacy audit", "voer een privacy audit uit",
    "beveiligingsaudit", "volledige audit",
    # French
    "audit de confidentialité", "audit confidentialité",
    "audit de sécurité", "audit complet",
)

_ENCRYPTION_KEYWORDS = (
    # English
    "encryption status", "is encryption enabled",
    "enable encryption", "disable encryption",
    "encrypt my data", "decrypt my data",
    "are my files encrypted",
    # Dutch
    "versleuteling status", "is versleuteling ingeschakeld",
    "versleuteling inschakelen", "versleuteling uitschakelen",
    "versleutel mijn gegevens", "zijn mijn bestanden versleuteld",
    # French
    "statut chiffrement", "le chiffrement est activé",
    "activer le chiffrement", "désactiver le chiffrement",
    "chiffrer mes données", "mes fichiers sont chiffrés",
)

_VAULT_KEYWORDS = (
    # English
    "vault", "my documents", "store document", "store my",
    "find document", "find my document",
    "list documents", "what documents", "which documents",
    "delete document", "remove document",
    "where is my", "where's my",
    "fire insurance", "health insurance", "identity card",
    "digital vault",
    # Dutch
    "kluis", "mijn documenten", "document opslaan",
    "document zoeken", "documenten lijst",
    "welke documenten", "document verwijderen",
    "waar is mijn", "digitale kluis",
    "brandverzekering", "ziekteverzekering", "identiteitskaart",
    # French
    "coffre-fort", "mes documents", "stocker document",
    "trouver document", "liste documents",
    "quels documents", "supprimer document",
    "où est mon", "coffre-fort numérique",
    "assurance incendie", "assurance maladie", "carte d'identité",
)

# Combined keywords for fast can_handle check
_ALL_PRIVACY_KEYWORDS = (
    _PRIVACY_KEYWORDS + _AUDIT_KEYWORDS + _ENCRYPTION_KEYWORDS + _VAULT_KEYWORDS
)

# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_PRIVACY = "privacy"
_PLAN_AUDIT = "audit"
_PLAN_ENCRYPTION = "encryption"
_PLAN_VAULT = "vault"


class PrivacyAgent(AgentContract):
    """Domain agent for privacy, encryption, auditing, and digital vault.

    Priority 6 — below MemoryAgent/ProfileAgent (5), above
    SmartHomeAgent/NetworkAgent (8).

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    privacy_report_fn : callable, optional
        ``() -> PrivacyReport`` — generate a privacy status report.
    full_audit_fn : callable, optional
        ``() -> AuditReport`` — run a deep privacy/security audit.
    vault : DigitalVault, optional
        Pre-initialized digital vault instance.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        privacy_report_fn: Optional[Callable] = None,
        full_audit_fn: Optional[Callable] = None,
        vault: Optional[Any] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._privacy_report_fn = privacy_report_fn
        self._full_audit_fn = full_audit_fn
        self._vault = vault

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "privacy"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("privacy", "audit", "encryption", "vault"),
            priority=6,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Return ``True`` if the request matches a privacy-domain phrase."""
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        for kw in _ALL_PRIVACY_KEYWORDS:
            if kw in lower:
                return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        # Check audit first (more specific than general privacy)
        for kw in _AUDIT_KEYWORDS:
            if kw in lower:
                plan[_PLAN_AUDIT] = True
                return plan

        # Check vault phrases
        for kw in _VAULT_KEYWORDS:
            if kw in lower:
                plan[_PLAN_VAULT] = True
                return plan

        # Check encryption phrases
        for kw in _ENCRYPTION_KEYWORDS:
            if kw in lower:
                plan[_PLAN_ENCRYPTION] = True
                return plan

        # General privacy status
        for kw in _PRIVACY_KEYWORDS:
            if kw in lower:
                plan[_PLAN_PRIVACY] = True
                return plan

        return plan if plan else None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable privacy request identified.",
                confidence=0.0,
            )

        # ── Deep audit ──
        if plan.get(_PLAN_AUDIT):
            return self._handle_audit()

        # ── Vault ──
        if plan.get(_PLAN_VAULT):
            return self._handle_vault(ctx)

        # ── Encryption ──
        if plan.get(_PLAN_ENCRYPTION):
            return self._handle_encryption()

        # ── Privacy status ──
        if plan.get(_PLAN_PRIVACY):
            return self._handle_privacy_status()

        return AgentResult(
            status=AgentStatus.DECLINED,
            body="No actionable privacy request identified.",
            confidence=0.0,
        )

    # ------------------------------------------------------------------
    # Sub-handlers
    # ------------------------------------------------------------------

    def _handle_privacy_status(self) -> AgentResult:
        """Generate and return a privacy status report."""
        self._audit_fn("privacy_status_requested")

        if self._privacy_report_fn:
            try:
                report = self._privacy_report_fn()
                issues = getattr(report, "issues", [])
                encrypted = getattr(report, "encryption_enabled", False)
                vault_count = getattr(report, "vault_document_count", 0)
                external = getattr(report, "external_bytes_sent", 0)

                parts = []
                if external == 0:
                    parts.append("Fully local — 0 bytes sent externally.")
                else:
                    parts.append(f"{external} bytes sent externally.")
                parts.append(f"Encryption: {'on' if encrypted else 'off'}.")
                parts.append(f"Vault documents: {vault_count}.")
                if issues:
                    parts.append(f"Issues: {'; '.join(issues)}.")
                else:
                    parts.append("No issues found.")

                body = " ".join(parts)
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=body,
                    confidence=0.95,
                    sources=["privacy-dashboard"],
                    data={"type": "privacy_status", "issues": issues},
                )
            except Exception as exc:
                _log.error("Privacy report failed: %s", exc)
                return AgentResult(
                    status=AgentStatus.ERROR,
                    body="Could not generate privacy report.",
                    confidence=0.5,
                    error_message=str(exc),
                )

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="Privacy dashboard is not configured yet.",
            confidence=0.5,
            sources=["privacy-dashboard"],
        )

    def _handle_audit(self) -> AgentResult:
        """Run a deep privacy/security audit."""
        self._audit_fn("privacy_audit_requested")

        if self._full_audit_fn:
            try:
                report = self._full_audit_fn()
                checks = getattr(report, "checks", [])
                failed = [c for c in checks if not c.passed]

                if not failed:
                    body = f"Privacy audit complete: all {len(checks)} checks passed."
                else:
                    details = "; ".join(
                        f"{c.name}: {c.detail}" for c in failed
                    )
                    body = (
                        f"Privacy audit complete: {len(failed)} of "
                        f"{len(checks)} checks failed. {details}"
                    )

                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=body,
                    confidence=0.95,
                    sources=["privacy-audit"],
                    data={
                        "type": "audit",
                        "total_checks": len(checks),
                        "failed": len(failed),
                    },
                )
            except Exception as exc:
                _log.error("Privacy audit failed: %s", exc)
                return AgentResult(
                    status=AgentStatus.ERROR,
                    body="Could not complete privacy audit.",
                    confidence=0.5,
                    error_message=str(exc),
                )

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="Privacy audit module is not configured yet.",
            confidence=0.5,
            sources=["privacy-audit"],
        )

    def _handle_vault(self, ctx: AgentContext) -> AgentResult:
        """Handle vault-related queries (list, search, status).

        When a document is stored, collaborates with MemoryAgent to tag
        the memory so the user can recall vault contents via memory queries.
        """
        self._audit_fn("privacy_vault_query", text=ctx.user_text)
        lower = ctx.user_text.lower()

        # Detect store/add action for memory tagging
        is_store_action = any(kw in lower for kw in (
            "store document", "store my", "document opslaan",
            "stocker document",
        ))

        if self._vault:
            try:
                docs = self._vault.list_documents()
                count = len(docs)
                if count == 0:
                    body = "Your vault is empty. No documents stored."
                else:
                    items = ", ".join(
                        f"{d.name} ({d.category})" for d in docs[:10]
                    )
                    body = f"You have {count} document(s) in your vault: {items}."
                    if count > 10:
                        body += f" ... and {count - 10} more."

                # Collaborate with MemoryAgent to tag vault storage
                if is_store_action:
                    collaborate_fn = ctx.extra.get("_collaborate_fn")
                    if collaborate_fn:
                        try:
                            collaborate_fn(
                                "memory",
                                sub_query=f"vault document stored: {ctx.user_text}",
                            )
                            _log.info("Privacy→Memory collaboration: vault tag stored")
                        except Exception as exc:
                            _log.warning(
                                "Privacy→Memory collaboration failed: %s", exc
                            )

                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=body,
                    confidence=0.9,
                    sources=["digital-vault"],
                    data={"type": "vault", "document_count": count},
                )
            except Exception as exc:
                _log.error("Vault query failed: %s", exc)
                return AgentResult(
                    status=AgentStatus.ERROR,
                    body="Could not access the digital vault.",
                    confidence=0.5,
                    error_message=str(exc),
                )

        # No vault configured — still try memory tagging if store action
        if is_store_action:
            collaborate_fn = ctx.extra.get("_collaborate_fn")
            if collaborate_fn:
                try:
                    collaborate_fn(
                        "memory",
                        sub_query=f"vault document stored: {ctx.user_text}",
                    )
                except Exception:
                    pass  # Non-critical

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="Digital vault is not configured yet.",
            confidence=0.5,
            sources=["digital-vault"],
        )

    def _handle_encryption(self) -> AgentResult:
        """Report encryption status."""
        self._audit_fn("privacy_encryption_query")

        enabled = self._cfg.get("encryption_enabled", False)
        if enabled:
            body = "Encryption is enabled. Your data files are encrypted at rest."
        else:
            body = (
                "Encryption is currently disabled. "
                "Say 'enable encryption' to protect your data at rest."
            )

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.95,
            sources=["encryption-status"],
            data={"type": "encryption", "enabled": enabled},
        )

    # ------------------------------------------------------------------
    # Lifecycle: explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        data = result.data or {}
        rtype = data.get("type", "")

        if rtype == "privacy_status":
            issues = data.get("issues", [])
            if issues:
                return f"Privacy status: {len(issues)} issue(s) found."
            return "Privacy status: all clear."

        if rtype == "audit":
            failed = data.get("failed", 0)
            total = data.get("total_checks", 0)
            if failed:
                return f"Audit: {failed}/{total} checks failed."
            return f"Audit: all {total} checks passed."

        if rtype == "vault":
            count = data.get("document_count", 0)
            return f"Vault: {count} document(s)."

        if rtype == "encryption":
            on = data.get("enabled", False)
            return f"Encryption: {'enabled' if on else 'disabled'}."

        return super().explain(result)
