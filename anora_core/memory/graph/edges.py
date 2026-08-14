"""
Relationship edges for the Anora knowledge graph.

Supported relations: lives_in, works_at, knows, interested_in, born_on,
related_to, mentioned_with.

Each edge connects two entity nodes and carries a weight plus the evidence
(memory fact) that supports it.  Edges can be auto-extracted from the
semantic memory store by mapping fact keys to relation types.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# Canonical relation types accepted by the graph layer.
RELATION_TYPES = frozenset({
    "lives_in",
    "works_at",
    "knows",
    "interested_in",
    "born_on",
    "related_to",
    "mentioned_with",
})

# Maps memory fact keys (from fact_extraction / learning) to graph relations.
_FACT_KEY_TO_RELATION: Dict[str, str] = {
    # Location
    "city": "lives_in",
    "country": "lives_in",
    "location": "lives_in",
    "municipality": "lives_in",
    "region": "lives_in",
    # Work
    "employer": "works_at",
    "company": "works_at",
    "job": "works_at",
    # People
    "boss_name": "knows",
    "relationship": "knows",
    "partner": "knows",
    "siblings": "knows",
    "family": "knows",
    "pet": "knows",
    # Interests
    "preference": "interested_in",
    "interest": "interested_in",
    "interests": "interested_in",
    "hobbies": "interested_in",
    "hobby": "interested_in",
    "favourite": "interested_in",
    "dislike": "interested_in",
    # Dates
    "birthday": "born_on",
    "birth_year": "born_on",
    "anniversary": "related_to",
    # Education
    "school": "related_to",
    "university": "related_to",
    "major": "related_to",
    "degree": "related_to",
    "field_of_study": "related_to",
    # Misc
    "nationality": "related_to",
    "languages": "related_to",
    "native_language": "related_to",
    "programming_languages": "related_to",
    "car": "related_to",
    "bike": "related_to",
    "possession": "related_to",
    "mutuality": "related_to",
}

DEFAULT_WEIGHT = 1.0


@dataclass
class Edge:
    """A directed relationship between two entities in the knowledge graph."""

    source_id: str
    target_id: str
    relation: str
    weight: float = DEFAULT_WEIGHT
    evidence: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        if self.relation not in RELATION_TYPES:
            raise ValueError(
                f"Invalid relation '{self.relation}'. "
                f"Must be one of {sorted(RELATION_TYPES)}."
            )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Edge":
        return cls(**data)


def create_edge(
    source_id: str,
    target_id: str,
    relation: str,
    weight: float = DEFAULT_WEIGHT,
    evidence: str = "",
    *,
    edge_id: Optional[str] = None,
) -> Edge:
    """Create a new ``Edge`` with a generated or caller-supplied id."""
    return Edge(
        source_id=source_id,
        target_id=target_id,
        relation=relation,
        weight=weight,
        evidence=evidence,
        id=edge_id or uuid.uuid4().hex[:12],
    )


def relation_for_fact_key(key: str) -> Optional[str]:
    """Return the graph relation type for a memory fact key, or ``None``."""
    return _FACT_KEY_TO_RELATION.get(key.lower())


def edges_from_memory_facts(
    facts: Dict[str, str],
    owner_node_id: str,
    value_node_ids: Dict[str, str],
) -> List[Edge]:
    """Auto-extract edges from semantic memory facts.

    Parameters
    ----------
    facts:
        ``{fact_key: fact_value}`` from the memory store,
        e.g. ``{"city": "Brussels", "employer": "Acme"}``.
    owner_node_id:
        The node id representing the user / subject of the facts.
    value_node_ids:
        ``{fact_value: node_id}`` lookup so we can resolve target nodes.
        Values not present in this mapping are skipped.

    Returns
    -------
    List of ``Edge`` instances connecting *owner_node_id* to each
    resolved value node via the appropriate relation.
    """
    edges: List[Edge] = []
    for key, value in facts.items():
        relation = relation_for_fact_key(key)
        if relation is None:
            continue
        target_id = value_node_ids.get(value)
        if target_id is None:
            continue
        evidence = f"{key}={value}"
        edges.append(create_edge(owner_node_id, target_id, relation, evidence=evidence))
    return edges
