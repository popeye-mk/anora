"""IF-THEN automation rules engine (H4.1).

Provides a simple rules engine for home automation. Rules consist of
a trigger condition and one or more actions to execute when the
condition is met.

Classes
-------
AutomationRule
    A single IF-THEN rule.
AutomationEngine
    Manages and evaluates automation rules.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anora_core.utils import load_json, save_json

logger = logging.getLogger(__name__)


@dataclass
class RuleTrigger:
    """Trigger condition for an automation rule.

    Attributes
    ----------
    trigger_type : str
        Type of trigger: ``"state"``, ``"time"``, ``"event"``,
        ``"connectivity"``, ``"power"``.
    entity : str
        Entity or source to watch (e.g. ``"sensor.temperature_bedroom"``).
    condition : str
        Comparison operator: ``"equals"``, ``"above"``, ``"below"``,
        ``"contains"``, ``"changes_to"``.
    value : Any
        Threshold or target value.
    """
    trigger_type: str = "state"
    entity: str = ""
    condition: str = "equals"
    value: Any = None


@dataclass
class RuleAction:
    """Action to execute when a rule triggers.

    Attributes
    ----------
    action_type : str
        Type of action: ``"smart_home"``, ``"voice_alert"``,
        ``"routine"``, ``"skill"``, ``"email_alert"``.
    target : str
        Target entity or skill name.
    params : dict
        Additional parameters for the action.
    """
    action_type: str = "smart_home"
    target: str = ""
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AutomationRule:
    """A single IF-THEN automation rule.

    Attributes
    ----------
    name : str
        Human-friendly rule name.
    trigger : RuleTrigger
        The IF condition.
    actions : list[RuleAction]
        The THEN actions.
    enabled : bool
        Whether the rule is active.
    created_at : float
        Unix timestamp of creation.
    last_triggered : float
        Unix timestamp of last trigger (0 if never).
    cooldown_seconds : float
        Minimum seconds between triggers (default 300 = 5 min).
    """
    name: str = ""
    trigger: RuleTrigger = field(default_factory=RuleTrigger)
    actions: List[RuleAction] = field(default_factory=list)
    enabled: bool = True
    created_at: float = 0.0
    last_triggered: float = 0.0
    cooldown_seconds: float = 300.0


class AutomationEngine:
    """Manages and evaluates IF-THEN automation rules.

    Parameters
    ----------
    filepath : str
        Path to the JSON persistence file.
    """

    def __init__(self, filepath: str = "data/runtime/automation_rules.json") -> None:
        self._filepath = filepath
        self._rules: Dict[str, AutomationRule] = {}
        self._load()

    # ── Public API ────────────────────────────────────────────────

    def add_rule(
        self,
        name: str,
        trigger: Dict[str, Any],
        actions: List[Dict[str, Any]],
        cooldown_seconds: float = 300.0,
    ) -> AutomationRule:
        """Create or update an automation rule.

        Parameters
        ----------
        name : str
            Rule name (stored lower-cased).
        trigger : dict
            Trigger definition with keys matching :class:`RuleTrigger`.
        actions : list[dict]
            Action definitions with keys matching :class:`RuleAction`.
        cooldown_seconds : float
            Minimum seconds between triggers.

        Returns
        -------
        AutomationRule
            The created rule.

        Raises
        ------
        ValueError
            If name is empty or no actions provided.
        """
        if not name or not name.strip():
            raise ValueError("Rule name must not be empty")
        if not actions:
            raise ValueError("Rule must have at least one action")

        key = name.strip().lower()
        rule = AutomationRule(
            name=key,
            trigger=RuleTrigger(**trigger),
            actions=[RuleAction(**a) for a in actions],
            enabled=True,
            created_at=time.time(),
            cooldown_seconds=cooldown_seconds,
        )
        self._rules[key] = rule
        self._save()
        logger.info("Automation rule created: %s", key)
        return rule

    def remove_rule(self, name: str) -> bool:
        """Remove a rule by name.

        Returns ``True`` if the rule existed and was removed.
        """
        key = name.strip().lower()
        if key in self._rules:
            del self._rules[key]
            self._save()
            logger.info("Automation rule removed: %s", key)
            return True
        return False

    def enable_rule(self, name: str) -> bool:
        """Enable a rule. Returns ``True`` if found."""
        key = name.strip().lower()
        rule = self._rules.get(key)
        if rule:
            rule.enabled = True
            self._save()
            return True
        return False

    def disable_rule(self, name: str) -> bool:
        """Disable a rule. Returns ``True`` if found."""
        key = name.strip().lower()
        rule = self._rules.get(key)
        if rule:
            rule.enabled = False
            self._save()
            return True
        return False

    def get_rule(self, name: str) -> Optional[AutomationRule]:
        """Get a rule by name."""
        return self._rules.get(name.strip().lower())

    def list_rules(self) -> List[AutomationRule]:
        """Return all rules."""
        return list(self._rules.values())

    def list_enabled(self) -> List[AutomationRule]:
        """Return only enabled rules."""
        return [r for r in self._rules.values() if r.enabled]

    def evaluate(
        self,
        state: Dict[str, Any],
        now: Optional[float] = None,
    ) -> List[AutomationRule]:
        """Evaluate all enabled rules against current state.

        Parameters
        ----------
        state : dict
            Current state snapshot. Keys are entity IDs, values are
            their current state/value.
        now : float, optional
            Current time (default: ``time.time()``).

        Returns
        -------
        list[AutomationRule]
            Rules that triggered (passed cooldown and condition).
        """
        if now is None:
            now = time.time()

        triggered = []
        for rule in self._rules.values():
            if not rule.enabled:
                continue
            # Check cooldown
            if rule.last_triggered > 0:
                elapsed = now - rule.last_triggered
                if elapsed < rule.cooldown_seconds:
                    continue

            if self._check_trigger(rule.trigger, state, now):
                rule.last_triggered = now
                triggered.append(rule)

        if triggered:
            self._save()

        return triggered

    def _check_trigger(
        self,
        trigger: RuleTrigger,
        state: Dict[str, Any],
        now: float,
    ) -> bool:
        """Check if a single trigger condition is met."""
        if trigger.trigger_type == "state":
            current = state.get(trigger.entity)
            if current is None:
                return False
            return self._compare(current, trigger.condition, trigger.value)

        if trigger.trigger_type == "connectivity":
            online = state.get("_connectivity_online")
            if online is None:
                return False
            if trigger.condition == "equals":
                return str(online).lower() == str(trigger.value).lower()
            return False

        if trigger.trigger_type == "power":
            on_battery = state.get("_power_on_battery")
            if on_battery is None:
                return False
            if trigger.condition == "equals":
                return str(on_battery).lower() == str(trigger.value).lower()
            battery_pct = state.get("_power_battery_percent")
            if battery_pct is not None:
                return self._compare(battery_pct, trigger.condition, trigger.value)
            return False

        if trigger.trigger_type == "time":
            # Time-based triggers checked externally
            return False

        if trigger.trigger_type == "event":
            event = state.get("_last_event")
            if event and trigger.condition == "equals":
                return event == trigger.value
            return False

        return False

    @staticmethod
    def _compare(current: Any, condition: str, target: Any) -> bool:
        """Compare a current value against a target using the condition."""
        try:
            if condition == "equals":
                return str(current).lower() == str(target).lower()
            if condition == "above":
                return float(current) > float(target)
            if condition == "below":
                return float(current) < float(target)
            if condition == "contains":
                return str(target).lower() in str(current).lower()
            if condition == "changes_to":
                return str(current).lower() == str(target).lower()
        except (ValueError, TypeError):
            return False
        return False

    # ── Persistence ───────────────────────────────────────────────

    def _load(self) -> None:
        """Load rules from JSON file."""
        data = load_json(self._filepath, {})
        rules_list = data.get("rules", [])
        for rd in rules_list:
            try:
                trigger_data = rd.get("trigger", {})
                actions_data = rd.get("actions", [])
                rule = AutomationRule(
                    name=rd.get("name", ""),
                    trigger=RuleTrigger(**trigger_data),
                    actions=[RuleAction(**a) for a in actions_data],
                    enabled=rd.get("enabled", True),
                    created_at=rd.get("created_at", 0.0),
                    last_triggered=rd.get("last_triggered", 0.0),
                    cooldown_seconds=rd.get("cooldown_seconds", 300.0),
                )
                if rule.name:
                    self._rules[rule.name] = rule
            except (TypeError, KeyError) as exc:
                logger.warning("Skipping invalid automation rule: %s", exc)

    def _save(self) -> None:
        """Save rules to JSON file."""
        rules_list = []
        for rule in self._rules.values():
            rules_list.append({
                "name": rule.name,
                "trigger": asdict(rule.trigger),
                "actions": [asdict(a) for a in rule.actions],
                "enabled": rule.enabled,
                "created_at": rule.created_at,
                "last_triggered": rule.last_triggered,
                "cooldown_seconds": rule.cooldown_seconds,
            })
        save_json(self._filepath, {"rules": rules_list})


# ── Natural language rule parsing ─────────────────────────────────────

# Patterns for parsing "when X then Y" rules
_WHEN_THEN_RE = re.compile(
    r"(?:when|if|als|wanneer|quand|si)\s+(.+?)\s*[,.]?\s*"
    r"(?:then|do|dan|alors|faire)\s+(.+)",
    re.IGNORECASE,
)

_TEMP_TRIGGER_RE = re.compile(
    r"(?:temperature|temp|temperatuur|température)\s+"
    r"(?:in\s+(?:the\s+)?|van\s+(?:de\s+)?|dans\s+(?:le\s+|la\s+)?)?"
    r"(\w+)\s+"
    r"(?:drops?\s+below|goes?\s+below|under|below|onder|sous)\s+"
    r"(\d+)",
    re.IGNORECASE,
)

_STATE_TRIGGER_RE = re.compile(
    r"(?:i\s+)?(?:leave|leaving|go\s+out|verlaat|quitte)\s+"
    r"(?:home|the\s+house|huis|maison|thuis)",
    re.IGNORECASE,
)

_ARRIVE_TRIGGER_RE = re.compile(
    r"(?:i\s+)?(?:arrive|come\s+home|get\s+home|kom\s+thuis|rentre)",
    re.IGNORECASE,
)


def parse_natural_rule(text: str) -> Optional[Dict[str, Any]]:
    """Parse a natural language IF-THEN rule.

    Parameters
    ----------
    text : str
        Natural language rule description.

    Returns
    -------
    dict or None
        Parsed rule with ``trigger`` and ``actions`` keys, or ``None``
        if parsing fails.

    Examples
    --------
    >>> parse_natural_rule("when I leave home, turn off all lights")
    {'name': 'leave_home_lights', 'trigger': {...}, 'actions': [...]}
    """
    m = _WHEN_THEN_RE.match(text.strip())
    if not m:
        return None

    condition_text = m.group(1).strip()
    action_text = m.group(2).strip()

    trigger = _parse_trigger(condition_text)
    actions = _parse_actions(action_text)

    if trigger is None or not actions:
        return None

    # Generate a name from the condition
    name = re.sub(r"[^a-z0-9]+", "_", condition_text.lower())[:40].strip("_")

    return {
        "name": name,
        "trigger": trigger,
        "actions": actions,
    }


def _parse_trigger(text: str) -> Optional[Dict[str, Any]]:
    """Parse a trigger condition from natural language."""
    # Temperature trigger
    m = _TEMP_TRIGGER_RE.search(text)
    if m:
        room = m.group(1)
        temp = m.group(2)
        return {
            "trigger_type": "state",
            "entity": f"sensor.temperature_{room.lower()}",
            "condition": "below",
            "value": float(temp),
        }

    # Leave home trigger
    if _STATE_TRIGGER_RE.search(text):
        return {
            "trigger_type": "event",
            "entity": "presence",
            "condition": "equals",
            "value": "leaving",
        }

    # Arrive home trigger
    if _ARRIVE_TRIGGER_RE.search(text):
        return {
            "trigger_type": "event",
            "entity": "presence",
            "condition": "equals",
            "value": "arriving",
        }

    # Connectivity trigger
    if re.search(r"internet\s+(?:goes?\s+)?(?:down|lost|offline|weg|perdu)", text, re.IGNORECASE):
        return {
            "trigger_type": "connectivity",
            "entity": "internet",
            "condition": "equals",
            "value": "false",
        }

    # Power trigger
    if re.search(r"power\s+(?:goes?\s+)?(?:out|lost|failure|uitvalt|coupure)", text, re.IGNORECASE):
        return {
            "trigger_type": "power",
            "entity": "mains",
            "condition": "equals",
            "value": "true",
        }

    # Generic state trigger
    return {
        "trigger_type": "state",
        "entity": text.lower().replace(" ", "_"),
        "condition": "equals",
        "value": "true",
    }


def _parse_actions(text: str) -> List[Dict[str, Any]]:
    """Parse actions from natural language."""
    actions = []

    # Turn off/on patterns
    for m in re.finditer(
        r"(?:turn\s+(?:off|on)|zet\s+(?:uit|aan)|éteins|allume)\s+(.+?)(?:,|and|en|et|$)",
        text, re.IGNORECASE,
    ):
        target = m.group(1).strip().rstrip(".")
        on_off = "on" if re.search(r"(?:on|aan|allume)", m.group(0), re.IGNORECASE) else "off"
        actions.append({
            "action_type": "smart_home",
            "target": target,
            "params": {"action": f"turn_{on_off}"},
        })

    # Lock/unlock patterns
    for m in re.finditer(
        r"(?:lock|vergrendel|verrouille)\s+(.+?)(?:,|and|en|et|$)",
        text, re.IGNORECASE,
    ):
        target = m.group(1).strip().rstrip(".")
        actions.append({
            "action_type": "smart_home",
            "target": target,
            "params": {"action": "lock"},
        })

    # Set temperature patterns
    for m in re.finditer(
        r"(?:set|zet)\s+(?:the\s+)?(?:thermostat|heating|verwarming|chauffage)\s+(?:to|op|à)\s+(\d+)",
        text, re.IGNORECASE,
    ):
        temp = m.group(1)
        actions.append({
            "action_type": "smart_home",
            "target": "thermostat",
            "params": {"action": "set_temperature", "temperature": int(temp)},
        })

    # Run routine pattern
    for m in re.finditer(
        r"(?:run|start|voer\s+uit|lance)\s+(?:the\s+)?(?:routine\s+)?(\w+)\s+routine",
        text, re.IGNORECASE,
    ):
        routine_name = m.group(1)
        actions.append({
            "action_type": "routine",
            "target": routine_name,
            "params": {},
        })

    # Voice alert pattern
    if re.search(r"(?:say|tell|announce|zeg|dis)", text, re.IGNORECASE):
        actions.append({
            "action_type": "voice_alert",
            "target": "",
            "params": {"message": text},
        })

    # If no specific actions parsed, treat as generic smart_home
    if not actions:
        actions.append({
            "action_type": "smart_home",
            "target": text.strip().rstrip("."),
            "params": {},
        })

    return actions
