"""
Automation domain agent â€” IF-THEN rules engine (H4.1).

Responsibilities:
- Parse natural language IF-THEN rules
- Manage automation rules (create, list, delete, enable, disable)
- Evaluate rules against current state
- Execute triggered actions via SmartHomeAgent collaboration

This agent has priority=9 (low â€” automation is a convenience feature,
not urgent like safety or care).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_AUTOMATION_KEYWORDS = (
    # English
    "when i leave", "when i arrive", "when i get home",
    "if temperature", "if temp drops", "if temp goes",
    "create rule", "add rule", "new rule",
    "automation rule", "automation rules",
    "list rules", "show rules", "my rules",
    "delete rule", "remove rule",
    "enable rule", "disable rule",
    "when the", "if the",
    # Dutch
    "als ik vertrek", "als ik thuiskom", "wanneer ik",
    "als de temperatuur", "als temperatuur",
    "maak regel", "nieuwe regel",
    "automatiseringsregel", "automatiseringsregels",
    "toon regels", "mijn regels",
    "verwijder regel",
    "activeer regel", "deactiveer regel",
    # French
    "quand je pars", "quand j'arrive", "quand je rentre",
    "si la tempÃ©rature", "si tempÃ©rature",
    "crÃ©er rÃ¨gle", "nouvelle rÃ¨gle",
    "rÃ¨gle d'automatisation", "rÃ¨gles d'automatisation",
    "liste rÃ¨gles", "mes rÃ¨gles",
    "supprimer rÃ¨gle",
    "activer rÃ¨gle", "dÃ©sactiver rÃ¨gle",
)

_AUTOMATION_PATTERNS = [
    re.compile(r"\b(?:when|if|als|wanneer|quand|si)\b.*\b(?:then|do|dan|alors|faire)\b", re.IGNORECASE),
    re.compile(r"\b(?:create|add|new|maak|nouvelle|crÃ©er)\s+(?:automation\s+)?rule", re.IGNORECASE),
    re.compile(r"\b(?:list|show|toon|liste|affiche)\s+(?:automation\s+)?rules?", re.IGNORECASE),
    re.compile(r"\b(?:delete|remove|verwijder|supprimer)\s+(?:automation\s+)?rule", re.IGNORECASE),
]


class AutomationAgent(AgentContract):
    """Agent for IF-THEN automation rules."""

    @property
    def name(self) -> str:
        return "automation"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("automation", "rules", "ifthen"),
            priority=9,
        )

    def can_handle(self, ctx: AgentContext) -> bool:
        """Check if the query is about automation rules."""
        text = (ctx.user_text or "").lower().strip()
        if not text:
            return False

        # Check keyword matches
        for kw in _AUTOMATION_KEYWORDS:
            if kw in text:
                return True

        # Check pattern matches
        for pat in _AUTOMATION_PATTERNS:
            if pat.search(text):
                return True

        return False

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Classify the automation request type."""
        text = (ctx.user_text or "").lower().strip()

        if re.search(r"\b(?:list|show|toon|liste|affiche|my|mijn|mes)\b.*\brules?\b", text, re.IGNORECASE):
            return {"action": "list"}

        if re.search(r"\b(?:delete|remove|verwijder|supprimer)\b.*\brule\b", text, re.IGNORECASE):
            return {"action": "delete", "query": text}

        if re.search(r"\b(?:enable|activeer|activer)\b.*\brule\b", text, re.IGNORECASE):
            return {"action": "enable", "query": text}

        if re.search(r"\b(?:disable|deactiveer|dÃ©sactiver)\b.*\brule\b", text, re.IGNORECASE):
            return {"action": "disable", "query": text}

        # Default: try to parse as a new rule
        return {"action": "create", "query": text}

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Execute the automation action."""
        if plan is None:
            plan = self.plan(ctx)

        action = (plan or {}).get("action", "create")

        try:
            from anora_core.smart_home.automation import AutomationEngine, parse_natural_rule

            engine = AutomationEngine()

            if action == "list":
                rules = engine.list_rules()
                if not rules:
                    return AgentResult(
                        status=AgentStatus.SUCCESS,
                        body="No automation rules configured yet.",
                    )
                lines = []
                for r in rules:
                    status = "âœ…" if r.enabled else "âŒ"
                    trigger_desc = f"{r.trigger.entity} {r.trigger.condition} {r.trigger.value}"
                    action_desc = ", ".join(
                        f"{a.action_type}:{a.target}" for a in r.actions
                    )
                    lines.append(f"{status} {r.name}: IF {trigger_desc} THEN {action_desc}")
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body="Automation rules:\n" + "\n".join(lines),
                )

            if action == "delete":
                query = (plan or {}).get("query", "")
                # Extract rule name
                name = re.sub(
                    r".*(?:delete|remove|verwijder|supprimer)\s+(?:rule\s+)?",
                    "", query, flags=re.IGNORECASE,
                ).strip().rstrip(".")
                if engine.remove_rule(name):
                    return AgentResult(
                        status=AgentStatus.SUCCESS,
                        body=f'Automation rule "{name}" deleted.',
                    )
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=f'Rule "{name}" not found.',
                )

            if action == "enable":
                query = (plan or {}).get("query", "")
                name = re.sub(
                    r".*(?:enable|activeer|activer)\s+(?:rule\s+)?",
                    "", query, flags=re.IGNORECASE,
                ).strip().rstrip(".")
                if engine.enable_rule(name):
                    return AgentResult(
                        status=AgentStatus.SUCCESS,
                        body=f'Rule "{name}" enabled.',
                    )
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=f'Rule "{name}" not found.',
                )

            if action == "disable":
                query = (plan or {}).get("query", "")
                name = re.sub(
                    r".*(?:disable|deactiveer|dÃ©sactiver)\s+(?:rule\s+)?",
                    "", query, flags=re.IGNORECASE,
                ).strip().rstrip(".")
                if engine.disable_rule(name):
                    return AgentResult(
                        status=AgentStatus.SUCCESS,
                        body=f'Rule "{name}" disabled.',
                    )
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=f'Rule "{name}" not found.',
                )

            # Create rule from natural language
            query = (plan or {}).get("query", ctx.user_text or "")
            parsed = parse_natural_rule(query)
            if parsed is None:
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    body=(
                        "I couldn't parse that as an automation rule. "
                        'Try: "when I leave home, turn off all lights" or '
                        '"if temperature in bedroom drops below 18, turn on heating".'
                    ),
                )

            rule = engine.add_rule(
                name=parsed["name"],
                trigger=parsed["trigger"],
                actions=parsed["actions"],
            )
            trigger_desc = f"{rule.trigger.entity} {rule.trigger.condition} {rule.trigger.value}"
            action_desc = ", ".join(
                f"{a.action_type}:{a.target}" for a in rule.actions
            )
            return AgentResult(
                status=AgentStatus.SUCCESS,
                body=f'Automation rule "{rule.name}" created: IF {trigger_desc} THEN {action_desc}.',
            )

        except Exception as exc:
            _log.exception("AutomationAgent error")
            return AgentResult.error(str(exc))

    def explain(self, result: AgentResult) -> str:
        if result.status == AgentStatus.ERROR:
            return f"[automation] error: {result.error_message}"
        return result.body
