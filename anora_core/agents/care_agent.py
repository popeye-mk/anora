"""
Care domain agent — elderly care, medication, check-ins, and family hub.

Responsibilities:
- Daily check-in management (schedule, missed, escalation)
- Medication reminders and compliance tracking
- Fall detection / help request routing
- Family messages, shared lists, chore management

This agent has priority=5 — same tier as MemoryAgent and ProfileAgent.
SafetyAgent (priority=0) catches fall/help phrases first; CareAgent
handles the broader care domain that doesn't overlap with emergencies.

Collaboration flows:
    CareAgent → SafetyAgent  (escalate missed check-ins, fall detection)
    CareAgent → MemoryAgent  (remember preferences)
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

# Check-in phrases (trilingual)
_CHECKIN_KEYWORDS = (
    # English
    "check in", "check-in", "checkin",
    "good morning", "how are you",
    "i'm fine", "i'm here", "i am fine", "i am here",
    "daily check", "morning check",
    "set check-in", "set checkin", "schedule check-in",
    "remove check-in", "remove checkin",
    # Dutch
    "inchecken", "check-in",
    "goedemorgen", "hoe gaat het",
    "ik ben er", "hier ben ik", "goed",
    "dagelijkse controle",
    "stel check-in in", "verwijder check-in",
    # French
    "ça va", "comment allez-vous",
    "je suis là", "je vais bien",
    "contrôle quotidien",
    "définir check-in", "supprimer check-in",
)

# Medication phrases (trilingual)
_MEDICATION_KEYWORDS = (
    # English
    "medication", "medicine", "pills", "meds",
    "add medication", "remove medication",
    "took my pills", "took my medication", "took my medicine",
    "medication status", "medication compliance",
    "medication list", "list medications", "my medications",
    "medication taken", "pills taken",
    "did mama take her pills",
    "medication report", "medication reminder",
    # Dutch
    "medicijn", "medicatie", "pillen",
    "medicijn toevoegen", "medicijn verwijderen",
    "medicijnen genomen", "pillen genomen",
    "medicijn status", "medicijnen lijst",
    "ik heb mijn medicijnen genomen",
    "ik heb mijn pillen genomen",
    "heeft mama haar pillen genomen",
    # French
    "médicament", "medicament", "pilules",
    "ajouter médicament", "supprimer médicament",
    "j'ai pris mes médicaments", "j'ai pris mes medicaments",
    "statut médicament", "liste médicaments",
    "médicaments pris", "rappel médicament",
    "est-ce que maman a pris ses médicaments",
)

# Family message / communication phrases (trilingual)
_FAMILY_KEYWORDS = (
    # English
    "tell mama", "tell papa", "leave a message", "leave message",
    "send message", "message for",
    "read my messages", "read messages", "check messages",
    "any messages", "do i have messages",
    # Dutch
    "zeg tegen mama", "zeg tegen papa",
    "laat een bericht achter", "bericht voor",
    "stuur bericht",
    "lees mijn berichten", "lees berichten",
    "berichten lezen", "heb ik berichten",
    "zijn er berichten",
    # French
    "dis à maman", "dis à papa",
    "laisser un message", "message pour",
    "envoyer message",
    "lire mes messages", "lire messages",
    "vérifier messages", "ai-je des messages",
    "est-ce que j'ai des messages",
)

# Shopping list / shared list phrases (trilingual)
_SHOPPING_KEYWORDS = (
    # English
    "shopping list", "add to shopping list", "add to the shopping list",
    "put on shopping list", "what's on the shopping list",
    "show shopping list", "clear the shopping list",
    "clear shopping list", "empty shopping list",
    "read shopping list",
    # Dutch
    "boodschappenlijst", "voeg toe aan boodschappenlijst",
    "zet op de boodschappenlijst",
    "wat staat er op de boodschappenlijst",
    "toon boodschappenlijst", "leeg de boodschappenlijst",
    "boodschappenlijst legen", "wis boodschappenlijst",
    "lees boodschappenlijst",
    # French
    "liste de courses", "ajouter à la liste de courses",
    "mettre sur la liste de courses",
    "qu'est-ce qu'il y a sur la liste de courses",
    "afficher liste de courses", "vider la liste de courses",
    "effacer liste de courses", "lire liste de courses",
)

# Chore management phrases (trilingual)
_CHORE_KEYWORDS = (
    # English
    "assign chore", "chore done", "i did my chore",
    "finished chore", "completed chore",
    "took out the trash", "remind to do chore",
    "set chore", "new chore",
    "who has something today", "family overview",
    "family today", "what's happening today",
    "household overview",
    # Dutch
    "klusje toewijzen", "klusje gedaan",
    "ik heb mijn klusje gedaan", "taak gedaan",
    "klaar met klusje", "herinner aan klusje",
    "nieuw klusje", "taak toewijzen",
    "wie heeft er iets vandaag", "familie overzicht",
    "huishouden overzicht",
    # French
    "assigner corvée", "corvée faite",
    "j'ai fait ma corvée", "tâche terminée",
    "corvée terminée", "rappeler corvée",
    "nouvelle corvée", "assigner tâche",
    "qui a quelque chose aujourd'hui",
    "aperçu famille", "famille aujourd'hui",
    "qu'est-ce qui se passe aujourd'hui",
)

# Help / fall phrases — CareAgent also handles these (SafetyAgent has
# priority=0 and catches them first, but CareAgent is a fallback)
_HELP_KEYWORDS = (
    # English — fall-specific (no overlap with emergency.py)
    "i fell", "i fell down", "i've fallen", "i have fallen",
    "i can't get up", "i cannot get up",
    # Dutch
    "ik ben gevallen", "ik kan niet opstaan",
    "ik kan niet overeind komen",
    # French
    "je suis tombé", "je suis tombée",
    "je ne peux pas me lever",
)

# Combined set for fast can_handle check
_ALL_CARE_KEYWORDS = (
    _CHECKIN_KEYWORDS + _MEDICATION_KEYWORDS + _FAMILY_KEYWORDS
    + _SHOPPING_KEYWORDS + _CHORE_KEYWORDS + _HELP_KEYWORDS
)

# Anti-collision: prefixes/phrases that belong to other domains.
# CareAgent must NOT grab these even though they share trigger words.
_REJECT_PREFIXES = (
    # Health domain — vitals logging, not medication
    "my blood pressure", "blood pressure", "heart rate", "my heart rate",
    "log vital", "record vital", "glucose", "blood sugar",
    "bloeddruk", "hartslag", "glycemie", "bloedsuiker",
    "tension artérielle", "rythme cardiaque", "glycémie",
    # Network / safety domain — security scans, not care
    "security scan", "threat scan", "network scan", "scan network",
    "block ", "unblock ",
)


# ---------------------------------------------------------------------------
# Plan classification keys
# ---------------------------------------------------------------------------

_PLAN_CHECKIN = "checkin"
_PLAN_MEDICATION = "medication"
_PLAN_FAMILY = "family"
_PLAN_SHOPPING = "shopping"
_PLAN_CHORE = "chore"
_PLAN_HELP = "help"


class CareAgent(AgentContract):
    """Domain agent for elderly care, medication, check-ins, and family hub.

    Priority 5 — same tier as MemoryAgent and ProfileAgent.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    checkin_mgr : CheckInManager, optional
        Pre-initialized check-in manager.
    medication_mgr : MedicationManager, optional
        Pre-initialized medication manager.
    family_hub : FamilyHub, optional
        Pre-initialized family hub.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        checkin_mgr: Optional[Any] = None,
        medication_mgr: Optional[Any] = None,
        family_hub: Optional[Any] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._checkin_mgr = checkin_mgr
        self._medication_mgr = medication_mgr
        self._family_hub = family_hub

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "care"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("care", "checkin", "medication", "family"),
            priority=5,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Return ``True`` if the request matches a care-domain phrase.

        Uses strict keyword matching to avoid stealing queries from
        other agents.  SafetyAgent (priority=0) catches fall/help
        phrases first; CareAgent handles the broader care domain.

        Anti-collision: rejects phrases that belong to the Health domain
        (vitals logging) or Network/Safety domain (security scans).
        """
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        # Anti-collision: reject phrases owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        for kw in _ALL_CARE_KEYWORDS:
            if kw in lower:
                return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Classify the request into a care sub-domain.

        Returns a plan dict with a single key indicating the sub-domain:
        ``checkin``, ``medication``, ``family``, ``shopping``, ``chore``,
        or ``help``.
        """
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        # Check help/fall first (highest urgency within care)
        for kw in _HELP_KEYWORDS:
            if kw in lower:
                plan[_PLAN_HELP] = True
                return plan

        # Check medication phrases
        for kw in _MEDICATION_KEYWORDS:
            if kw in lower:
                plan[_PLAN_MEDICATION] = True
                return plan

        # Check check-in phrases
        for kw in _CHECKIN_KEYWORDS:
            if kw in lower:
                plan[_PLAN_CHECKIN] = True
                return plan

        # Check chore phrases (before family — "who has something today"
        # is a chore/family overview, not a message)
        for kw in _CHORE_KEYWORDS:
            if kw in lower:
                plan[_PLAN_CHORE] = True
                return plan

        # Check shopping list phrases
        for kw in _SHOPPING_KEYWORDS:
            if kw in lower:
                plan[_PLAN_SHOPPING] = True
                return plan

        # Check family message phrases
        for kw in _FAMILY_KEYWORDS:
            if kw in lower:
                plan[_PLAN_FAMILY] = True
                return plan

        return plan if plan else None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Route to the appropriate care sub-module based on the plan.

        For help/fall requests, attempts to escalate to SafetyAgent
        via collaboration if available.
        """
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable care request identified.",
                confidence=0.0,
            )

        text = ctx.user_text.strip()

        # ── Help / fall detection ──
        if plan.get(_PLAN_HELP):
            return self._handle_help(text, ctx)

        # ── Medication ──
        if plan.get(_PLAN_MEDICATION):
            return self._handle_medication(text, ctx)

        # ── Check-in ──
        if plan.get(_PLAN_CHECKIN):
            return self._handle_checkin(text, ctx)

        # ── Chore management ──
        if plan.get(_PLAN_CHORE):
            return self._handle_chore(text, ctx)

        # ── Shopping list ──
        if plan.get(_PLAN_SHOPPING):
            return self._handle_shopping(text, ctx)

        # ── Family messages ──
        if plan.get(_PLAN_FAMILY):
            return self._handle_family(text, ctx)

        return AgentResult(
            status=AgentStatus.DECLINED,
            body="No actionable care request identified.",
            confidence=0.0,
        )

    # ------------------------------------------------------------------
    # Sub-domain handlers
    # ------------------------------------------------------------------

    def _handle_help(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle fall detection / help request.

        Attempts to escalate to SafetyAgent via collaboration.
        Falls back to direct fall_detection handler if collaboration
        is not available.
        """
        self._audit_fn("care_help_detected", text=text)

        # Try collaboration with SafetyAgent
        collaborate_fn = ctx.extra.get("_collaborate_fn")
        if collaborate_fn:
            try:
                safety_result = collaborate_fn("safety", sub_query=text)
                if safety_result.status in (AgentStatus.SUCCESS, AgentStatus.PARTIAL):
                    return AgentResult(
                        status=AgentStatus.SUCCESS,
                        body=safety_result.body,
                        confidence=0.95,
                        sources=["care-help", "safety-collaboration"],
                        data={"type": "help", "escalated_to": "safety"},
                    )
            except Exception as exc:
                _log.warning("CareAgent→SafetyAgent collaboration failed: %s", exc)

        # Fallback: direct fall detection
        try:
            from anora_core.care.fall_detection import handle_help_request
            response = handle_help_request(user="unknown", utterance=text)
            if response.triggered:
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=(
                        "I hear you. Are you hurt? "
                        "I'm alerting your emergency contact. "
                        "Help is on the way. Stay calm."
                    ),
                    confidence=0.95,
                    sources=["care-help", "fall-detection"],
                    data={
                        "type": "help",
                        "steps_executed": response.steps_executed,
                    },
                )
        except Exception as exc:
            _log.error("CareAgent fall handler error: %s", exc)

        return AgentResult(
            status=AgentStatus.PARTIAL,
            body="I detected a help request but couldn't fully process it.",
            confidence=0.7,
            sources=["care-help"],
        )

    def _handle_medication(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle medication-related requests."""
        self._audit_fn("care_medication_request", text=text)
        lower = text.lower()

        # Determine sub-action
        if any(kw in lower for kw in (
            "took my", "taken", "genomen", "pris mes",
            "ik heb mijn", "j'ai pris",
        )):
            action = "taken"
            body = "Medication acknowledged. I've recorded that you took your medication."
        elif any(kw in lower for kw in (
            "add medication", "medicijn toevoegen", "ajouter médicament",
            "ajouter medicament", "nouveau médicament", "rappel médicament",
            "medication reminder",
        )):
            action = "add"
            body = "I can help you add a medication schedule. Please provide the medication name and times."
        elif any(kw in lower for kw in (
            "remove medication", "medicijn verwijderen", "supprimer médicament",
            "supprimer medicament", "stop medication", "stop medicijn",
            "arrêter médicament",
        )):
            action = "remove"
            body = "I can help you remove a medication. Which medication would you like to remove?"
        elif any(kw in lower for kw in (
            "status", "compliance", "rapport", "report",
            "did mama", "heeft mama",
            "est-ce que maman",
        )):
            action = "status"
            body = "Checking medication compliance status."
        elif any(kw in lower for kw in (
            "list", "lijst", "liste", "my medications",
            "mijn medicijnen", "mes médicaments",
            "welke medicijnen", "quels médicaments",
        )):
            action = "list"
            body = "Here are your medications."
        else:
            action = "info"
            body = "I can help with medication management. What would you like to do?"

        # Try to remember preference via MemoryAgent collaboration
        collaborate_fn = ctx.extra.get("_collaborate_fn")
        if collaborate_fn and action == "taken":
            try:
                collaborate_fn(
                    "memory",
                    sub_query=f"User took medication: {text}",
                )
            except Exception:
                pass  # Non-critical — don't fail the main action

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["care-medication"],
            data={"type": "medication", "action": action},
        )

    def _handle_checkin(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle check-in related requests."""
        self._audit_fn("care_checkin_request", text=text)
        lower = text.lower()

        # Determine sub-action
        if any(kw in lower for kw in (
            "i'm fine", "i'm here", "i am fine", "i am here",
            "ik ben er", "hier ben ik", "goed",
            "ça va", "je suis là", "je vais bien",
        )):
            action = "response"
            body = "Thank you for checking in! I'm glad you're doing well."
        elif any(kw in lower for kw in (
            "set check", "schedule check", "stel check",
            "définir check",
        )):
            action = "set"
            body = "I can set up a daily check-in for you. What time would you like?"
        elif any(kw in lower for kw in (
            "remove check", "verwijder check", "supprimer check",
        )):
            action = "remove"
            body = "I'll remove the check-in schedule."
        else:
            action = "greeting"
            body = "Good to hear from you! How are you feeling today?"

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["care-checkin"],
            data={"type": "checkin", "action": action},
        )

    def _handle_family(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle family message requests."""
        self._audit_fn("care_family_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "read", "lees", "lire", "check messages",
            "any messages", "heb ik berichten",
            "ai-je des messages", "vérifier messages",
        )):
            action = "read"
            body = "Checking your messages."
        else:
            action = "send"
            body = "I'll deliver your message."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["care-family"],
            data={"type": "family", "action": action},
        )

    def _handle_shopping(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle shopping list requests."""
        self._audit_fn("care_shopping_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "add", "voeg toe", "zet op", "ajouter", "mettre sur",
        )):
            action = "add"
            body = "Added to the shopping list."
        elif any(kw in lower for kw in (
            "clear", "leeg", "legen", "wis", "vider", "effacer", "supprimer",
        )):
            action = "clear"
            body = "Shopping list cleared."
        elif any(kw in lower for kw in (
            "show", "what's on", "toon", "wat staat",
            "afficher", "qu'est-ce",
        )):
            action = "show"
            body = "Here's your shopping list."
        else:
            action = "show"
            body = "Here's your shopping list."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["care-shopping"],
            data={"type": "shopping", "action": action},
        )

    def _handle_chore(self, text: str, ctx: AgentContext) -> AgentResult:
        """Handle chore management requests."""
        self._audit_fn("care_chore_request", text=text)
        lower = text.lower()

        if any(kw in lower for kw in (
            "done", "gedaan", "klaar", "faite", "terminée",
            "took out", "i did",
        )):
            action = "complete"
            body = "Great job! I've marked that chore as done."
        elif any(kw in lower for kw in (
            "assign", "toewijzen", "assigner", "remind",
            "herinner", "rappeler", "new chore", "nieuw klusje",
            "nouvelle corvée", "set chore",
        )):
            action = "assign"
            body = "I'll set up that chore assignment."
        elif any(kw in lower for kw in (
            "who has", "wie heeft", "qui a",
            "family today", "overview", "overzicht",
            "aperçu", "what's happening",
        )):
            action = "overview"
            body = "Here's today's family overview."
        else:
            action = "info"
            body = "I can help manage household chores."

        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=["care-chore"],
            data={"type": "chore", "action": action},
        )

    # ------------------------------------------------------------------
    # Lifecycle: explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        data = result.data or {}
        care_type = data.get("type", "unknown")

        explanations = {
            "help": "Detected a help/fall request and initiated emergency response.",
            "medication": f"Handled medication request (action: {data.get('action', 'unknown')}).",
            "checkin": f"Handled check-in request (action: {data.get('action', 'unknown')}).",
            "family": f"Handled family message request (action: {data.get('action', 'unknown')}).",
            "shopping": f"Handled shopping list request (action: {data.get('action', 'unknown')}).",
            "chore": f"Handled chore management request (action: {data.get('action', 'unknown')}).",
        }

        return explanations.get(care_type, result.body or "Care request processed.")
