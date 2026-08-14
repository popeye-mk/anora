"""Tests for anti-collision rules in the skill registry and domain agents.

Verifies that overlapping trigger words between domain pairs are routed
to the correct skill/agent based on context-aware disambiguation rules.

Collision pairs tested:
  Safety  vs Care       — fall/help phrases → safety first
  Care    vs Health     — medication vs vitals context
  Knowledge vs Memory   — "what do you know" vs recall
  Network vs Safety     — "security scan" vs scam check
  SmartHome vs Workflow — "routine" ownership
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

import pytest

from anora_core.skill_registry import (
    SKILL_PRIORITY,
    SkillRegistry,
    _ANTI_COLLISION_RULES,
)


# ---------------------------------------------------------------------------
# Helpers — build a minimal registry with skills from collision-prone domains
# ---------------------------------------------------------------------------

def _noop(args, speaker):
    """Dummy skill function."""
    pass


def _build_collision_registry() -> SkillRegistry:
    """Build a SkillRegistry with skills from all collision-prone domains."""
    reg = SkillRegistry()

    # Safety domain
    reg.register("emergency_gas", _noop, ["i smell gas", "gas leak"])
    reg.register("emergency_fire", _noop, ["there is a fire", "fire"])
    reg.register("emergency_medical", _noop, [
        "call for help", "medical emergency", "call an ambulance",
        "i need help", "someone is hurt",
    ])
    reg.register("help_request", _noop, [
        "I fell", "I fell down", "I've fallen", "I can't get up",
        "ik ben gevallen", "je suis tombé",
    ])
    reg.register("is_this_a_scam", _noop, [
        "is this a scam", "scam check", "is this phishing",
        "check for scam",
    ])

    # Care domain
    reg.register("medication_add", _noop, [
        "add medication", "set medication", "medication reminder",
    ])
    reg.register("medication_taken", _noop, [
        "I took my pills", "medication taken", "pills taken",
    ])
    reg.register("medication_list", _noop, [
        "list medications", "my medications", "show medications",
    ])
    reg.register("medication_status", _noop, [
        "medication status", "medication compliance",
    ])
    reg.register("leave_message", _noop, [
        "tell mama", "leave a message", "send message",
    ])
    reg.register("shopping_list_add", _noop, [
        "add to shopping list", "shopping list add",
    ])

    # Health domain
    reg.register("log_vital", _noop, [
        "my blood pressure is", "blood pressure", "heart rate",
        "glucose", "blood sugar",
    ])
    reg.register("vital_history", _noop, [
        "blood pressure trend", "weight trend", "vital history",
    ])
    reg.register("log_weight", _noop, [
        "I weigh", "my weight is", "log weight",
    ])
    reg.register("add_appointment", _noop, [
        "add appointment", "doctor appointment", "dentist appointment",
    ])
    reg.register("take_a_break", _noop, [
        "take a break", "break reminder",
    ])

    # Memory domain
    reg.register("remember", _noop, [
        "remember this", "remember that", "save", "store",
    ])
    reg.register("recall", _noop, [
        "do you remember", "what do you remember",
        "do you know", "what is my",
    ])
    reg.register("knowabout", _noop, [
        "what do you know about", "knowledge about",
    ])
    reg.register("whois", _noop, [
        "who am i", "what do you know about me",
    ])
    reg.register("learn", _noop, [
        "teach", "learn that",
    ])
    reg.register("memory", _noop, [
        "what do you know", "my memory", "show memory",
    ])

    # Network domain
    reg.register("check_network_threats", _noop, [
        "check threats", "security scan", "run security scan",
        "suspicious connections", "threat scan",
    ])
    reg.register("network_devices", _noop, [
        "network devices", "scan network", "network scan",
    ])
    reg.register("connectivity_status", _noop, [
        "internet status", "is the internet working",
    ])

    # SmartHome domain
    reg.register("lights_on", _noop, ["turn on", "switch on"])
    reg.register("lights_off", _noop, ["turn off", "switch off"])
    reg.register("set_temperature", _noop, [
        "set thermostat", "set temperature",
    ])
    reg.register("routine_create", _noop, [
        "create routine", "new routine", "add routine",
    ])
    reg.register("routine_run", _noop, [
        "run routine", "start routine",
    ])
    reg.register("routine_template", _noop, [
        "bedtime routine", "morning routine",
    ])

    # Workflow domain
    reg.register("taskadd", _noop, [
        "add task", "new task", "create task",
    ])
    reg.register("tasks", _noop, [
        "my tasks", "todo list", "show tasks",
    ])
    reg.register("remind", _noop, [
        "remind me", "set reminder",
    ])

    # Knowledge domain
    reg.register("ask", _noop, [
        "question", "tell me about", "i have a question",
    ])

    return reg


# ---------------------------------------------------------------------------
# Test: Anti-collision rules data structure
# ---------------------------------------------------------------------------


class TestAntiCollisionRulesStructure:
    """Verify the anti-collision rules are well-formed."""

    def test_rules_are_non_empty(self):
        assert len(_ANTI_COLLISION_RULES) > 0

    def test_each_rule_has_three_elements(self):
        for i, rule in enumerate(_ANTI_COLLISION_RULES):
            assert len(rule) == 3, f"Rule {i} has {len(rule)} elements, expected 3"

    def test_each_rule_has_compiled_regex(self):
        for i, (pattern, preferred, rejected) in enumerate(_ANTI_COLLISION_RULES):
            assert hasattr(pattern, "search"), (
                f"Rule {i}: first element must be a compiled regex"
            )

    def test_priority_dict_is_non_empty(self):
        assert len(SKILL_PRIORITY) > 0

    def test_priority_values_are_ints(self):
        for skill, prio in SKILL_PRIORITY.items():
            assert isinstance(prio, int), f"{skill} priority is {type(prio)}, expected int"


# ---------------------------------------------------------------------------
# Test: Safety vs Care collision
# ---------------------------------------------------------------------------


class TestSafetyVsCare:
    """Fall/help phrases must route to safety (help_request), not care."""

    @pytest.fixture()
    def reg(self):
        return _build_collision_registry()

    def test_i_fell_routes_to_help_request(self, reg):
        skill, _ = reg.resolve("I fell")
        assert skill == "help_request"

    def test_i_cant_get_up_routes_to_help_request(self, reg):
        skill, _ = reg.resolve("I can't get up")
        assert skill == "help_request"

    def test_ik_ben_gevallen_routes_to_help_request(self, reg):
        skill, _ = reg.resolve("ik ben gevallen")
        assert skill == "help_request"

    def test_je_suis_tombe_routes_to_help_request(self, reg):
        skill, _ = reg.resolve("je suis tombé")
        assert skill == "help_request"

    def test_gas_leak_routes_to_emergency(self, reg):
        skill, _ = reg.resolve("i smell gas")
        assert skill == "emergency_gas"

    def test_fire_routes_to_emergency(self, reg):
        skill, _ = reg.resolve("there is a fire")
        assert skill == "emergency_fire"

    def test_safety_priority_higher_than_care(self):
        """Safety skills must have lower priority number (= higher priority)."""
        for safety_skill in ("emergency_gas", "emergency_fire", "emergency_medical", "help_request"):
            for care_skill in ("medication_add", "medication_taken", "leave_message"):
                assert SKILL_PRIORITY.get(safety_skill, 99) < SKILL_PRIORITY.get(care_skill, 99), (
                    f"{safety_skill} should have higher priority than {care_skill}"
                )


# ---------------------------------------------------------------------------
# Test: Care vs Health collision
# ---------------------------------------------------------------------------


class TestCareVsHealth:
    """Medication phrases → care; vitals phrases → health."""

    @pytest.fixture()
    def reg(self):
        return _build_collision_registry()

    def test_took_my_pills_routes_to_care(self, reg):
        skill, _ = reg.resolve("I took my pills")
        assert skill == "medication_taken"

    def test_medication_status_routes_to_care(self, reg):
        skill, _ = reg.resolve("medication status")
        assert skill == "medication_status"

    def test_blood_pressure_routes_to_health(self, reg):
        skill, _ = reg.resolve("my blood pressure is 130/85")
        assert skill == "log_vital"

    def test_heart_rate_routes_to_health(self, reg):
        skill, _ = reg.resolve("heart rate 72 bpm")
        assert skill == "log_vital"

    def test_glucose_routes_to_health(self, reg):
        skill, _ = reg.resolve("glucose 120 mg/dl")
        assert skill == "log_vital"

    def test_doctor_appointment_routes_to_health(self, reg):
        skill, _ = reg.resolve("doctor appointment on March 15")
        assert skill == "add_appointment"

    def test_add_medication_routes_to_care(self, reg):
        skill, _ = reg.resolve("add medication metformin at 8am")
        assert skill == "medication_add"

    def test_care_priority_higher_than_health(self):
        """Care skills must have lower priority number than health skills."""
        for care_skill in ("medication_add", "medication_taken"):
            for health_skill in ("log_vital", "vital_history", "add_appointment"):
                assert SKILL_PRIORITY.get(care_skill, 99) < SKILL_PRIORITY.get(health_skill, 99), (
                    f"{care_skill} should have higher priority than {health_skill}"
                )


# ---------------------------------------------------------------------------
# Test: Knowledge vs Memory collision
# ---------------------------------------------------------------------------


class TestKnowledgeVsMemory:
    """Memory queries → memory skills; general questions → knowledge."""

    @pytest.fixture()
    def reg(self):
        return _build_collision_registry()

    def test_what_do_you_know_about_me_routes_to_whois(self, reg):
        skill, _ = reg.resolve("what do you know about me")
        assert skill == "whois"

    def test_who_am_i_routes_to_whois(self, reg):
        skill, _ = reg.resolve("who am i")
        assert skill == "whois"

    def test_what_do_you_know_about_topic_routes_to_knowabout(self, reg):
        skill, _ = reg.resolve("what do you know about Brussels")
        assert skill == "knowabout"

    def test_do_you_remember_routes_to_recall(self, reg):
        skill, _ = reg.resolve("do you remember my birthday")
        assert skill == "recall"

    def test_remember_that_routes_to_remember(self, reg):
        skill, _ = reg.resolve("remember that my name is Alice")
        assert skill == "remember"

    def test_memory_priority_higher_than_knowledge(self):
        """Memory skills must have lower priority number than knowledge skills."""
        for mem_skill in ("remember", "recall", "knowabout", "whois"):
            for know_skill in ("ask", "define", "news"):
                assert SKILL_PRIORITY.get(mem_skill, 99) < SKILL_PRIORITY.get(know_skill, 99), (
                    f"{mem_skill} should have higher priority than {know_skill}"
                )


# ---------------------------------------------------------------------------
# Test: Network vs Safety collision
# ---------------------------------------------------------------------------


class TestNetworkVsSafety:
    """Security scans → network; scam checks → safety."""

    @pytest.fixture()
    def reg(self):
        return _build_collision_registry()

    def test_security_scan_routes_to_network(self, reg):
        skill, _ = reg.resolve("run security scan")
        assert skill == "check_network_threats"

    def test_threat_scan_routes_to_network(self, reg):
        skill, _ = reg.resolve("threat scan")
        assert skill == "check_network_threats"

    def test_is_this_a_scam_routes_to_safety(self, reg):
        skill, _ = reg.resolve("is this a scam")
        assert skill == "is_this_a_scam"

    def test_scam_check_routes_to_safety(self, reg):
        skill, _ = reg.resolve("scam check")
        assert skill == "is_this_a_scam"

    def test_scam_priority_higher_than_network(self):
        """Scam skills must have lower priority number than network skills."""
        assert SKILL_PRIORITY.get("is_this_a_scam", 99) < SKILL_PRIORITY.get("check_network_threats", 99)


# ---------------------------------------------------------------------------
# Test: SmartHome vs Workflow collision
# ---------------------------------------------------------------------------


class TestSmartHomeVsWorkflow:
    """Routine commands → smart_home; task/reminder commands → workflow."""

    @pytest.fixture()
    def reg(self):
        return _build_collision_registry()

    def test_create_routine_routes_to_smart_home(self, reg):
        skill, _ = reg.resolve("create routine")
        assert skill == "routine_create"

    def test_bedtime_routine_routes_to_smart_home(self, reg):
        skill, _ = reg.resolve("bedtime routine")
        assert skill == "routine_template"

    def test_run_routine_routes_to_smart_home(self, reg):
        skill, _ = reg.resolve("run routine goodnight")
        assert skill == "routine_run"

    def test_add_task_routes_to_workflow(self, reg):
        skill, _ = reg.resolve("add task buy groceries")
        assert skill == "taskadd"

    def test_remind_me_routes_to_workflow(self, reg):
        skill, _ = reg.resolve("remind me to call the doctor")
        assert skill == "remind"

    def test_my_tasks_routes_to_workflow(self, reg):
        skill, _ = reg.resolve("my tasks")
        assert skill == "tasks"


# ---------------------------------------------------------------------------
# Test: Anti-collision static method
# ---------------------------------------------------------------------------


class TestApplyAntiCollision:
    """Test the _apply_anti_collision static method directly."""

    def test_returns_candidate_when_no_rule_matches(self):
        result = SkillRegistry._apply_anti_collision(
            "hello world", "taskadd",
        )
        assert result == "taskadd"

    def test_returns_none_for_none_candidate(self):
        result = SkillRegistry._apply_anti_collision(
            "hello world", None,
        )
        assert result is None

    def test_overrides_scam_to_network_for_security_scan(self):
        result = SkillRegistry._apply_anti_collision(
            "run security scan on my network", "is_this_a_scam",
        )
        assert result == "check_network_threats"

    def test_overrides_network_to_scam_for_phishing(self):
        result = SkillRegistry._apply_anti_collision(
            "is this a scam message I received", "check_network_threats",
        )
        assert result == "is_this_a_scam"


# ---------------------------------------------------------------------------
# Test: Priority ordering
# ---------------------------------------------------------------------------


class TestPriorityOrdering:
    """Test the _pick_by_priority static method."""

    def test_safety_beats_care(self):
        result = SkillRegistry._pick_by_priority("emergency_gas", "medication_add")
        assert result == "emergency_gas"

    def test_care_beats_health(self):
        result = SkillRegistry._pick_by_priority("medication_add", "log_vital")
        assert result == "medication_add"

    def test_memory_beats_knowledge(self):
        result = SkillRegistry._pick_by_priority("recall", "ask")
        assert result == "recall"

    def test_scam_beats_network(self):
        result = SkillRegistry._pick_by_priority("is_this_a_scam", "check_network_threats")
        assert result == "is_this_a_scam"

    def test_smart_home_beats_workflow(self):
        result = SkillRegistry._pick_by_priority("lights_on", "taskadd")
        assert result == "lights_on"

    def test_unknown_skills_get_default_priority(self):
        # Both unknown → alphabetical (lower priority number wins, both get 40)
        result = SkillRegistry._pick_by_priority("unknown_a", "unknown_b")
        assert result == "unknown_a"  # first arg wins on tie


# ---------------------------------------------------------------------------
# Test: Agent-level anti-collision (reject prefixes)
# ---------------------------------------------------------------------------


class TestAgentRejectPrefixes:
    """Verify that agent can_handle() rejects collision-prone phrases."""

    def _make_ctx(self, text: str):
        """Build a minimal AgentContext-like object for testing."""
        from anora_core.agents.types import AgentContext
        return AgentContext(
            user_text=text,
            language="en",
        )

    def test_care_agent_rejects_blood_pressure(self):
        from anora_core.agents.care_agent import CareAgent
        agent = CareAgent(cfg={}, audit_fn=lambda *a, **kw: None)
        ctx = self._make_ctx("my blood pressure is 130/85")
        assert agent.can_handle(ctx) is False

    def test_care_agent_accepts_medication(self):
        from anora_core.agents.care_agent import CareAgent
        agent = CareAgent(cfg={}, audit_fn=lambda *a, **kw: None)
        ctx = self._make_ctx("I took my pills")
        assert agent.can_handle(ctx) is True

    def test_health_agent_rejects_medication_taken(self):
        from anora_core.agents.health_agent import HealthAgent
        agent = HealthAgent(cfg={}, audit_fn=lambda *a, **kw: None)
        ctx = self._make_ctx("took my pills this morning")
        assert agent.can_handle(ctx) is False

    def test_health_agent_accepts_blood_pressure(self):
        from anora_core.agents.health_agent import HealthAgent
        agent = HealthAgent(cfg={}, audit_fn=lambda *a, **kw: None)
        ctx = self._make_ctx("my blood pressure is 130/85")
        assert agent.can_handle(ctx) is True

    def test_health_agent_rejects_thermostat_temperature(self):
        from anora_core.agents.health_agent import HealthAgent
        agent = HealthAgent(cfg={}, audit_fn=lambda *a, **kw: None)
        ctx = self._make_ctx("set thermostat to 21 degrees")
        assert agent.can_handle(ctx) is False
