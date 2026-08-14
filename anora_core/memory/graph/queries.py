"""
Graph traversal and path-finding queries for the Anora knowledge graph.

Provides two main query patterns:

1. **Connected-nodes query** — "What do I know about X?"
   Traverse all edges touching a given node and return its neighbours
   together with the connecting relations.

2. **Shortest-path query** — "How is X related to Y?"
   BFS over the edge list to find the shortest undirected path between
   two nodes.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from anora_core.memory.graph.edges import Edge
from anora_core.memory.graph.nodes import EntityNode


# ── Result containers ────────────────────────────────────────────────────

@dataclass
class Inference:
    """A fact inferred via one-hop transitive reasoning.

    Example: A -lives_in-> B -lives_in-> C  =>  A -lives_in-> C (inferred).
    """

    source: EntityNode
    relation: str
    target: EntityNode
    via: EntityNode
    evidence: List[str]
    confidence: float = 1.0


# Relations that support transitive one-hop inference (A-R->B-R'->C => A->C).
# Mapping: (first_relation, second_relation) -> inferred_relation
_TRANSITIVE_RULES: Dict[Tuple[str, str], str] = {
    ("lives_in", "lives_in"): "lives_in",
    ("works_at", "lives_in"): "works_in",
    ("related_to", "related_to"): "related_to",
    ("born_on", "related_to"): "born_on",
}


@dataclass
class Neighbour:
    """A node that is directly connected to the queried entity."""

    node: EntityNode
    relation: str
    direction: str          # "outgoing" or "incoming"
    weight: float = 1.0
    evidence: str = ""


@dataclass
class PathResult:
    """The shortest path between two nodes in the graph."""

    found: bool
    nodes: List[EntityNode] = field(default_factory=list)
    edges: List[Edge] = field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.edges)


# ── Index helper ─────────────────────────────────────────────────────────

def _build_node_index(nodes: List[EntityNode]) -> Dict[str, EntityNode]:
    """Map node ids to their ``EntityNode`` for fast lookup."""
    return {n.id: n for n in nodes}


def _build_adjacency(
    edges: List[Edge],
) -> Dict[str, List[Tuple[str, Edge]]]:
    """Build an undirected adjacency list from the edge set.

    Returns ``{node_id: [(neighbour_id, edge), ...]}``.
    """
    adj: Dict[str, List[Tuple[str, Edge]]] = {}
    for e in edges:
        adj.setdefault(e.source_id, []).append((e.target_id, e))
        adj.setdefault(e.target_id, []).append((e.source_id, e))
    return adj


# ── Public queries ───────────────────────────────────────────────────────

def find_connected(
    node_id: str,
    nodes: List[EntityNode],
    edges: List[Edge],
) -> List[Neighbour]:
    """Return every node directly connected to *node_id*.

    Handles both outgoing edges (node is source) and incoming edges
    (node is target).  Results are sorted by weight descending.
    """
    idx = _build_node_index(nodes)
    neighbours: List[Neighbour] = []

    for e in edges:
        if e.source_id == node_id:
            peer = idx.get(e.target_id)
            if peer is not None:
                neighbours.append(Neighbour(
                    node=peer,
                    relation=e.relation,
                    direction="outgoing",
                    weight=e.weight,
                    evidence=e.evidence,
                ))
        elif e.target_id == node_id:
            peer = idx.get(e.source_id)
            if peer is not None:
                neighbours.append(Neighbour(
                    node=peer,
                    relation=e.relation,
                    direction="incoming",
                    weight=e.weight,
                    evidence=e.evidence,
                ))

    neighbours.sort(key=lambda n: n.weight, reverse=True)
    return neighbours


def find_by_label(
    label: str,
    nodes: List[EntityNode],
) -> Optional[EntityNode]:
    """Find a node by its label (case-insensitive)."""
    label_lower = label.lower()
    for n in nodes:
        if n.label.lower() == label_lower:
            return n
    return None


def find_shortest_path(
    start_id: str,
    end_id: str,
    nodes: List[EntityNode],
    edges: List[Edge],
) -> PathResult:
    """BFS shortest path between *start_id* and *end_id*.

    The search is undirected — it follows edges in both directions.
    Returns a ``PathResult`` with ``found=False`` when no path exists.
    """
    if start_id == end_id:
        idx = _build_node_index(nodes)
        node = idx.get(start_id)
        if node is not None:
            return PathResult(found=True, nodes=[node], edges=[])
        return PathResult(found=False)

    adj = _build_adjacency(edges)
    idx = _build_node_index(nodes)

    # BFS — store (current_id, path_of_edges)
    visited: Set[str] = {start_id}
    queue: deque[Tuple[str, List[Edge]]] = deque()
    queue.append((start_id, []))

    while queue:
        current, path = queue.popleft()
        for neighbour_id, edge in adj.get(current, []):
            if neighbour_id in visited:
                continue
            new_path = path + [edge]
            if neighbour_id == end_id:
                # Reconstruct node list from edge path
                node_ids = [start_id] + [
                    e.target_id if e.source_id == prev else e.source_id
                    for prev, e in zip(
                        [start_id] + [
                            e.target_id if e.source_id == p else e.source_id
                            for p, e in zip([start_id] + [None] * len(new_path), new_path)
                        ],
                        new_path,
                    )
                ]
                # Simpler reconstruction
                result_nodes = _reconstruct_node_path(start_id, new_path, idx)
                return PathResult(found=True, nodes=result_nodes, edges=new_path)
            visited.add(neighbour_id)
            queue.append((neighbour_id, new_path))

    return PathResult(found=False)


def _reconstruct_node_path(
    start_id: str,
    path_edges: List[Edge],
    idx: Dict[str, EntityNode],
) -> List[EntityNode]:
    """Walk the edge path and collect the ordered node sequence."""
    result: List[EntityNode] = []
    current = start_id
    node = idx.get(current)
    if node is not None:
        result.append(node)

    for e in path_edges:
        next_id = e.target_id if e.source_id == current else e.source_id
        node = idx.get(next_id)
        if node is not None:
            result.append(node)
        current = next_id

    return result


# ── One-hop inference ────────────────────────────────────────────────────

def infer_from_graph(
    query: str,
    graph: Tuple[List[EntityNode], List[Edge]],
) -> List[Inference]:
    """Derive new facts via one-hop transitive reasoning.

    Given a *query* label (e.g. ``"John"``), find the matching node, walk
    its direct neighbours, then walk *their* neighbours looking for
    transitive relation pairs defined in ``_TRANSITIVE_RULES``.

    Only produces inferences where the target is **not** already directly
    connected to the source (otherwise it is a known fact, not inferred).

    Returns a list of ``Inference`` objects sorted by confidence descending.
    """
    nodes, edges = graph
    source = find_by_label(query, nodes)
    if source is None:
        return []

    idx = _build_node_index(nodes)
    adj = _build_adjacency(edges)

    # Collect direct neighbour ids for dedup
    direct_target_ids: Set[str] = set()
    # First hop: source -> mid
    first_hops: List[Tuple[str, str, Edge]] = []  # (mid_id, relation, edge)
    for mid_id, edge in adj.get(source.id, []):
        # Determine directed relation from source
        rel = edge.relation
        direct_target_ids.add(mid_id)
        first_hops.append((mid_id, rel, edge))

    inferences: List[Inference] = []
    seen: Set[Tuple[str, str]] = set()  # (relation, target_id) dedup

    for mid_id, first_rel, first_edge in first_hops:
        mid_node = idx.get(mid_id)
        if mid_node is None:
            continue

        # Second hop: mid -> target
        for target_id, second_edge in adj.get(mid_id, []):
            if target_id == source.id:
                continue  # skip loopback
            if target_id in direct_target_ids:
                continue  # already a known direct fact

            second_rel = second_edge.relation
            rule_key = (first_rel, second_rel)
            inferred_rel = _TRANSITIVE_RULES.get(rule_key)
            if inferred_rel is None:
                continue

            dedup_key = (inferred_rel, target_id)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            target_node = idx.get(target_id)
            if target_node is None:
                continue

            evidence = [e for e in (first_edge.evidence, second_edge.evidence) if e]
            confidence = min(first_edge.weight, second_edge.weight)

            inferences.append(Inference(
                source=source,
                relation=inferred_rel,
                target=target_node,
                via=mid_node,
                evidence=evidence,
                confidence=confidence,
            ))

    inferences.sort(key=lambda i: i.confidence, reverse=True)
    return inferences
