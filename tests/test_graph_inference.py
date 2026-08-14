"""Tests for one-hop transitive inference in the knowledge graph."""

import pytest

from anora_core.memory.graph.edges import create_edge
from anora_core.memory.graph.nodes import create_node
from anora_core.memory.graph.queries import Inference, infer_from_graph


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture()
def location_graph():
    """John --lives_in--> Brussels --lives_in--> Belgium"""
    john = create_node("person", "John", node_id="john")
    brussels = create_node("place", "Brussels", node_id="bru")
    belgium = create_node("place", "Belgium", node_id="be")

    nodes = [john, brussels, belgium]
    edges = [
        create_edge("john", "bru", "lives_in", evidence="city=Brussels", edge_id="e1"),
        create_edge("bru", "be", "lives_in", evidence="Brussels is in Belgium", edge_id="e2"),
    ]
    return nodes, edges


@pytest.fixture()
def work_location_graph():
    """User --works_at--> Acme --lives_in--> Brussels"""
    user = create_node("person", "User", node_id="user")
    acme = create_node("organization", "Acme", node_id="acme")
    brussels = create_node("place", "Brussels", node_id="bru")

    nodes = [user, acme, brussels]
    edges = [
        create_edge("user", "acme", "works_at", evidence="employer=Acme", edge_id="e1"),
        create_edge("acme", "bru", "lives_in", evidence="Acme HQ in Brussels", edge_id="e2"),
    ]
    return nodes, edges


@pytest.fixture()
def extended_graph():
    """John --lives_in--> Brussels --lives_in--> Belgium
       John --knows------> Alice
       Alice --lives_in--> Ghent --lives_in--> Belgium
    """
    john = create_node("person", "John", node_id="john")
    alice = create_node("person", "Alice", node_id="alice")
    brussels = create_node("place", "Brussels", node_id="bru")
    ghent = create_node("place", "Ghent", node_id="ghent")
    belgium = create_node("place", "Belgium", node_id="be")

    nodes = [john, alice, brussels, ghent, belgium]
    edges = [
        create_edge("john", "bru", "lives_in", evidence="city=Brussels", edge_id="e1"),
        create_edge("bru", "be", "lives_in", evidence="Brussels is in Belgium", edge_id="e2"),
        create_edge("john", "alice", "knows", evidence="partner=Alice", edge_id="e3"),
        create_edge("alice", "ghent", "lives_in", evidence="city=Ghent", edge_id="e4"),
        create_edge("ghent", "be", "lives_in", evidence="Ghent is in Belgium", edge_id="e5"),
    ]
    return nodes, edges


# ── Core inference tests ─────────────────────────────────────────────────

class TestTransitiveLivesIn:
    """lives_in + lives_in => lives_in"""

    def test_john_lives_in_belgium(self, location_graph):
        nodes, edges = location_graph
        results = infer_from_graph("John", (nodes, edges))
        assert len(results) == 1
        inf = results[0]
        assert inf.source.label == "John"
        assert inf.relation == "lives_in"
        assert inf.target.label == "Belgium"
        assert inf.via.label == "Brussels"

    def test_evidence_chain(self, location_graph):
        nodes, edges = location_graph
        results = infer_from_graph("John", (nodes, edges))
        assert len(results[0].evidence) == 2
        assert "city=Brussels" in results[0].evidence
        assert "Brussels is in Belgium" in results[0].evidence

    def test_returns_inference_dataclass(self, location_graph):
        nodes, edges = location_graph
        results = infer_from_graph("John", (nodes, edges))
        assert isinstance(results[0], Inference)


class TestWorksAtLivesIn:
    """works_at + lives_in => works_in"""

    def test_user_works_in_brussels(self, work_location_graph):
        nodes, edges = work_location_graph
        results = infer_from_graph("User", (nodes, edges))
        assert len(results) == 1
        inf = results[0]
        assert inf.relation == "works_in"
        assert inf.target.label == "Brussels"
        assert inf.via.label == "Acme"


class TestRelatedToTransitive:
    """related_to + related_to => related_to"""

    def test_related_to_chain(self):
        a = create_node("concept", "AI", node_id="ai")
        b = create_node("concept", "ML", node_id="ml")
        c = create_node("concept", "DeepLearning", node_id="dl")

        nodes = [a, b, c]
        edges = [
            create_edge("ai", "ml", "related_to", evidence="AI includes ML"),
            create_edge("ml", "dl", "related_to", evidence="ML includes DL"),
        ]
        results = infer_from_graph("AI", (nodes, edges))
        assert len(results) == 1
        assert results[0].target.label == "DeepLearning"
        assert results[0].relation == "related_to"


