"""
Entity nodes for the Anora knowledge graph.

Supported entity types: person, place, organization, concept, event, date.
Each node carries an id, type, label, freeform properties dict, and a
creation timestamp.  Nodes can be built from the existing entity-tag index
produced by ``anora_core.memory.entity_tags``.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# Canonical entity types accepted by the graph layer.
ENTITY_TYPES = frozenset({"person", "place", "organization", "concept", "event", "date"})

# Maps legacy tag names (from entity_tags.py) to graph entity types.
_TAG_TO_ENTITY_TYPE: Dict[str, str] = {
    "person": "person",
    "place": "place",
    "organization": "organization",
    "work": "organization",
    "education": "organization",
    "date": "date",
    "interest": "concept",
    "language": "concept",
    "pet": "concept",
    "contact": "concept",
    "possession": "concept",
    "belgium": "place",
    "family": "person",
    "nationality": "concept",
}


@dataclass
class EntityNode:
    """A single entity in the knowledge graph."""

    id: str
    type: str
    label: str
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        if self.type not in ENTITY_TYPES:
            raise ValueError(
                f"Invalid entity type '{self.type}'. "
                f"Must be one of {sorted(ENTITY_TYPES)}."
            )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EntityNode":
        return cls(**data)


def create_node(
    entity_type: str,
    label: str,
    properties: Optional[Dict[str, Any]] = None,
    *,
    node_id: Optional[str] = None,
) -> EntityNode:
    """Create a new ``EntityNode`` with a generated or caller-supplied id."""
    return EntityNode(
        id=node_id or uuid.uuid4().hex[:12],
        type=entity_type,
        label=label,
        properties=properties or {},
    )


def nodes_from_tag_index(tag_index: Dict[str, List[str]]) -> List[EntityNode]:
    """Build entity nodes from the legacy ``memory_tags.json`` index.

    Each key in *tag_index* maps to a list of tag strings produced by
    ``entity_tags.extract_tags``.  For every key we pick the most specific
    graph entity type and create a node whose label is the memory key.

    Returns a list of ``EntityNode`` instances (one per key).
    """
    nodes: List[EntityNode] = []
    for key, tags in tag_index.items():
        entity_type = _best_entity_type(tags)
        if entity_type is None:
            continue
        nodes.append(create_node(entity_type, label=key))
    return nodes


def _best_entity_type(tags: List[str]) -> Optional[str]:
    """Pick the most specific entity type from a list of legacy tags.

    Priority order: person > organization > place > event > date > concept.
    """
    priority = ["person", "organization", "place", "event", "date", "concept"]
    mapped = {_TAG_TO_ENTITY_TYPE[t] for t in tags if t in _TAG_TO_ENTITY_TYPE}
    for p in priority:
        if p in mapped:
            return p
    return None
