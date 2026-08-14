"""Tests for CareAgent — elderly care, medication, check-ins, family hub.

Covers:
- can_handle: care phrases (trilingual), rejects unrelated queries
- plan: classifies into correct sub-domain
- execute: routes to correct module
- collaboration flows: CareAgent → SafetyAgent, CareAgent → MemoryAgent
- registration in AgentRegistry
"""

from __future__ import annotations

import pytest

from anora_core.agents.care_agent import (
    CareAgent,
    _ALL_CARE_KEYWORDS,
    _CHECKIN_KEYWORDS,
    _CHORE_KEYWORDS,
    _FAMILY_KEYWORDS,
    _HELP_KEYWORDS,
    _MEDICATION_KEYWORDS,
    _PLAN_CHECKIN,
    _PLAN_CHORE,
    _PLAN_FAMILY,
    _PLAN_HELP,
    _PLAN_MEDICATION,
    _PLAN_SHOPPING,
    _SHOPPING_KEYWORDS,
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
def agent() -> CareAgent:
    """Return a CareAgent with no-op audit and no managers."""
    return CareAgent(cfg={}, audit_fn=_noop_audit)


# ---------------------------------------------------------------------------
# Metadata tests
# ---------------------------------------------------------------------------

class TestCareAgentMetadata:
    """Test agent name, capability, and priority."""

    def test_name(self, agent: CareAgent):
        assert agent.name == "care"

    def test_capability_domains(self, agent: CareAgent):
        cap = agent.capability
        assert isinstance(cap, AgentCapability)
        assert "care" in cap.domains
        assert "checkin" in cap.domains
        assert "medication" in cap.domains
        assert "family" in cap.domains

    def test_priority(self, agent: CareAgent):
        assert agent.capability.priority == 5


# ---------------------------------------------------------------------------
# can_handle — trilingual care phrases
# ---------------------------------------------------------------------------

class TestCanHandle:
    """Test that CareAgent handles care-domain phrases in EN/NL/FR."""

    # ── English ──

    @pytest.mark.parametrize("phrase", [
        "I took my pills",
        "add medication metformin at 8am",
        "list medications",
        "medication status",
        "remove medication aspirin",
    ])
    def test_handles_medication_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "set check-in for oma at 9am",
        "I'm fine",
        "I'm here",
        "daily check",
    ])
    def test_handles_checkin_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "tell mama I'll be late",
        "read my messages",
        "any messages for me?",
        "leave a message for papa",
    ])
    def test_handles_family_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "add milk to the shopping list",
        "what's on the shopping list",
        "clear the shopping list",
    ])
    def test_handles_shopping_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "assign chore to Lucas",
        "chore done",
        "who has something today",
        "family today",
    ])
    def test_handles_chore_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "I fell",
        "I fell down",
        "I can't get up",
        "I cannot get up",
    ])
    def test_handles_help_en(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    # ── Dutch ──

    @pytest.mark.parametrize("phrase", [
        "medicijnen genomen",
        "ik heb mijn pillen genomen",
        "medicijnen lijst",
        "medicijn status",
        "medicijn verwijderen",
    ])
    def test_handles_medication_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "ik ben er",
        "hier ben ik",
        "goed",
        "stel check-in in",
    ])
    def test_handles_checkin_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "zeg tegen mama dat ik laat ben",
        "lees mijn berichten",
        "heb ik berichten",
    ])
    def test_handles_family_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "voeg toe aan boodschappenlijst melk",
        "toon boodschappenlijst",
        "leeg de boodschappenlijst",
    ])
    def test_handles_shopping_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "klusje toewijzen",
        "klusje gedaan",
        "wie heeft er iets vandaag",
    ])
    def test_handles_chore_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "ik ben gevallen",
        "ik kan niet opstaan",
        "ik kan niet overeind komen",
    ])
    def test_handles_help_nl(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    # ── French ──

    @pytest.mark.parametrize("phrase", [
        "j'ai pris mes médicaments",
        "ajouter médicament",
        "liste médicaments",
        "statut médicament",
        "supprimer médicament",
    ])
    def test_handles_medication_fr(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "ça va",
        "je suis là",
        "je vais bien",
        "contrôle quotidien",
    ])
    def test_handles_checkin_fr(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "dis à maman que je serai en retard",
        "lire mes messages",
        "ai-je des messages",
    ])
    def test_handles_family_fr(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "ajouter à la liste de courses du lait",
        "afficher liste de courses",
        "vider la liste de courses",
    ])
    def test_handles_shopping_fr(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "assigner corvée",
        "corvée faite",
        "qui a quelque chose aujourd'hui",
    ])
    def test_handles_chore_fr(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is True

    @pytest.mark.parametrize("phrase", [
        "je suis tombé",
        "je suis tombée",
        "je ne peux pas me lever",
    ])
    def test_handles_help_fr(self, agent: CareAgent, phrase: str):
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
        "I smell gas",
        "search the web for python tutorials",
        "set a timer for 5 minutes",
        "who is the president of Belgium?",
        "calculate 2 plus 2",
        "",
        "   ",
    ])
    def test_does_not_handle_unrelated(self, agent: CareAgent, phrase: str):
        ctx = _make_ctx(phrase)
        assert agent.can_handle(ctx) is False

    def test_empty_text_rejected(self, agent: CareAgent):
        ctx = _make_ctx("")
        assert agent.can_handle(ctx) is False

    def test_whitespace_only_rejected(self, agent: CareAgent):
        ctx = _make_ctx("   ")
        assert agent.can_handle(ctx) is False


