"""Agent registry — discovery and lookup for domain agents.

The coordinator uses the registry to find candidate agents for a given
request.  Registration is explicit: each domain agent is added at
startup or on demand.

Design rules
------------
* Agents are registered by name (unique).  Re-registering the same name
  replaces the previous entry.
* ``candidates(ctx)`` returns agents sorted by priority (lower = higher
  priority) that declare matching domains *or* whose ``can_handle()``
  returns True.
* The registry never calls ``execute()`` — that is the coordinator's job.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence

from anora_core.agents.base import AgentContract
from anora_core.agents.types import AgentContext

_log = logging.getLogger(__name__)


class AgentRegistry:
    """In-process registry of domain agents.

    Usage::

        registry = AgentRegistry()
        registry.register(knowledge_agent)
        registry.register(memory_agent)

        # Fast lookup
        agent = registry.get("knowledge")

        # Find all agents willing to handle a request
        willing = registry.candidates(ctx)
    """

    def __init__(self) -> None:
        self._agents: Dict[str, AgentContract] = {}

    # -- mutation ----------------------------------------------------------

    def register(self, agent: AgentContract) -> None:
        """Add (or replace) an agent in the registry."""
        name = agent.name
        if name in self._agents:
            _log.info("Replacing agent %r in registry", name)
        self._agents[name] = agent

    def unregister(self, name: str) -> bool:
        """Remove an agent by name.  Returns True if it was present."""
        return self._agents.pop(name, None) is not None

    # -- lookup ------------------------------------------------------------

    def get(self, name: str) -> Optional[AgentContract]:
        """Return the agent with the given name, or ``None``."""
        return self._agents.get(name)

    def all(self) -> List[AgentContract]:
        """Return all registered agents (arbitrary order)."""
        return list(self._agents.values())

    def names(self) -> List[str]:
        """Return registered agent names."""
        return list(self._agents.keys())

    def by_domain(self, domain: str) -> List[AgentContract]:
        """Return agents whose capability declares the given domain label."""
        return [
            a for a in self._agents.values()
            if domain in a.capability.domains
        ]

    def candidates(self, ctx: AgentContext) -> List[AgentContract]:
        """Return agents willing to handle *ctx*, sorted by priority.

        Calls ``can_handle(ctx)`` on every registered agent and returns
        those that accepted, ordered by ``capability.priority`` (ascending,
        so lower values appear first).
        """
        willing: List[AgentContract] = []
        for agent in self._agents.values():
            try:
                if agent.can_handle(ctx):
                    willing.append(agent)
            except Exception:
                _log.warning("can_handle failed for %s", agent.name,
                             exc_info=True)
        willing.sort(key=lambda a: a.capability.priority)
        return willing

    def __len__(self) -> int:
        return len(self._agents)

    def __contains__(self, name: str) -> bool:
        return name in self._agents

    def __repr__(self) -> str:
        names = ", ".join(sorted(self._agents))
        return f"AgentRegistry([{names}])"
