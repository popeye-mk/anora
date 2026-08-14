"""Tests for HealthAgent — vitals, trends, appointments, wellbeing.

Covers:
- can_handle: health phrases (trilingual), rejects unrelated queries
- plan: classifies into correct sub-domain
- execute: routes to correct module
- collaboration flows: HealthAgent → CareAgent
- registration in AgentRegistry
"""

from __future__ import annotations

import pytest

from anora_core.agents.health_agent import (
    HealthAgent,
    _ALL_HEALTH_KEYWORDS,
    _APPOINTMENT_KEYWORDS,
    _PLAN_APPOINTMENT,
    _PLAN_TREND,
    _PLAN_VITALS,
    _PLAN_WELLBEING,
    _TREND_KEYWORDS,
    _VITALS_KEYWORDS,
    _WELLBEING_KEYWORDS,
)
from anora_core.agents.base import AgentCapability
from anora_core.agents.collaboration import ALLOWED_FLOWS, CollaborationPolicy
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _noop_audit(*args, **kwargs):
    """No-op audit function for testing."""
    pass


def _make_ctx(text: str, **extra_kw) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    return AgentContext(
        user_text=text,
        normalized_query=text.lower().strip(),
        language="english",
        trace=AgentTrace(),
        extra=extra_kw,
    )


@pytest.fixture
def agent() -> HealthAgent:
    """Return a HealthAgent with no-op audit and no managers."""
    return HealthAgent(cfg={}, audit_fn=_noop_audit)


# ---------------------------------------------------------------------------
# Metadata tests
# ---------------------------------------------------------------------------

class TestHealthAgentMetadata:
    """Test agent name, capability, and priority."""

    def test_name(self, agent: HealthAgent):
        assert agent.name == "health"

    def test_capability_domains(self, agent: HealthAgent):
        cap = agent.capability
        assert isinstance(cap, AgentCapability)
        assert "health" in cap.domains
        assert "vitals" in cap.domains
        assert "doctor" in cap.domains
        assert "wellbeing" in cap.domains

    def test_priority(self, agent: HealthAgent):
        assert agent.capability.priority == 7


# ---------------------------------------------------------------------------
# can_handle — trilingual health phrases
# ---------------------------------------------------------------------------