# ── Edge cases ───────────────────────────────────────────────────────────

class TestEdgeCases:
    def test_unknown_query_returns_empty(self, location_graph):
        nodes, edges = location_graph
        assert infer_from_graph("Nobody", (nodes, edges)) == []

    def test_no_transitive_for_knows(self):
        """knows + knows should NOT produce inference (no rule)."""
        a = create_node("person", "A", node_id="a")
        b = create_node("person", "B", node_id="b")
        c = create_node("person", "C", node_id="c")

        nodes = [a, b, c]
        edges = [
            create_edge("a", "b", "knows", evidence="A knows B"),
            create_edge("b", "c", "knows", evidence="B knows C"),
        ]
        results = infer_from_graph("A", (nodes, edges))
        assert results == []

    def test_no_duplicate_inferences(self, extended_graph):
        """Belgium reachable via Brussels and via Alice->Ghent; only one inference."""
        nodes, edges = extended_graph
        results = infer_from_graph("John", (nodes, edges))
        belgium_infs = [r for r in results if r.target.label == "Belgium"]
        assert len(belgium_infs) == 1

    def test_skip_already_known_direct(self):
        """Don't infer A->C if A->C already exists as a direct edge."""
        a = create_node("person", "A", node_id="a")
        b = create_node("place", "B", node_id="b")
        c = create_node("place", "C", node_id="c")

        nodes = [a, b, c]
        edges = [
            create_edge("a", "b", "lives_in", evidence="A in B"),
            create_edge("b", "c", "lives_in", evidence="B in C"),
            create_edge("a", "c", "lives_in", evidence="A in C"),  # already known
        ]
        results = infer_from_graph("A", (nodes, edges))
        assert results == []

    def test_no_self_loop_inference(self):
        """Inference target must not be the source itself."""
        a = create_node("place", "X", node_id="x")
        b = create_node("place", "Y", node_id="y")

        nodes = [a, b]
        edges = [
            create_edge("x", "y", "lives_in", evidence="X in Y"),
            create_edge("y", "x", "lives_in", evidence="Y in X"),
        ]
        results = infer_from_graph("X", (nodes, edges))
        assert results == []

    def test_empty_graph(self):
        assert infer_from_graph("John", ([], [])) == []

    def test_node_with_no_edges(self):
        a = create_node("person", "Lone", node_id="lone")
        assert infer_from_graph("Lone", ([a], [])) == []


# ── Confidence & ordering ────────────────────────────────────────────────

class TestConfidenceAndOrdering:
    def test_confidence_is_min_weight(self):
        a = create_node("person", "A", node_id="a")
        b = create_node("place", "B", node_id="b")
        c = create_node("place", "C", node_id="c")

        nodes = [a, b, c]
        edges = [
            create_edge("a", "b", "lives_in", weight=0.8, evidence="A in B"),
            create_edge("b", "c", "lives_in", weight=0.5, evidence="B in C"),
        ]
        results = infer_from_graph("A", (nodes, edges))
        assert results[0].confidence == pytest.approx(0.5)

    def test_sorted_by_confidence_desc(self):
        a = create_node("person", "A", node_id="a")
        b = create_node("place", "B", node_id="b")
        c = create_node("place", "C", node_id="c")
        d = create_node("place", "D", node_id="d")
        e = create_node("place", "E", node_id="e")

        nodes = [a, b, c, d, e]
        edges = [
            create_edge("a", "b", "related_to", weight=0.9, evidence="ab"),
            create_edge("b", "c", "related_to", weight=0.3, evidence="bc"),
            create_edge("a", "d", "related_to", weight=0.7, evidence="ad"),
            create_edge("d", "e", "related_to", weight=0.8, evidence="de"),
        ]
        results = infer_from_graph("A", (nodes, edges))
        assert len(results) == 2
        assert results[0].confidence >= results[1].confidence

    def test_case_insensitive_query(self, location_graph):
        nodes, edges = location_graph
        results = infer_from_graph("john", (nodes, edges))
        assert len(results) == 1
        assert results[0].target.label == "Belgium"
