"""Tests for H4.1 — AutomationAgent (IF-THEN rules engine)."""

from __future__ import annotations

import json
import os
import tempfile
import time

import pytest

from anora_core.smart_home.automation import (
    AutomationEngine,
    AutomationRule,
    RuleAction,
    RuleTrigger,
    parse_natural_rule,
)


# ── AutomationEngine ────────────────────────────────────────────────────

class TestAutomationEngine:
    """Tests for the automation rules engine."""

    @pytest.fixture
    def engine(self, tmp_path):
        filepath = str(tmp_path / "rules.json")
        return AutomationEngine(filepath=filepath)

    def test_add_rule(self, engine):
        rule = engine.add_rule(
            name="test_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "below", "value": 18},
            actions=[{"action_type": "smart_home", "target": "heater", "params": {"action": "turn_on"}}],
        )
        assert rule.name == "test_rule"
        assert rule.trigger.entity == "sensor.temp"
        assert len(rule.actions) == 1

    def test_add_rule_empty_name_raises(self, engine):
        with pytest.raises(ValueError, match="name"):
            engine.add_rule(name="", trigger={}, actions=[{"action_type": "test", "target": "x"}])

    def test_add_rule_no_actions_raises(self, engine):
        with pytest.raises(ValueError, match="action"):
            engine.add_rule(name="test", trigger={}, actions=[])

    def test_remove_rule(self, engine):
        engine.add_rule(
            name="to_delete",
            trigger={"trigger_type": "state", "entity": "x", "condition": "equals", "value": "y"},
            actions=[{"action_type": "test", "target": "x"}],
        )
        assert engine.remove_rule("to_delete") is True
        assert engine.get_rule("to_delete") is None

    def test_remove_nonexistent_returns_false(self, engine):
        assert engine.remove_rule("nonexistent") is False

    def test_list_rules(self, engine):
        engine.add_rule(
            name="rule1",
            trigger={"trigger_type": "state", "entity": "a", "condition": "equals", "value": "b"},
            actions=[{"action_type": "test", "target": "x"}],
        )
        engine.add_rule(
            name="rule2",
            trigger={"trigger_type": "state", "entity": "c", "condition": "equals", "value": "d"},
            actions=[{"action_type": "test", "target": "y"}],
        )
        rules = engine.list_rules()
        assert len(rules) == 2

    def test_enable_disable_rule(self, engine):
        engine.add_rule(
            name="toggle",
            trigger={"trigger_type": "state", "entity": "x", "condition": "equals", "value": "y"},
            actions=[{"action_type": "test", "target": "x"}],
        )
        assert engine.disable_rule("toggle") is True
        rule = engine.get_rule("toggle")
        assert rule.enabled is False

        assert engine.enable_rule("toggle") is True
        rule = engine.get_rule("toggle")
        assert rule.enabled is True

    def test_evaluate_triggers_matching_rule(self, engine):
        engine.add_rule(
            name="temp_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "below", "value": 18},
            actions=[{"action_type": "smart_home", "target": "heater"}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"sensor.temp": 15})
        assert len(triggered) == 1
        assert triggered[0].name == "temp_rule"

    def test_evaluate_no_trigger_when_condition_not_met(self, engine):
        engine.add_rule(
            name="temp_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "below", "value": 18},
            actions=[{"action_type": "smart_home", "target": "heater"}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"sensor.temp": 22})
        assert len(triggered) == 0

    def test_evaluate_respects_cooldown(self, engine):
        engine.add_rule(
            name="cooldown_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "below", "value": 18},
            actions=[{"action_type": "smart_home", "target": "heater"}],
            cooldown_seconds=300,
        )
        # First trigger
        triggered = engine.evaluate({"sensor.temp": 15})
        assert len(triggered) == 1

        # Second trigger within cooldown — should not fire
        triggered = engine.evaluate({"sensor.temp": 15})
        assert len(triggered) == 0

    def test_evaluate_disabled_rule_skipped(self, engine):
        engine.add_rule(
            name="disabled_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "below", "value": 18},
            actions=[{"action_type": "smart_home", "target": "heater"}],
            cooldown_seconds=0,
        )
        engine.disable_rule("disabled_rule")
        triggered = engine.evaluate({"sensor.temp": 15})
        assert len(triggered) == 0

    def test_evaluate_connectivity_trigger(self, engine):
        engine.add_rule(
            name="offline_rule",
            trigger={"trigger_type": "connectivity", "entity": "internet", "condition": "equals", "value": "false"},
            actions=[{"action_type": "voice_alert", "target": "", "params": {"message": "offline"}}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"_connectivity_online": False})
        assert len(triggered) == 1

    def test_evaluate_power_trigger(self, engine):
        engine.add_rule(
            name="battery_rule",
            trigger={"trigger_type": "power", "entity": "mains", "condition": "equals", "value": "true"},
            actions=[{"action_type": "voice_alert", "target": "", "params": {"message": "on battery"}}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"_power_on_battery": True})
        assert len(triggered) == 1

    def test_persistence(self, tmp_path):
        filepath = str(tmp_path / "rules.json")
        engine1 = AutomationEngine(filepath=filepath)
        engine1.add_rule(
            name="persist_test",
            trigger={"trigger_type": "state", "entity": "x", "condition": "equals", "value": "y"},
            actions=[{"action_type": "test", "target": "z"}],
        )

        # Load in a new engine instance
        engine2 = AutomationEngine(filepath=filepath)
        rule = engine2.get_rule("persist_test")
        assert rule is not None
        assert rule.trigger.entity == "x"

    def test_compare_above(self, engine):
        engine.add_rule(
            name="above_rule",
            trigger={"trigger_type": "state", "entity": "sensor.temp", "condition": "above", "value": 30},
            actions=[{"action_type": "test", "target": "x"}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"sensor.temp": 35})
        assert len(triggered) == 1

    def test_compare_contains(self, engine):
        engine.add_rule(
            name="contains_rule",
            trigger={"trigger_type": "state", "entity": "status", "condition": "contains", "value": "error"},
            actions=[{"action_type": "test", "target": "x"}],
            cooldown_seconds=0,
        )
        triggered = engine.evaluate({"status": "critical error detected"})
        assert len(triggered) == 1