# ---------------------------------------------------------------------------
# plan — classification tests
# ---------------------------------------------------------------------------

class TestPlan:
    """Test that plan() classifies into the correct sub-domain."""

    def test_plan_help(self, agent: CareAgent):
        ctx = _make_ctx("I fell down and I can't get up")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_HELP) is True

    def test_plan_medication_taken(self, agent: CareAgent):
        ctx = _make_ctx("I took my pills this morning")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_MEDICATION) is True

    def test_plan_medication_add(self, agent: CareAgent):
        ctx = _make_ctx("add medication metformin at 8am and 8pm")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_MEDICATION) is True

    def test_plan_medication_list(self, agent: CareAgent):
        ctx = _make_ctx("list medications")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_MEDICATION) is True

    def test_plan_checkin_response(self, agent: CareAgent):
        ctx = _make_ctx("I'm fine, thank you")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHECKIN) is True

    def test_plan_checkin_set(self, agent: CareAgent):
        ctx = _make_ctx("set check-in for oma at 9am")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHECKIN) is True

    def test_plan_family_send(self, agent: CareAgent):
        ctx = _make_ctx("tell mama I'll be late tonight")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_FAMILY) is True

    def test_plan_family_read(self, agent: CareAgent):
        ctx = _make_ctx("read my messages please")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_FAMILY) is True

    def test_plan_shopping_add(self, agent: CareAgent):
        ctx = _make_ctx("add milk to the shopping list")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_SHOPPING) is True

    def test_plan_shopping_show(self, agent: CareAgent):
        ctx = _make_ctx("what's on the shopping list?")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_SHOPPING) is True

    def test_plan_chore_assign(self, agent: CareAgent):
        ctx = _make_ctx("assign chore to Lucas: take out the trash")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHORE) is True

    def test_plan_chore_done(self, agent: CareAgent):
        ctx = _make_ctx("chore done, I took out the trash")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHORE) is True

    def test_plan_chore_overview(self, agent: CareAgent):
        ctx = _make_ctx("who has something today?")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHORE) is True

    def test_plan_none_for_unrelated(self, agent: CareAgent):
        ctx = _make_ctx("what's the weather like?")
        plan = agent.plan(ctx)
        assert plan is None

    # ── Dutch plan classification ──

    def test_plan_medication_nl(self, agent: CareAgent):
        ctx = _make_ctx("ik heb mijn medicijnen genomen")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_MEDICATION) is True

    def test_plan_checkin_nl(self, agent: CareAgent):
        ctx = _make_ctx("ik ben er, alles goed")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHECKIN) is True

    def test_plan_help_nl(self, agent: CareAgent):
        ctx = _make_ctx("ik ben gevallen en ik kan niet opstaan")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_HELP) is True

    # ── French plan classification ──

    def test_plan_medication_fr(self, agent: CareAgent):
        ctx = _make_ctx("j'ai pris mes médicaments ce matin")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_MEDICATION) is True

    def test_plan_checkin_fr(self, agent: CareAgent):
        ctx = _make_ctx("ça va bien, merci")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_CHECKIN) is True

    def test_plan_help_fr(self, agent: CareAgent):
        ctx = _make_ctx("je suis tombé et je ne peux pas me lever")
        plan = agent.plan(ctx)
        assert plan is not None
        assert plan.get(_PLAN_HELP) is True


# ---------------------------------------------------------------------------
# execute — routing tests
# ---------------------------------------------------------------------------

