"""Tests for anora_core.memory.graph.edges — relationship edge definitions."""

import pytest

from anora_core.memory.graph.edges import (
    RELATION_TYPES,
    Edge,
    create_edge,
    edges_from_memory_facts,
    relation_for_fact_key,
)


# ── Edge basics ──────────────────────────────────────────────────────────

class TestEdge:
    def test_valid_relations(self):
        for r in RELATION_TYPES:
            e = create_edge("a", "b", r)
            assert e.relation == r

    def test_invalid_relation_raises(self):
        with pytest.raises(ValueError, match="Invalid relation"):
            Edge(source_id="a", target_id="b", relation="teleports_to")

    def test_auto_id(self):
        e = create_edge("a", "b", "knows")
        assert isinstance(e.id, str) and len(e.id) == 12

    def test_explicit_id(self):
        e = create_edge("a", "b", "knows", edge_id="my-edge")
        assert e.id == "my-edge"

    def test_default_weight(self):
        e = create_edge("a", "b", "lives_in")
        assert e.weight == 1.0

    def test_custom_weight(self):
        e = create_edge("a", "b", "lives_in", weight=0.5)
        assert e.weight == 0.5

    def test_evidence_stored(self):
        e = create_edge("a", "b", "works_at", evidence="employer=Acme")
        assert e.evidence == "employer=Acme"

    def test_created_at_populated(self):
        e = create_edge("a", "b", "related_to")
        assert e.created_at  # non-empty ISO string


# ── Serialisation round-trip ─────────────────────────────────────────────

class TestSerialisation:
    def test_to_dict_keys(self):
        d = create_edge("a", "b", "knows").to_dict()
        assert set(d.keys()) == {
            "id", "source_id", "target_id", "relation",
            "weight", "evidence", "created_at",
        }

    def test_round_trip(self):
        original = create_edge("n1", "n2", "interested_in", evidence="hobby=chess")
        rebuilt = Edge.from_dict(original.to_dict())
        assert rebuilt.source_id == original.source_id
        assert rebuilt.target_id == original.target_id
        assert rebuilt.relation == original.relation
        assert rebuilt.evidence == original.evidence
        assert rebuilt.weight == original.weight


# ── Fact-key → relation mapping ──────────────────────────────────────────

class TestRelationForFactKey:
    @pytest.mark.parametrize("key,expected", [
        ("city", "lives_in"),
        ("employer", "works_at"),
        ("boss_name", "knows"),
        ("preference", "interested_in"),
        ("birthday", "born_on"),
        ("school", "related_to"),
    ])
    def test_known_keys(self, key, expected):
        assert relation_for_fact_key(key) == expected

    def test_unknown_key_returns_none(self):
        assert relation_for_fact_key("random_unknown_key") is None

    def test_case_insensitive(self):
        assert relation_for_fact_key("City") == "lives_in"
        assert relation_for_fact_key("EMPLOYER") == "works_at"


# ── Auto-extraction from memory facts ───────────────────────────────────

class TestEdgesFromMemoryFacts:
    def test_basic_extraction(self):
        facts = {"city": "Brussels", "employer": "Acme"}
        value_ids = {"Brussels": "node-bru", "Acme": "node-acme"}
        edges = edges_from_memory_facts(facts, "user-1", value_ids)
        assert len(edges) == 2
        relations = {e.relation for e in edges}
        assert relations == {"lives_in", "works_at"}

    def test_source_is_owner(self):
        facts = {"city": "Brussels"}
        edges = edges_from_memory_facts(facts, "user-1", {"Brussels": "n1"})
        assert all(e.source_id == "user-1" for e in edges)

    def test_target_resolved(self):
        facts = {"city": "Brussels"}
        edges = edges_from_memory_facts(facts, "user-1", {"Brussels": "n-bru"})
        assert edges[0].target_id == "n-bru"

    def test_missing_value_node_skipped(self):
        facts = {"city": "Brussels", "employer": "Unknown"}
        value_ids = {"Brussels": "n1"}  # "Unknown" not in lookup
        edges = edges_from_memory_facts(facts, "user-1", value_ids)
        assert len(edges) == 1
        assert edges[0].relation == "lives_in"

    def test_unknown_fact_key_skipped(self):
        facts = {"favourite_color": "blue"}
        edges = edges_from_memory_facts(facts, "user-1", {"blue": "n-blue"})
        assert edges == []

    def test_evidence_format(self):
        facts = {"employer": "Acme"}
        edges = edges_from_memory_facts(facts, "u1", {"Acme": "n-acme"})
        assert edges[0].evidence == "employer=Acme"

    def test_empty_facts(self):
        assert edges_from_memory_facts({}, "u1", {}) == []
