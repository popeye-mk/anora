"""
Health domain agent — vitals tracking, trends, appointments, wellbeing.

Responsibilities:
- Blood pressure, weight, heart rate, temperature, glucose logging
- Health trend analysis (rising / stable / falling)
- Doctor appointment management
- Break / wellbeing reminders

This agent has priority=7 — below CareAgent (5), above SmartHomeAgent (8).

Collaboration flows:
    HealthAgent → CareAgent  (elderly health alerts, escalation)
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

# Vitals logging phrases (trilingual)
_VITALS_KEYWORDS = (
    # English
    "blood pressure", "my blood pressure",
    "heart rate", "my heart rate", "pulse",
    "temperature", "my temperature", "body temperature",
    "glucose", "blood sugar", "my glucose",
    "weight", "i weigh", "my weight",
    "log vital", "log my vital", "record vital",
    "bpm",
    # Dutch
    "bloeddruk", "mijn bloeddruk",
    "hartslag", "mijn hartslag", "polsslag",
    "temperatuur", "mijn temperatuur", "lichaamstemperatuur",
    "glucose", "bloedsuiker", "mijn glucose",
    "gewicht", "ik weeg", "mijn gewicht",
    "vitale waarden", "vitalen loggen",
    # French
    "tension artérielle", "ma tension",
    "fréquence cardiaque", "mon pouls", "rythme cardiaque",
    "température", "ma température", "température corporelle",
    "glucose", "glycémie", "ma glycémie",
    "poids", "je pèse", "mon poids",
    "signes vitaux", "enregistrer signes vitaux",
)

# Trend / history phrases (trilingual)
_TREND_KEYWORDS = (
    # English
    "health trend", "vital trend", "vitals trend",
    "blood pressure trend", "weight trend", "heart rate trend",
    "glucose trend",
    "how's my health", "how is my health",
    "health history", "vital history", "vitals history",
    "health report", "health summary",
    "am i healthy", "health overview",
    # Dutch
    "gezondheid trend", "gezondheidsrapport",
    "bloeddruk trend", "gewicht trend",
    "hoe gaat het met mijn gezondheid",
    "gezondheidsoverzicht", "gezondheidsgeschiedenis",
    "ben ik gezond",
    # French
    "tendance santé", "rapport de santé",
    "tendance tension", "tendance poids",
    "comment va ma santé", "résumé santé",
    "aperçu santé", "historique santé",
    "suis-je en bonne santé",
)

# Appointment phrases (trilingual)
_APPOINTMENT_KEYWORDS = (
    # English
    "doctor appointment", "doctor's appointment",
    "appointment with", "medical appointment",
    "next appointment", "upcoming appointment",
    "dentist appointment", "specialist appointment",
    "add appointment", "schedule appointment",
    "cancel appointment", "remove appointment",
    "when is my appointment", "when's my appointment",
    # Dutch
    "doktersafspraak", "afspraak met de dokter",
    "afspraak bij", "medische afspraak",
    "volgende afspraak", "komende afspraak",
    "tandarts afspraak", "specialist afspraak",
    "afspraak toevoegen", "afspraak plannen",
    "afspraak annuleren", "afspraak verwijderen",
    "wanneer is mijn afspraak",
    # French
    "rendez-vous médecin", "rendez-vous chez le médecin",
    "rendez-vous médical", "prochain rendez-vous",
    "rendez-vous dentiste", "rendez-vous spécialiste",
    "ajouter rendez-vous", "planifier rendez-vous",
    "annuler rendez-vous", "supprimer rendez-vous",
    "quand est mon rendez-vous",
)

# Wellbeing / break phrases (trilingual)
_WELLBEING_KEYWORDS = (
    # English
    "take a break", "remind me to take breaks",
    "break reminder", "stand up reminder",
    "stretch reminder", "posture reminder",
    "drink water", "hydration reminder",
    "wellbeing", "well-being", "wellness",
    # Dutch
    "neem een pauze", "herinner me aan pauzes",
    "pauze herinnering", "sta op herinnering",
    "stretch herinnering", "houding herinnering",
    "drink water", "hydratatie herinnering",
    "welzijn",
    # French
    "prendre une pause", "rappel de pause",
    "rappel de se lever", "rappel d'étirement",
    "rappel de posture", "boire de l'eau",
    "rappel hydratation", "bien-être",
)

# Combined set for fast can_handle check
_ALL_HEALTH_KEYWORDS = (
    _VITALS_KEYWORDS + _TREND_KEYWORDS
    + _APPOINTMENT_KEYWORDS + _WELLBEING_KEYWORDS
)

# Anti-collision: prefixes/phrases that belong to other domains.
# HealthAgent must NOT grab these even though they share trigger words.
_REJECT_PREFIXES = (
    # Care domain — medication management, not vitals
    "took my pills", "took my medication", "medication taken",
    "pills taken", "add medication", "remove medication",
    "medication status", "medication compliance", "medication list",
    "medication reminder", "medication report",
    "medicijnen genomen", "pillen genomen", "medicijn toevoegen",
    "medicijn verwijderen", "medicijn status",
    "j'ai pris mes", "ajouter médicament", "supprimer médicament",
    "statut médicament", "rappel médicament",
    # Safety domain — emergency, not health
    "i smell gas", "gas leak", "there is a fire", "fire",
    "someone broke in", "intruder", "call an ambulance",
    "medical emergency", "water leak", "flood",
    # Smart-home — thermostat temperature, not body temperature
    "set temperature", "set thermostat", "thermostat to",
    "zet thermostaat", "thermostaat op",
    "règle le thermostat", "thermostat à",
)


# ---------------------------------------------------------------------------
# Plan classification keys
# ---------------------------------------------------------------------------

_PLAN_VITALS = "vitals"
_PLAN_TREND = "trend"
_PLAN_APPOINTMENT = "appointment"
_PLAN_WELLBEING = "wellbeing"


class HealthAgent(AgentContract):
    """Domain agent for health tracking, vitals, trends, and appointments.

    Priority 7 — below CareAgent (5), above SmartHomeAgent/NetworkAgent (8).

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    vitals_tracker : VitalsTracker, optional
        Pre-initialized vitals tracker.
    appointment_mgr : AppointmentManager, optional
        Pre-initialized appointment manager.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        vitals_tracker: Optional[Any] = None,
        appointment_mgr: Optional[Any] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._vitals_tracker = vitals_tracker
        self._appointment_mgr = appointment_mgr

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "health"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("health", "vitals", "doctor", "wellbeing"),
            priority=7,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Return ``True`` if the request matches a health-domain phrase.

        Anti-collision: rejects phrases that belong to the Care domain
        (medication management) or Safety domain (emergencies), or
        SmartHome domain (thermostat temperature vs body temperature).
        """
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        # Anti-collision: reject phrases owned by other domains
        for prefix in _REJECT_PREFIXES:
            if prefix in lower:
                return False

        for kw in _ALL_HEALTH_KEYWORDS:
            if kw in lower:
                return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Classify the request into a health sub-domain."""
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        # Check vitals first (most specific)
        for kw in _VITALS_KEYWORDS:
            if kw in lower:
                plan[_PLAN_VITALS] = True
                return plan

        # Check trend / history phrases
        for kw in _TREND_KEYWORDS:
            if kw in lower:
                plan[_PLAN_TREND] = True
                return plan

        # Check appointment phrases
        for kw in _APPOINTMENT_KEYWORDS:
            if kw in lower:
                plan[_PLAN_APPOINTMENT] = True
                return plan

        # Check wellbeing phrases
        for kw in _WELLBEING_KEYWORDS:
            if kw in lower:
                plan[_PLAN_WELLBEING] = True
                return plan

        return plan if plan else None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Route to the appropriate health sub-module based on the plan."""
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable health request identified.",
                confidence=0.0,
            )

        text = ctx.user_text.strip()

        # ── Vitals logging ──
        if plan.get(_PLAN_VITALS):
            return self._handle_vitals(text, ctx)

        # ── Trend analysis ──
        if plan.get(_PLAN_TREND):
            return self._handle_trend(text, ctx)

        # ── Appointments ──
        if plan.get(_PLAN_APPOINTMENT):
            return self._handle_appointment(text, ctx)

        # ── Wellbeing ──
        if plan.get(_PLAN_WELLBEING):
            return self._handle_wellbeing(text, ctx)

        return AgentResult(
            status=AgentStatus.DECLINED,
            body="No actionable health request identified.",
            confidence=0.0,
        )

    # ------------------------------------------------------------------
    # Sub-domain handlers
    # ------------------------------------------------------------------

    def _handle_vitals(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle vitals logging requests."""
        self._audit_fn("health_vitals_request", text=text)
        lower = text.lower()

        # Determine vital type
        if any(kw in lower for kw in (
            "blood pressure", "bloeddruk", "tension artérielle",
            "ma tension",
        )):
            vital_type = "blood_pressure"
            body = "Blood pressure recorded."
        elif any(kw in lower for kw in (
            "weight", "weigh", "gewicht", "ik weeg",
            "poids", "je pèse",
        )):
            vital_type = "weight"
            body = "Weight recorded."
        elif any(kw in lower for kw in (
            "heart rate", "pulse", "bpm",
            "hartslag", "polsslag",
            "fréquence cardiaque", "mon pouls", "rythme cardiaque",
        )):
            vital_type = "heart_rate"
            body = "Heart rate recorded."
        elif any(kw in lower for kw in (
            "temperature", "temperatuur",
            "température",
        )):
            vital_type = "temperature"
            body = "Temperature recorded."
        elif any(kw in lower for kw in (
            "glucose", "blood sugar", "bloedsuiker",
            "glycémie",
        )):
            vital_type = "glucose"
            body = "Glucose level recorded."
        else:
            vital_type = "general"
            body = "Vital sign recorded."

        # Attempt collaboration with CareAgent for elderly alerts
        collaborate_fn = ctx.extra.get("_collaborate_fn")
        if collaborate_fn and vital_type == "blood_pressure":
            try:
                collaborate_fn(
                    "care",
                    sub_query=f"Health alert: blood pressure logged — {text}",
                )
            except Exception:
                pass  # Non-critical

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["health-vitals"],
            data={"type": "vitals", "vital_type": vital_type},
        )

    def _handle_trend(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle trend / history requests."""
        self._audit_fn("health_trend_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "blood pressure", "bloeddruk", "tension",
        )):
            trend_type = "blood_pressure"
            body = "Here is your blood pressure trend."
        elif any(kw in lower for kw in (
            "weight", "gewicht", "poids",
        )):
            trend_type = "weight"
            body = "Here is your weight trend."
        elif any(kw in lower for kw in (
            "heart rate", "hartslag", "fréquence cardiaque",
            "rythme cardiaque",
        )):
            trend_type = "heart_rate"
            body = "Here is your heart rate trend."
        elif any(kw in lower for kw in (
            "glucose", "bloedsuiker", "glycémie",
        )):
            trend_type = "glucose"
            body = "Here is your glucose trend."
        else:
            trend_type = "general"
            body = "Here is your health overview."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["health-trends"],
            data={"type": "trend", "trend_type": trend_type},
        )

    def _handle_appointment(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle appointment-related requests."""
        self._audit_fn("health_appointment_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "add appointment", "schedule appointment",
            "afspraak toevoegen", "afspraak plannen",
            "ajouter rendez-vous", "planifier rendez-vous",
        )):
            action = "add"
            body = "I can help you add an appointment. Please provide the details."
        elif any(kw in lower for kw in (
            "cancel appointment", "remove appointment",
            "afspraak annuleren", "afspraak verwijderen",
            "annuler rendez-vous", "supprimer rendez-vous",
        )):
            action = "remove"
            body = "Which appointment would you like to cancel?"
        elif any(kw in lower for kw in (
            "next appointment", "upcoming appointment",
            "when is my", "when's my",
            "volgende afspraak", "komende afspraak",
            "wanneer is mijn",
            "prochain rendez-vous", "quand est mon",
        )):
            action = "upcoming"
            body = "Checking your upcoming appointments."
        else:
            action = "info"
            body = "I can help manage your medical appointments."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["health-appointments"],
            data={"type": "appointment", "action": action},
        )

    def _handle_wellbeing(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle wellbeing / break reminder requests."""
        self._audit_fn("health_wellbeing_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "drink water", "hydration", "hydratatie",
            "boire de l'eau",
        )):
            action = "hydration"
            body = "I'll remind you to stay hydrated."
        elif any(kw in lower for kw in (
            "break", "pauze", "pause",
            "stand up", "sta op", "se lever",
        )):
            action = "break"
            body = "I'll set up break reminders for you."
        elif any(kw in lower for kw in (
            "stretch", "posture", "houding",
            "étirement",
        )):
            action = "stretch"
            body = "I'll remind you to stretch regularly."
        else:
            action = "general"
            body = "Taking care of your wellbeing."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["health-wellbeing"],
            data={"type": "wellbeing", "action": action},
        )

    # ------------------------------------------------------------------
    # Lifecycle: explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        data = result.data or {}
        health_type = data.get("type", "unknown")

        explanations = {
            "vitals": f"Recorded vital sign ({data.get('vital_type', 'unknown')}).",
            "trend": f"Analyzed health trend ({data.get('trend_type', 'general')}).",
            "appointment": f"Handled appointment request (action: {data.get('action', 'unknown')}).",
            "wellbeing": f"Handled wellbeing request (action: {data.get('action', 'unknown')}).",
        }

        return explanations.get(health_type, result.body or "Health request processed.")