# ── Natural language parsing ─────────────────────────────────────────────

class TestParseNaturalRule:
    """Tests for natural language rule parsing."""

    def test_parse_leave_home(self):
        result = parse_natural_rule("when I leave home, then turn off all lights")
        assert result is not None
        assert "trigger" in result
        assert "actions" in result
        assert len(result["actions"]) >= 1

    def test_parse_temperature_rule(self):
        result = parse_natural_rule("if temperature in bedroom drops below 18, then turn on heating")
        assert result is not None
        assert result["trigger"]["trigger_type"] == "state"
        assert "18" in str(result["trigger"]["value"]) or result["trigger"]["value"] == 18.0

    def test_parse_arrive_home(self):
        result = parse_natural_rule("when I arrive home, then turn on living room lights")
        assert result is not None
        assert result["trigger"]["condition"] == "equals"

    def test_parse_fails_without_when_then(self):
        result = parse_natural_rule("turn on the lights")
        assert result is None

    def test_parse_dutch_rule(self):
        result = parse_natural_rule("als ik vertrek, dan zet uit alle lichten")
        assert result is not None

    def test_parse_french_rule(self):
        result = parse_natural_rule("quand je pars, alors éteins les lumières")
        assert result is not None

    def test_parse_internet_down_rule(self):
        result = parse_natural_rule("when internet goes down, then say alert")
        assert result is not None
        assert result["trigger"]["trigger_type"] == "connectivity"

    def test_parse_power_failure_rule(self):
        result = parse_natural_rule("when power goes out, then say backup started")
        assert result is not None
        assert result["trigger"]["trigger_type"] == "power"


# ── AutomationAgent ─────────────────────────────────────────────────────

class TestAutomationAgentCanHandle:
    """Tests for AutomationAgent.can_handle()."""

    def _make_ctx(self, query: str):
        from anora_core.agents.types import AgentContext
        return AgentContext(
            user_text=query,
            normalized_query=query.lower(),
            language="english",
        )

    def test_handles_when_then_rule(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("when I leave home, then turn off lights")) is True

    def test_handles_list_rules(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("list automation rules")) is True

    def test_handles_create_rule(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("create rule")) is True

    def test_does_not_handle_weather(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("what's the weather?")) is False

    def test_does_not_handle_joke(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("tell me a joke")) is False

    def test_priority_is_9(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.capability.priority == 9

    def test_name_is_automation(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.name == "automation"

    def test_handles_dutch_rule(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("als ik vertrek, dan zet uit")) is True

    def test_handles_french_rule(self):
        from anora_core.agents.automation_agent import AutomationAgent
        agent = AutomationAgent()
        assert agent.can_handle(self._make_ctx("quand je pars, alors éteins")) is True
