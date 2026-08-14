"""
Safety domain agent — highest-priority agent for emergencies, scams, and panic.

Responsibilities:
- Emergency phrase detection and protocol triggering
- Scam/phishing text analysis
- Panic word detection and emergency escalation

This agent has priority=0 (HIGHEST) so it is checked before all others.
It must NOT false-positive on normal conversation — ``can_handle`` uses
strict keyword matching to avoid stealing queries from other agents.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_EMERGENCY_KEYWORDS = (
    # English
    "i smell gas", "gas leak", "there is a gas leak",
    "there's a fire", "there is a fire", "the house is on fire",
    "someone broke in", "there is an intruder", "someone is in the house",
    "call for help", "medical emergency", "call an ambulance",
    "i need help", "someone is hurt",
    "water leak", "there is a flood", "the basement is flooding",
    "water everywhere",
    # Dutch
    "ik ruik gas", "gaslek", "er is een gaslek",
    "er is brand", "het huis staat in brand",
    "er is ingebroken", "inbreker", "er is iemand in huis",
    "help me", "medisch noodgeval", "bel een ambulance",
    "ik heb hulp nodig",
    "waterlek", "overstroming", "de kelder staat onder water",
    "er is een waterlek",
    # French
    "je sens du gaz", "fuite de gaz", "il y a une fuite de gaz",
    "il y a un incendie", "au feu", "la maison est en feu",
    "quelqu'un est entré", "intrus", "cambriolage",
    "il y a quelqu'un dans la maison",
    "à l'aide", "urgence médicale", "appelez une ambulance",
    "j'ai besoin d'aide",
    "fuite d'eau", "inondation", "il y a une inondation",
    "la cave est inondée",
)

# Fall-detection / help-request phrases (C3.2 — also handled by care.py skill)
_FALL_KEYWORDS = (
    # English
    "i fell", "i fell down", "i've fallen", "i have fallen",
    "i can't get up", "i cannot get up",
    # Dutch
    "ik ben gevallen", "ik kan niet opstaan",
    "ik kan niet overeind komen",
    # French
    "je suis tombé", "je suis tombée",
    "je ne peux pas me lever",
)

_SCAM_KEYWORDS = (
    # English
    "is this a scam", "check this message", "scam check",
    "is this phishing", "check for scam",
    "report scam", "report this scam",
    # Dutch
    "is dit oplichting", "controleer dit bericht",
    "is dit phishing", "scam controle",
    "meld oplichting", "rapporteer oplichting",
    # French
    "est-ce une arnaque", "vérifier ce message",
    "est-ce du phishing", "vérification arnaque",
    "signaler arnaque", "rapporter arnaque",
)

_PANIC_KEYWORDS = (
    # English
    "red alert", "code red", "panic",
    # Dutch
    "code rood", "noodgeval", "paniek",
    # French
    "code rouge", "alerte rouge", "panique",
)

# Combine all keywords for fast can_handle check
_ALL_SAFETY_KEYWORDS = (
    _EMERGENCY_KEYWORDS + _FALL_KEYWORDS + _SCAM_KEYWORDS + _PANIC_KEYWORDS
)


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_EMERGENCY = "emergency"
_PLAN_FALL = "fall"
_PLAN_SCAM = "scam"
_PLAN_PANIC = "panic"

# Emergency type sub-keys
_EMERGENCY_GAS = "gas_leak"
_EMERGENCY_FIRE = "fire"
_EMERGENCY_INTRUDER = "intruder"
_EMERGENCY_MEDICAL = "medical"
_EMERGENCY_FLOOD = "flood"
_EMERGENCY_FALL = "fall"


class SafetyAgent(AgentContract):
    """Domain agent for safety, emergencies, scam analysis, and panic.

    Priority 0 — checked before all other agents.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    emergency_trigger_fn : callable, optional
        ``(protocol_name: str) -> dict`` — trigger an emergency protocol.
    scam_analyze_fn : callable, optional
        ``(text: str) -> ScamResult-like`` — analyse text for scams.
    panic_check_fn : callable, optional
        ``(utterance: str) -> str | None`` — check for panic trigger words.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        emergency_trigger_fn: Optional[Callable] = None,
        scam_analyze_fn: Optional[Callable] = None,
        panic_check_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._emergency_trigger_fn = emergency_trigger_fn
        self._scam_analyze_fn = scam_analyze_fn
        self._panic_check_fn = panic_check_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "safety"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("emergency", "safety", "scam", "panic"),
            priority=0,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        for kw in _ALL_SAFETY_KEYWORDS:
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

        # Check panic first (highest urgency within safety)
        for kw in _PANIC_KEYWORDS:
            if kw in lower:
                plan[_PLAN_PANIC] = True
                return plan

        # Check fall phrases (C3.2 — before general emergency to avoid
        # "I fell" being misclassified as generic medical)
        for kw in _FALL_KEYWORDS:
            if kw in lower:
                plan[_PLAN_FALL] = True
                return plan

        # Check emergency phrases
        emergency_type = self._classify_emergency(lower)
        if emergency_type:
            plan[_PLAN_EMERGENCY] = emergency_type
            return plan

        # Check scam phrases
        for kw in _SCAM_KEYWORDS:
            if kw in lower:
                plan[_PLAN_SCAM] = True
                return plan

        return plan if plan else None

    def _classify_emergency(self, lower: str) -> Optional[str]:
        """Classify which emergency protocol to trigger."""
        # Gas detection
        gas_phrases = (
            "i smell gas", "gas leak", "there is a gas leak",
            "ik ruik gas", "gaslek", "er is een gaslek",
            "je sens du gaz", "fuite de gaz", "il y a une fuite de gaz",
        )
        for p in gas_phrases:
            if p in lower:
                return _EMERGENCY_GAS

        # Fire detection
        fire_phrases = (
            "there's a fire", "there is a fire", "the house is on fire",
            "er is brand", "het huis staat in brand",
            "il y a un incendie", "au feu", "la maison est en feu",
        )
        for p in fire_phrases:
            if p in lower:
                return _EMERGENCY_FIRE

        # Intruder detection
        intruder_phrases = (
            "someone broke in", "there is an intruder",
            "someone is in the house",
            "er is ingebroken", "inbreker", "er is iemand in huis",
            "quelqu'un est entré", "intrus", "cambriolage",
            "il y a quelqu'un dans la maison",
        )
        for p in intruder_phrases:
            if p in lower:
                return _EMERGENCY_INTRUDER

        # Medical detection
        medical_phrases = (
            "call for help", "medical emergency", "call an ambulance",
            "i need help", "someone is hurt",
            "help me", "medisch noodgeval", "bel een ambulance",
            "ik heb hulp nodig",
            "à l'aide", "urgence médicale", "appelez une ambulance",
            "j'ai besoin d'aide",
        )
        for p in medical_phrases:
            if p in lower:
                return _EMERGENCY_MEDICAL

        # Flood detection
        flood_phrases = (
            "water leak", "there is a flood", "the basement is flooding",
            "water everywhere",
            "waterlek", "overstroming", "de kelder staat onder water",
            "er is een waterlek",
            "fuite d'eau", "inondation", "il y a une inondation",
            "la cave est inondée",
        )
        for p in flood_phrases:
            if p in lower:
                return _EMERGENCY_FLOOD

        return None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable safety request identified.",
                confidence=0.0,
            )

        text = ctx.user_text.strip()

        # ── Panic ──
        if plan.get(_PLAN_PANIC):
            return self._handle_panic(text)

        # ── Fall / help request (C3.2) ──
        if plan.get(_PLAN_FALL):
            return self._handle_fall(text, ctx)

        # ── Emergency ──
        if plan.get(_PLAN_EMERGENCY):
            return self._handle_emergency(plan[_PLAN_EMERGENCY], text, ctx)

        # ── Scam ──
        if plan.get(_PLAN_SCAM):
            return self._handle_scam(text)

        return AgentResult(
            status=AgentStatus.DECLINED,
            body="No actionable safety request identified.",
            confidence=0.0,
        )

    def _handle_panic(self, text: str) -> AgentResult:
        """Trigger emergency protocol via panic word."""
        self._audit_fn("safety_panic_detected", text=text)

        if self._panic_check_fn:
            protocol_name = self._panic_check_fn(text)
            if protocol_name and self._emergency_trigger_fn:
                result = self._emergency_trigger_fn(protocol_name)
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=f"Panic detected! Emergency protocol '{protocol_name}' triggered.",
                    confidence=1.0,
                    sources=["panic-detection", "emergency-protocol"],
                    data={"protocol": protocol_name, "trigger_result": result},
                )
            # Panic word detected but no emergency manager available
            return AgentResult(
                status=AgentStatus.PARTIAL,
                body="Panic detected but emergency protocol could not be triggered.",
                confidence=0.9,
                sources=["panic-detection"],
                data={"protocol": protocol_name},
            )

        # No panic check function — fallback: try emergency trigger directly
        if self._emergency_trigger_fn:
            result = self._emergency_trigger_fn("medical")
            return AgentResult(
                status=AgentStatus.SUCCESS,
                body="Panic detected! Medical emergency protocol triggered.",
                confidence=0.95,
                sources=["panic-detection", "emergency-protocol"],
                data={"protocol": "medical", "trigger_result": result},
            )

        return AgentResult(
            status=AgentStatus.ERROR,
            body="Panic detected but no emergency handler is configured.",
            confidence=0.9,
            error_message="No panic_check_fn or emergency_trigger_fn configured.",
            sources=["panic-detection"],
        )

    def _handle_fall(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle a fall-detection / help-request phrase (C3.2).

        Delegates to :func:`anora_core.care.fall_detection.handle_help_request`
        and also triggers the medical emergency protocol as a fallback.
        """
        self._audit_fn("safety_fall_detected", text=text)

        # Try the fall-detection handler
        try:
            from anora_core.care.fall_detection import handle_help_request
            user = getattr(ctx, "user_id", "unknown")
            response = handle_help_request(
                user=user,
                utterance=text,
                # Callbacks will be wired at runtime; agent returns the body
            )
            if response.triggered:
                body = (
                    "I hear you. Are you hurt? "
                    "I'm alerting your emergency contact. "
                    "Help is on the way. Stay calm. Should I call 112?"
                )
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=body,
                    confidence=1.0,
                    sources=["fall-detection"],
                    data={
                        "type": "fall",
                        "user": user,
                        "steps_executed": response.steps_executed,
                    },
                )
        except Exception as exc:
            _log.error("SafetyAgent fall handler error: %s", exc)

        # Fallback: trigger medical emergency protocol
        if self._emergency_trigger_fn:
            result = self._emergency_trigger_fn("medical")
            return AgentResult(
                status=AgentStatus.SUCCESS,
                body=(
                    "Fall detected! Medical emergency protocol triggered. "
                    "Help is on the way."
                ),
                confidence=0.95,
                sources=["fall-detection", "emergency-protocol"],
                data={"protocol": "medical", "trigger_result": result},
            )

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body=(
                "I hear you and I'm trying to help. "
                "Please stay calm. Can someone nearby assist you?"
            ),
            confidence=0.9,
            sources=["fall-detection"],
        )

    def _handle_emergency(self, emergency_type: str, text: str,
                          ctx: Optional[AgentContext] = None) -> AgentResult:
        """Trigger an emergency protocol by type.

        For gas leak emergencies, also collaborates with SmartHomeAgent
        to turn off heating/gas appliances as a safety measure.
        """
        self._audit_fn("safety_emergency_detected", text=text, type=emergency_type)

        # Gas leak → collaborate with SmartHome to shut off heating
        smart_home_result = None
        if emergency_type == "gas_leak" and ctx is not None:
            collaborate_fn = ctx.extra.get("_collaborate_fn")
            if collaborate_fn:
                try:
                    smart_home_result = collaborate_fn(
                        "smart_home",
                        sub_query="emergency: turn off all gas appliances and heating",
                    )
                    _log.info(
                        "Safety→SmartHome collaboration: %s",
                        smart_home_result.status.value,
                    )
                except Exception as exc:
                    _log.warning("Safety→SmartHome collaboration failed: %s", exc)

        if not self._emergency_trigger_fn:
            return AgentResult(
                status=AgentStatus.ERROR,
                body=f"Emergency detected ({emergency_type}) but no handler is configured.",
                confidence=0.9,
                error_message="No emergency_trigger_fn configured.",
                sources=["emergency-detection"],
            )

        result = self._emergency_trigger_fn(emergency_type)

        body = f"Emergency protocol '{emergency_type}' triggered."
        sources = ["emergency-detection", "emergency-protocol"]
        data: Dict[str, Any] = {"protocol": emergency_type, "trigger_result": result}

        if smart_home_result and smart_home_result.status == AgentStatus.SUCCESS:
            body += " Smart home devices have been shut off for safety."
            sources.append("smart-home-collaboration")
            data["smart_home_action"] = smart_home_result.body

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=1.0,
            sources=sources,
            data=data,
        )

    def _handle_scam(self, text: str) -> AgentResult:
        """Analyse text for scam/phishing content."""
        self._audit_fn("safety_scam_check", text=text)

        if not self._scam_analyze_fn:
            return AgentResult(
                status=AgentStatus.ERROR,
                body="Scam analysis requested but no analyser is configured.",
                confidence=0.5,
                error_message="No scam_analyze_fn configured.",
                sources=["scam-analysis"],
            )

        result = self._scam_analyze_fn(text)
        # ScamResult has: is_scam, confidence, reason, matched_categories
        is_scam = getattr(result, "is_scam", False)
        confidence = getattr(result, "confidence", 0.0)
        reason = getattr(result, "reason", "")

        if is_scam:
            body = f"Warning: This looks like a scam (confidence: {confidence:.0%}). {reason}"
        else:
            body = f"This message appears safe (confidence: {1 - confidence:.0%}). {reason}"

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["scam-analysis"],
            data={
                "is_scam": is_scam,
                "scam_confidence": confidence,
                "reason": reason,
            },
        )

    # ------------------------------------------------------------------
    # Lifecycle: explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        data = result.data or {}

        if "protocol" in data:
            protocol = data["protocol"]
            return f"Triggered emergency protocol '{protocol}' to protect your safety."

        if "is_scam" in data:
            if data["is_scam"]:
                return f"Detected a potential scam: {data.get('reason', 'suspicious content')}."
            return "Analysed the message and found no scam indicators."

        return result.body or "Safety check completed."
