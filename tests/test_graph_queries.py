"""Tests for anora_core.memory.graph.queries — traversal & path-finding."""

import pytest

from anora_core.memory.graph.edges import create_edge
from anora_core.memory.graph.nodes import create_node
from anora_core.memory.graph.queries import (
    Neighbour,
    PathResult,
    find_by_label,
    find_connected,
    find_shortest_path,
)


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture()
def sample_graph():
    """Build a small graph:

        user --lives_in--> Brussels
        user --works_at--> Acme
        Acme --related_to--> Brussels
        user --knows-----> Alice
    """
    user = create_node("person", "user", node_id="user")
    brussels = create_node("place", "Brussels", node_id="bru")
    acme = create_node("organization", "Acme", node_id="acme")
    alice = create_node("person", "Alice", node_id="alice")

    nodes = [user, brussels, acme, alice]
    edges = [
        create_edge("user", "bru", "lives_in", evidence="city=Brussels", edge_id="e1"),
        create_edge("user", "acme", "works_at", evidence="employer=Acme", edge_id="e2"),
        create_edge("acme", "bru", "related_to", evidence="office location", edge_id="e3"),
        create_edge("user", "alice", "knows", evidence="partner=Alice", edge_id="e4"),
    ]
    return nodes, edges


# ── find_connected ───────────────────────────────────────────────────────

class TestFindConnected:
    def test_outgoing_edges(self, sample_graph):
        nodes, edges = sample_graph
        neighbours = find_connected("user", nodes, edges)
        labels = {n.node.label for n in neighbours}
        assert labels == {"Brussels", "Acme", "Alice"}

    def test_incoming_edges(self, sample_graph):
        nodes, edges = sample_graph
        neighbours = find_connected("bru", nodes, edges)
        # Brussels is target of user->bru and acme->bru
        labels = {n.node.label for n in neighbours}
        assert "user" in labels
        assert "Acme" in labels

    def test_direction_flag(self, sample_graph):
        nodes, edges = sample_graph
        neighbours = find_connected("user", nodes, edges)
        assert all(n.direction == "outgoing" for n in neighbours)

        neighbours_bru = find_connected("bru", nodes, edges)
        assert all(n.direction == "incoming" for n in neighbours_bru)

    def test_evidence_carried(self, sample_graph):
        nodes, edges = sample_graph
        neighbours = find_connected("user", nodes, edges)
        evidences = {n.evidence for n in neighbours}
        assert "city=Brussels" in evidences

    def test_no_connections(self, sample_graph):
        nodes, edges = sample_graph
        isolated = create_node("concept", "chess", node_id="chess")
        nodes.append(isolated)
        assert find_connected("chess", nodes, edges) == []

    def test_sorted_by_weight(self):
        a = create_node("person", "A", node_id="a")
        b = create_node("person", "B", node_id="b")
        c = create_node("person", "C", node_id="c")
        edges = [
            create_edge("a", "b", "knows", weight=0.3),
            create_edge("a", "c", "knows", weight=0.9),
        ]
        result = find_connected("a", [a, b, c], edges)
        assert result[0].node.label == "C"
        assert result[1].node.label == "B"


# ── find_by_label ────────────────────────────────────────────────────────

class TestFindByLabel:
    def test_exact_match(self, sample_graph):
        nodes, _ = sample_graph
        assert find_by_label("Brussels", nodes).id == "bru"

    def test_case_insensitive(self, sample_graph):
        nodes, _ = sample_graph
        assert find_by_label("brussels", nodes).id == "bru"
        assert find_by_label("ACME", nodes).id == "acme"

    def test_not_found(self, sample_graph):
        nodes, _ = sample_graph
        assert find_by_label("Nonexistent", nodes) is None


# ── find_shortest_path ───────────────────────────────────────────────────

class TestFindShortestPath:
    def test_direct_neighbour(self, sample_graph):
        nodes, edges = sample_graph
        result = find_shortest_path("user", "bru", nodes, edges)
        assert result.found is True
        assert result.length == 1
        assert result.nodes[0].id == "user"
        assert result.nodes[-1].id == "bru"

    def test_two_hop_path(self, sample_graph):
        """Alice -> user -> Acme (via user)."""
        nodes, edges = sample_graph
        result = find_shortest_path("alice", "acme", nodes, edges)
        assert result.found is True
        assert result.length == 2
        assert result.nodes[0].id == "alice"
        assert result.nodes[-1].id == "acme"

    def test_same_node(self, sample_graph):
        nodes, edges = sample_graph
        result = find_shortest_path("user", "user", nodes, edges)
        assert result.found is True
        assert result.length == 0
        assert len(result.nodes) == 1

    def test_no_path(self, sample_graph):
        nodes, edges = sample_graph
        isolated = create_node("concept", "chess", node_id="chess")
        nodes.append(isolated)
        result = find_shortest_path("user", "chess", nodes, edges)
        assert result.found is False
        assert result.length == 0

    def test_prefers_shortest(self):
        """Given A-B-C and A-C, should pick A-C (length 1)."""
        a = create_node("person", "A", node_id="a")
        b = create_node("person", "B", node_id="b")
        c = create_node("person", "C", node_id="c")
        edges = [
            create_edge("a", "b", "knows"),
            create_edge("b", "c", "knows"),
            create_edge("a", "c", "related_to"),
        ]
        result = find_shortest_path("a", "c", [a, b, c], edges)
        assert result.found is True
        assert result.length == 1

    def test_path_nodes_ordered(self, sample_graph):
        nodes, edges = sample_graph
        result = find_shortest_path("alice", "bru", nodes, edges)
        assert result.found is True
        ids = [n.id for n in result.nodes]
        assert ids[0] == "alice"
        assert ids[-1] == "bru"
        # Every consecutive pair should be connected by the corresponding edge
        for i, edge in enumerate(result.edges):
            pair = {ids[i], ids[i + 1]}
            assert pair == {edge.source_id, edge.target_id}