class TestCanHandle:
    """Test that HealthAgent handles health-domain phrases in EN/NL/FR."""

    # ── English ──

    @pytest.mark.parametrize("phrase", [
        "my blood pressure is 130/85",
        "I weigh 78 kilos",
        "my heart rate is 72 bpm",
        "my temperature is 37.5",
        "my glucose is 120",
        "log vital signs",
    ])
    def test_handles_vitals_en(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "what's my blood pressure trend?",
        "how's my health?",
        "weight trend this month",
        "health report",
        "health summary",
        "am i healthy",
    ])
    def test_handles_trend_en(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "doctor appointment on March 15",
        "when is my next appointment?",
        "schedule appointment with dentist",
        "cancel appointment",
        "upcoming appointment",
    ])
    def test_handles_appointment_en(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "remind me to take breaks every 2 hours",
        "take a break",
        "drink water reminder",
        "wellbeing check",
        "stretch reminder",
    ])
    def test_handles_wellbeing_en(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    # ── Dutch ──

    @pytest.mark.parametrize("phrase", [
        "mijn bloeddruk is 130/85",
        "ik weeg 78 kilo",
        "mijn hartslag is 72",
        "mijn temperatuur is 37.5",
        "mijn glucose is 120",
    ])
    def test_handles_vitals_nl(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "bloeddruk trend",
        "hoe gaat het met mijn gezondheid",
        "gewicht trend",
        "gezondheidsrapport",
        "gezondheidsoverzicht",
    ])
    def test_handles_trend_nl(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "doktersafspraak op 15 maart",
        "wanneer is mijn afspraak",
        "afspraak toevoegen bij tandarts",
        "afspraak annuleren",
        "volgende afspraak",
    ])
    def test_handles_appointment_nl(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "neem een pauze",
        "herinner me aan pauzes",
        "drink water",
        "welzijn",
    ])
    def test_handles_wellbeing_nl(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    # ── French ──

    @pytest.mark.parametrize("phrase", [
        "ma tension artérielle est 130/85",
        "je pèse 78 kilos",
        "mon pouls est 72",
        "ma température est 37.5",
        "ma glycémie est 120",
    ])
    def test_handles_vitals_fr(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "tendance tension",
        "comment va ma santé",
        "tendance poids",
        "rapport de santé",
        "aperçu santé",
    ])
    def test_handles_trend_fr(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "rendez-vous médecin le 15 mars",
        "quand est mon rendez-vous",
        "ajouter rendez-vous dentiste",
        "annuler rendez-vous",
        "prochain rendez-vous",
    ])
    def test_handles_appointment_fr(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "prendre une pause",
        "rappel de pause",
        "boire de l'eau",
        "bien-être",
    ])
    def test_handles_wellbeing_fr(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    # ── Negative: does NOT handle unrelated queries ──

    @pytest.mark.parametrize("phrase", [
        "what's the weather like?",
        "tell me a joke",
        "play some music",
        "what time is it?",
        "turn on the lights",
        "is this a scam?",
        "tell mama I'll be late",
        "add milk to the shopping list",
        "search the web for python tutorials",
        "set a timer for 5 minutes",
        "who is the president of Belgium?",
        "calculate 2 plus 2",
        "",
        "   ",
    ])
    def test_does_not_handle_unrelated(self, agent: HealthAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is False

    def test_empty_text_rejected(self, agent: HealthAgent):
        ctx = _make_ctx("")
        assert agent.can_handle(ctx) is False

    def test_whitespace_only_rejected(self, agent: HealthAgent):
        ctx = _make_ctx("   ")
        assert agent.can_handle(ctx) is False


# ---------------------------------------------------------------------------
# plan — classification tests
# ---------------------------------------------------------------------------

class TestPlan:
    """Test that plan() classifies into the correct sub-domain."""

    def test_plan_vitals_blood_pressure(self, agent: HealthAgent):
        ctx = _make_ctx("my blood pressure is 130/85")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_vitals_weight(self, agent: HealthAgent):
        ctx = _make_ctx("I weigh 78 kilos today")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_vitals_heart_rate(self, agent: HealthAgent):
        ctx = _make_ctx("my heart rate is 72 bpm")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_vitals_temperature(self, agent: HealthAgent):
        ctx = _make_ctx("my temperature is 37.5 degrees")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_vitals_glucose(self, agent: HealthAgent):
        ctx = _make_ctx("my glucose level is 120 mg/dl")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_trend_general(self, agent: HealthAgent):
        ctx = _make_ctx("how's my health overall?")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_TREND) is True

    def test_plan_trend_bp(self, agent: HealthAgent):
        ctx = _make_ctx("show me my blood pressure trend")
        plan = agent.plan(ctx)
        # "blood pressure" matches vitals first (higher priority in check order)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_trend_weight(self, agent: HealthAgent):
        ctx = _make_ctx("weight trend this month")
        plan = agent.plan(ctx)
        # "weight" matches vitals first
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_trend_health_report(self, agent: HealthAgent):
        ctx = _make_ctx("give me a health report")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_TREND) is True

    def test_plan_appointment_add(self, agent: HealthAgent):
        ctx = _make_ctx("add a doctor appointment on March 15")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_APPOINTMENT) is True

    def test_plan_appointment_upcoming(self, agent: HealthAgent):
        ctx = _make_ctx("when's my next appointment?")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_APPOINTMENT) is True

    def test_plan_appointment_cancel(self, agent: HealthAgent):
        ctx = _make_ctx("cancel my dentist appointment")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_APPOINTMENT) is True

    def test_plan_wellbeing_break(self, agent: HealthAgent):
        ctx = _make_ctx("remind me to take a break every 2 hours")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_WELLBEING) is True

    def test_plan_wellbeing_water(self, agent: HealthAgent):
        ctx = _make_ctx("drink water reminder please")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_WELLBEING) is True

    def test_plan_none_for_unrelated(self, agent: HealthAgent):
        ctx = _make_ctx("what's the weather like?")
        plan = agent.plan(ctx)
        assert plan is None

    # ── Dutch plan classification ──

    def test_plan_vitals_nl(self, agent: HealthAgent):
        ctx = _make_ctx("mijn bloeddruk is 130/85")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_trend_nl(self, agent: HealthAgent):
        ctx = _make_ctx("hoe gaat het met mijn gezondheid")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_TREND) is True

    def test_plan_appointment_nl(self, agent: HealthAgent):
        ctx = _make_ctx("wanneer is mijn volgende afspraak")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_APPOINTMENT) is True

    def test_plan_wellbeing_nl(self, agent: HealthAgent):
        ctx = _make_ctx("neem een pauze alsjeblieft")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_WELLBEING) is True

    # ── French plan classification ──

    def test_plan_vitals_fr(self, agent: HealthAgent):
        ctx = _make_ctx("ma tension artérielle est 130/85")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_VITALS) is True

    def test_plan_trend_fr(self, agent: HealthAgent):
        ctx = _make_ctx("comment va ma santé en général")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_TREND) is True

    def test_plan_appointment_fr(self, agent: HealthAgent):
        ctx = _make_ctx("quand est mon prochain rendez-vous")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_APPOINTMENT) is True

    def test_plan_wellbeing_fr(self, agent: HealthAgent):
        ctx = _make_ctx("prendre une pause s'il vous plaît")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_WELLBEING) is True