class TestExecute:
    """Test that execute() routes to the correct sub-module."""

    def test_execute_medication_taken(self, agent: CareAgent):
        ctx = _make_ctx("I took my pills")
        plan = {_PLAN_MEDICATION: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.data["action"] == "taken"
        assert "care-medication" in result.sources

    def test_execute_medication_add(self, agent: CareAgent):
        ctx = _make_ctx("add medication metformin at 8am")
        plan = {_PLAN_MEDICATION: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.data["action"] == "add"

    def test_execute_medication_remove(self, agent: CareAgent):
        ctx = _make_ctx("remove medication aspirin")
        plan = {_PLAN_MEDICATION: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.data["action"] == "remove"

    def test_execute_medication_status(self, agent: CareAgent):
        ctx = _make_ctx("medication status please")
        plan = {_PLAN_MEDICATION: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.data["action"] == "status"

    def test_execute_medication_list(self, agent: CareAgent):
        ctx = _make_ctx("list my medications")
        plan = {_PLAN_MEDICATION: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.data["action"] == "list"

    def test_execute_checkin_response(self, agent: CareAgent):
        ctx = _make_ctx("I'm fine, thank you")
        plan = {_PLAN_CHECKIN: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "checkin"
        assert result.data["action"] == "response"
        assert "care-checkin" in result.sources

    def test_execute_checkin_set(self, agent: CareAgent):
        ctx = _make_ctx("set check-in for oma at 9am")
        plan = {_PLAN_CHECKIN: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "checkin"
        assert result.data["action"] == "set"

    def test_execute_checkin_remove(self, agent: CareAgent):
        ctx = _make_ctx("remove check-in for oma")
        plan = {_PLAN_CHECKIN: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "checkin"
        assert result.data["action"] == "remove"

    def test_execute_family_send(self, agent: CareAgent):
        ctx = _make_ctx("tell mama I'll be late")
        plan = {_PLAN_FAMILY: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "family"
        assert result.data["action"] == "send"
        assert "care-family" in result.sources

    def test_execute_family_read(self, agent: CareAgent):
        ctx = _make_ctx("read my messages")
        plan = {_PLAN_FAMILY: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "family"
        assert result.data["action"] == "read"

    def test_execute_shopping_add(self, agent: CareAgent):
        ctx = _make_ctx("add milk to the shopping list")
        plan = {_PLAN_SHOPPING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "shopping"
        assert result.data["action"] == "add"
        assert "care-shopping" in result.sources

    def test_execute_shopping_show(self, agent: CareAgent):
        ctx = _make_ctx("show shopping list")
        plan = {_PLAN_SHOPPING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "shopping"
        assert result.data["action"] == "show"

    def test_execute_shopping_clear(self, agent: CareAgent):
        ctx = _make_ctx("clear the shopping list")
        plan = {_PLAN_SHOPPING: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "shopping"
        assert result.data["action"] == "clear"

    def test_execute_chore_assign(self, agent: CareAgent):
        ctx = _make_ctx("assign chore to Lucas")
        plan = {_PLAN_CHORE: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "chore"
        assert result.data["action"] == "assign"
        assert "care-chore" in result.sources

    def test_execute_chore_complete(self, agent: CareAgent):
        ctx = _make_ctx("chore done, I took out the trash")
        plan = {_PLAN_CHORE: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "chore"
        assert result.data["action"] == "complete"

    def test_execute_chore_overview(self, agent: CareAgent):
        ctx = _make_ctx("who has something today?")
        plan = {_PLAN_CHORE: True}
        result = agent.execute(ctx, plan)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "chore"
        assert result.data["action"] == "overview"

    def test_execute_help_fallback(self, agent: CareAgent):
        """Help request without collaboration falls back to direct handler."""
        ctx = _make_ctx("I fell down")
        plan = {_PLAN_HELP: True}
        result = agent.execute(ctx, plan)
        # Should succeed via direct fall_detection handler
        assert result.status in (AgentStatus.SUCCESS, AgentStatus.PARTIAL)
        assert "help" in (result.data.get("type", "") or "")

    def test_execute_no_plan_declines(self, agent: CareAgent):
        ctx = _make_ctx("random text")
        result = agent.execute(ctx, None)
        assert result.status == AgentStatus.DECLINED

    def test_execute_empty_plan_declines(self, agent: CareAgent):
        ctx = _make_ctx("random text")
        result = agent.execute(ctx, {})
        assert result.status == AgentStatus.DECLINED


# ---------------------------------------------------------------------------
# Full lifecycle (run) tests
# ---------------------------------------------------------------------------

class TestRunLifecycle:
    """Test the full run() lifecycle: can_handle → plan → execute."""

    def test_run_medication(self, agent: CareAgent):
        ctx = _make_ctx("I took my pills this morning")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "medication"
        assert result.agent_name == "care"

    def test_run_checkin(self, agent: CareAgent):
        ctx = _make_ctx("I'm fine, everything is good")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "checkin"
        assert result.agent_name == "care"

    def test_run_family(self, agent: CareAgent):
        ctx = _make_ctx("tell mama I'll be home at 6")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "family"
        assert result.agent_name == "care"

    def test_run_shopping(self, agent: CareAgent):
        ctx = _make_ctx("add bread to the shopping list")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "shopping"
        assert result.agent_name == "care"

    def test_run_chore(self, agent: CareAgent):
        ctx = _make_ctx("who has something today?")
        result = agent.run(ctx)
        assert result.status == AgentStatus.SUCCESS
        assert result.data["type"] == "chore"
        assert result.agent_name == "care"

    def test_run_declined_for_unrelated(self, agent: CareAgent):
        ctx = _make_ctx("what's the weather like?")
        result = agent.run(ctx)
        assert result.status == AgentStatus.DECLINED


# ---------------------------------------------------------------------------
# explain tests
# ---------------------------------------------------------------------------

class TestExplain:
    """Test the explain() method."""

    def test_explain_medication(self, agent: CareAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Medication acknowledged.",
            data={"type": "medication", "action": "taken"},
        )
        explanation = agent.explain(result)
        assert "medication" in explanation.lower()

    def test_explain_checkin(self, agent: CareAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Check-in recorded.",
            data={"type": "checkin", "action": "response"},
        )
        explanation = agent.explain(result)
        assert "check-in" in explanation.lower()

    def test_explain_help(self, agent: CareAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Help is on the way.",
            data={"type": "help"},
        )
        explanation = agent.explain(result)
        assert "help" in explanation.lower() or "fall" in explanation.lower()

    def test_explain_fallback(self, agent: CareAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Some care action.",
            data={"type": "unknown_type"},
        )
        explanation = agent.explain(result)
        assert explanation == "Some care action."


# ---------------------------------------------------------------------------
# Registry and collaboration tests
# ---------------------------------------------------------------------------

class TestRegistryAndCollaboration:
    """Test CareAgent registration and collaboration flows."""

    def test_register_in_registry(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        assert "care" in registry
        assert registry.get("care") is agent

    def test_found_by_domain(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        care_agents = registry.by_domain("care")
        assert len(care_agents) == 1
        assert care_agents[0].name == "care"

    def test_found_by_medication_domain(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        med_agents = registry.by_domain("medication")
        assert len(med_agents) == 1
        assert med_agents[0].name == "care"

    def test_found_by_checkin_domain(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        checkin_agents = registry.by_domain("checkin")
        assert len(checkin_agents) == 1
        assert checkin_agents[0].name == "care"

    def test_found_by_family_domain(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        family_agents = registry.by_domain("family")
        assert len(family_agents) == 1
        assert family_agents[0].name == "care"

    def test_candidates_for_medication(self, agent: CareAgent):
        registry = AgentRegistry()
        registry.register(agent)
        ctx = _make_ctx("I took my pills")
        candidates = registry.candidates(ctx)
        assert len(candidates) >= 1
        assert any(c.name == "care" for c in candidates)

    def test_allowed_flow_care_to_safety(self):
        assert ("care", "safety") in ALLOWED_FLOWS

    def test_allowed_flow_care_to_memory(self):
        assert ("care", "memory") in ALLOWED_FLOWS

    def test_collaboration_policy_allows_care_safety(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("care", "safety") is True

    def test_collaboration_policy_allows_care_memory(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("care", "memory") is True

    def test_collaboration_policy_denies_care_knowledge(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("care", "knowledge") is False

    def test_collaboration_policy_denies_care_network(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("care", "network") is False


# ---------------------------------------------------------------------------
# Import smoke test
# ---------------------------------------------------------------------------

class TestImport:
    """Test that CareAgent is importable from the agents package."""

    def test_import_from_agents_package(self):
        from anora_core.agents import CareAgent as CA
        assert CA is CareAgent

    def test_in_agents_all(self):
        import anora_core.agents as agents_pkg
        assert "CareAgent" in agents_pkg.__all__
