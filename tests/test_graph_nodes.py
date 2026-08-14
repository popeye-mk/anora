"""Tests for anora_core.memory.graph.nodes — entity node definitions."""

import pytest

from anora_core.memory.graph.nodes import (
    ENTITY_TYPES,
    EntityNode,
    create_node,
    nodes_from_tag_index,
    _best_entity_type,
)


# ── EntityNode basics ────────────────────────────────────────────────────

class TestEntityNode:
    def test_valid_types(self):
        for t in ENTITY_TYPES:
            node = create_node(t, label=f"test-{t}")
            assert node.type == t

    def test_invalid_type_raises(self):
        with pytest.raises(ValueError, match="Invalid entity type"):
            EntityNode(id="x", type="spaceship", label="nope")

    def test_auto_id(self):
        n = create_node("person", "Alice")
        assert isinstance(n.id, str) and len(n.id) == 12

    def test_explicit_id(self):
        n = create_node("place", "Brussels", node_id="custom-1")
        assert n.id == "custom-1"

    def test_properties_default_empty(self):
        n = create_node("concept", "chess")
        assert n.properties == {}

    def test_properties_stored(self):
        n = create_node("person", "Bob", properties={"age": 30})
        assert n.properties == {"age": 30}

    def test_created_at_populated(self):
        n = create_node("date", "birthday")
        assert n.created_at  # non-empty ISO string


# ── Serialisation round-trip ─────────────────────────────────────────────

class TestSerialisation:
    def test_to_dict_keys(self):
        d = create_node("event", "meeting").to_dict()
        assert set(d.keys()) == {"id", "type", "label", "properties", "created_at"}

    def test_round_trip(self):
        original = create_node("organization", "Acme", properties={"sector": "tech"})
        rebuilt = EntityNode.from_dict(original.to_dict())
        assert rebuilt.id == original.id
        assert rebuilt.type == original.type
        assert rebuilt.label == original.label
        assert rebuilt.properties == original.properties


# ── Legacy tag-index conversion ──────────────────────────────────────────

class TestNodesFromTagIndex:
    def test_person_tag(self):
        nodes = nodes_from_tag_index({"boss_name": ["person", "work"]})
        assert len(nodes) == 1
        assert nodes[0].type == "person"
        assert nodes[0].label == "boss_name"

    def test_place_tag(self):
        nodes = nodes_from_tag_index({"city": ["place", "belgium"]})
        assert len(nodes) == 1
        assert nodes[0].type == "place"

    def test_concept_from_interest(self):
        nodes = nodes_from_tag_index({"hobby_chess": ["interest"]})
        assert len(nodes) == 1
        assert nodes[0].type == "concept"

    def test_unknown_tags_skipped(self):
        nodes = nodes_from_tag_index({"mystery": ["unknown_tag_xyz"]})
        assert nodes == []

    def test_multiple_keys(self):
        index = {
            "partner_name": ["person", "family"],
            "city": ["place"],
            "employer": ["organization", "work"],
        }
        nodes = nodes_from_tag_index(index)
        assert len(nodes) == 3
        types = {n.type for n in nodes}
        assert types == {"person", "place", "organization"}


# ── Priority helper ──────────────────────────────────────────────────────

class TestBestEntityType:
    def test_person_wins_over_concept(self):
        assert _best_entity_type(["person", "interest"]) == "person"

    def test_org_wins_over_place(self):
        assert _best_entity_type(["work", "belgium"]) == "organization"

    def test_empty_returns_none(self):
        assert _best_entity_type([]) is None