# ---------------------------------------------------------------------------
# execute — routing tests
# ---------------------------------------------------------------------------

class TestExecute:
    """Test that execute() routes to the correct sub-module."""

    def test_execute_vitals_blood_pressure(self, agent: HealthAgent):
        ctx = _make_ctx("my blood pressure is 130/85")
        plan = {_PLAN_VITALS: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.data["vital_type"] == "blood_pressure"
        assert "health-vitals" in result.sources

    def test_execute_vitals_weight(self, agent: HealthAgent):
        ctx = _make_ctx("I weigh 78 kilos")
        plan = {_PLAN_VITALS: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.data["vital_type"] == "weight"

    def test_execute_vitals_heart_rate(self, agent: HealthAgent):
        ctx = _make_ctx("my heart rate is 72 bpm")
        plan = {_PLAN_VITALS: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.data["vital_type"] == "heart_rate"

    def test_execute_vitals_temperature(self, agent: HealthAgent):
        ctx = _make_ctx("my temperature is 37.5")
        plan = {_PLAN_VITALS: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.data["vital_type"] == "temperature"

    def test_execute_vitals_glucose(self, agent: HealthAgent):
        ctx = _make_ctx("my glucose is 120 mg/dl")
        plan = {_PLAN_VITALS: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.data["vital_type"] == "glucose"

    def test_execute_trend_blood_pressure(self, agent: HealthAgent):
        ctx = _make_ctx("blood pressure trend this month")
        plan = {_PLAN_TREND: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "trend"
        assert result.data["trend_type"] == "blood_pressure"
        assert "health-trends" in result.sources

    def test_execute_trend_weight(self, agent: HealthAgent):
        ctx = _make_ctx("weight trend")
        plan = {_PLAN_TREND: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "trend"
        assert result.data["trend_type"] == "weight"

    def test_execute_trend_general(self, agent: HealthAgent):
        ctx = _make_ctx("how's my overall health?")
        plan = {_PLAN_TREND: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "trend"
        assert result.data["trend_type"] == "general"

    def test_execute_appointment_add(self, agent: HealthAgent):
        ctx = _make_ctx("add appointment with dentist on March 15")
        plan = {_PLAN_APPOINTMENT: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "appointment"
        assert result.data["action"] == "add"
        assert "health-appointments" in result.sources

    def test_execute_appointment_cancel(self, agent: HealthAgent):
        ctx = _make_ctx("cancel appointment with doctor")
        plan = {_PLAN_APPOINTMENT: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "appointment"
        assert result.data["action"] == "remove"

    def test_execute_appointment_upcoming(self, agent: HealthAgent):
        ctx = _make_ctx("when is my next appointment?")
        plan = {_PLAN_APPOINTMENT: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "appointment"
        assert result.data["action"] == "upcoming"

    def test_execute_appointment_info(self, agent: HealthAgent):
        ctx = _make_ctx("doctor appointment details please")
        plan = {_PLAN_APPOINTMENT: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "appointment"
        assert result.data["action"] == "info"

    def test_execute_wellbeing_break(self, agent: HealthAgent):
        ctx = _make_ctx("remind me to take a break every 2 hours")
        plan = {_PLAN_WELLBEING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "wellbeing"
        assert result.data["action"] == "break"
        assert "health-wellbeing" in result.sources

    def test_execute_wellbeing_hydration(self, agent: HealthAgent):
        ctx = _make_ctx("drink water reminder please")
        plan = {_PLAN_WELLBEING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "wellbeing"
        assert result.data["action"] == "hydration"

    def test_execute_wellbeing_stretch(self, agent: HealthAgent):
        ctx = _make_ctx("set a stretch reminder")
        plan = {_PLAN_WELLBEING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "wellbeing"
        assert result.data["action"] == "stretch"

    def test_execute_no_plan_declines(self, agent: HealthAgent):
        ctx = _make_ctx("random text")
        result = agent.execute(ctx, None)
        assert result.status == AgentStatus.DECLINED

    def test_execute_empty_plan_declines(self, agent: HealthAgent):
        ctx = _make_ctx("random text")
        result = agent.execute(ctx, {})
        assert result.status == AgentStatus.DECLINED


# ---------------------------------------------------------------------------
# Full lifecycle (run) tests
# ---------------------------------------------------------------------------

class TestRunLifecycle:
    """Test the full run() lifecycle: can_handle → plan → execute."""

    def test_run_vitals(self, agent: HealthAgent):
        ctx = _make_ctx("my blood pressure is 130/85")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "vitals"
        assert result.agent_name == "health"

    def test_run_trend(self, agent: HealthAgent):
        ctx = _make_ctx("how's my health overall?")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "trend"
        assert result.agent_name == "health"

    def test_run_appointment(self, agent: HealthAgent):
        ctx = _make_ctx("when's my next appointment?")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "appointment"
        assert result.agent_name == "health"

    def test_run_wellbeing(self, agent: HealthAgent):
        ctx = _make_ctx("remind me to take a break")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "wellbeing"
        assert result.agent_name == "health"

    def test_run_declined_for_unrelated(self, agent: HealthAgent):
        ctx = _make_ctx("what's the weather like?")
        result = agent.run(ctx)
        assert result.status == AgentStatus.DECLINED


# ---------------------------------------------------------------------------
# explain tests
# ---------------------------------------------------------------------------

class TestExplain:
    """Test the explain() method."""

    def test_explain_vitals(self, agent: HealthAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Blood pressure recorded.",
            data={"type": "vitals", "vital_type": "blood_pressure"},
        )
        explanation = agent.explain(result)
        assert "blood_pressure" in explanation.lower()

    def test_explain_trend(self, agent: HealthAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Here is your health trend.",
            data={"type": "trend", "trend_type": "weight"},
        )
        explanation = agent.explain(result)
        assert "trend" in explanation.lower()

    def test_explain_appointment(self, agent: HealthAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Appointment added.",
            data={"type": "appointment", "action": "add"},
        )
        explanation = agent.explain(result)
        assert "appointment" in explanation.lower()

    def test_explain_wellbeing(self, agent: HealthAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Break reminder set.",
            data={"type": "wellbeing", "action": "break"},
        )
        explanation = agent.explain(result)
        assert "wellbeing" in explanation.lower()

    def test_explain_fallback(self, agent: HealthAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Some health action.",
            data={"type": "unknown_type"},
        )
        explanation = agent.explain(result)
        assert explanation == "Some health action."


# ---------------------------------------------------------------------------
# Registry and collaboration tests
# ---------------------------------------------------------------------------

class TestRegistryAndCollaboration:
    """Test HealthAgent registration and collaboration flows."""

    def test_register_in_registry(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        assert "health" in registry
        assert registry.get("health") is agent

    def test_found_by_domain_health(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        health_agents = registry.by_domain("health")
        assert len(health_agents) == 1
        assert health_agents[0].name == "health"

    def test_found_by_domain_vitals(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        vitals_agents = registry.by_domain("vitals")
        assert len(vitals_agents) == 1
        assert vitals_agents[0].name == "health"

    def test_found_by_domain_doctor(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        doctor_agents = registry.by_domain("doctor")
        assert len(doctor_agents) == 1
        assert doctor_agents[0].name == "health"

    def test_found_by_domain_wellbeing(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        wb_agents = registry.by_domain("wellbeing")
        assert len(wb_agents) == 1
        assert wb_agents[0].name == "health"

    def test_candidates_for_vitals(self, agent: HealthAgent):
        registry = AgentRegistry()
        registry.register(agent)
        ctx = _make_ctx("my blood pressure is 130/85")
        candidates = registry.candidates(ctx)
        assert len(candidates) >= 1
        assert any(c.name == "health" for c in candidates)

    def test_allowed_flow_health_to_care(self):
        assert ("health", "care") in ALLOWED_FLOWS

    def test_collaboration_policy_allows_health_care(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("health", "care") is True

    def test_collaboration_policy_denies_health_safety(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("health", "safety") is False

    def test_collaboration_policy_denies_health_knowledge(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("health", "knowledge") is False


# ---------------------------------------------------------------------------
# Import smoke test
# ---------------------------------------------------------------------------

class TestImport:
    """Test that HealthAgent is importable from the agents package."""

    def test_import_from_agents_package(self):
        from anora_core.agents import HealthAgent as HA
        assert HA is HealthAgent

    def test_in_agents_all(self):
        import anora_core.agents as agents_pkg
        assert "HealthAgent" in agents_pkg.__all__
