"""Tests for ProfileAgent — the profile domain agent wrapper."""

import unittest
from unittest.mock import MagicMock, patch

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.profile_agent import ProfileAgent


def _make_ctx(text: str, **overrides) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    defaults = dict(
        user_text=text,
        normalized_query=text.lower(),
        language="english",
        session_turns=[],
        profile_snapshot={},
        memory_snippets=[],
        tool_permissions={},
        trace=AgentTrace(),
    )
    defaults.update(overrides)
    return AgentContext(**defaults)


class _FakeProfileStore:
    """Minimal mock of UserProfileStore for testing."""

    def __init__(self, profile=None):
        from anora_core.profile.models import UserProfile
        self._profile = profile or UserProfile(user_id="default")
        self._saved = False

    def get_or_create(self, user_id: str):
        return self._profile

    def save_profile(self, profile):
        self._profile = profile
        self._saved = True


def _make_agent(**overrides) -> ProfileAgent:
    """Create a ProfileAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"local_llm_enabled": False},
        audit_fn=lambda *a, **kw: None,
    )
    defaults.update(overrides)
    return ProfileAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestProfileAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "profile")

    def test_capability_domains(self):
        cap = _make_agent().capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("profile", cap.domains)
        self.assertIn("tone", cap.domains)
        self.assertIn("expertise", cap.domains)
        self.assertIn("language", cap.domains)

    def test_capability_priority_reasonable(self):
        agent = _make_agent()
        self.assertLessEqual(agent.capability.priority, 100)


# ---------------------------------------------------------------------------
# can_handle
# ---------------------------------------------------------------------------

class TestCanHandle(unittest.TestCase):
    """Gating logic — what the agent accepts or declines."""

    def test_empty_input_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("")))

    def test_whitespace_only_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("   ")))

    def test_profile_keyword_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("show my profile")))

    def test_preferences_keyword_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what are my preferences?")))

    def test_be_formal_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("be formal")))

    def test_be_casual_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("speak casually")))

    def test_expert_mode_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("expert mode")))

    def test_explain_simply_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("explain simply")))

    def test_eli5_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("eli5 what is a subnet?")))

    def test_dutch_profile_keyword(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("toon mijn profiel")))

    def test_french_profile_keyword(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("mon profil")))

    def test_switch_language_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("switch language to dutch")))

    def test_play_command_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("play some music")))

    def test_open_command_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("open calculator")))

    def test_navigate_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("navigate to settings")))

    def test_require_profile_extra_accepted(self):
        agent = _make_agent()
        ctx = _make_ctx("hello", extra={"require_profile": True})
        self.assertTrue(agent.can_handle(ctx))

    def test_give_me_details_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("give me details on DNS")))

    def test_unrelated_query_rejected(self):
        """A generic question with no profile keywords or overrides."""
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is the weather?")))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning logic — what operations the agent schedules."""

    def test_tone_override_detected(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("be formal please"))
        self.assertIn("tone_override", plan)
        self.assertEqual(plan["tone_override"], "formal")

    def test_tone_casual_override(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("speak casually"))
        self.assertIn("tone_override", plan)
        self.assertEqual(plan["tone_override"], "casual")

    def test_tone_detect_formal(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Could you please advise on this matter?"))
        self.assertIn("tone_detect", plan)
        self.assertEqual(plan["tone_detect"], "formal")

    def test_tone_detect_casual(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("hey dude what's up lol"))
        self.assertIn("tone_detect", plan)
        self.assertEqual(plan["tone_detect"], "casual")

    def test_expertise_override_beginner(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("explain simply what is DHCP"))
        self.assertIn("expertise_override", plan)
        self.assertEqual(plan["expertise_override"], "beginner")

    def test_expertise_override_expert(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("give me details on TCP window scaling"))
        self.assertIn("expertise_override", plan)
        self.assertEqual(plan["expertise_override"], "expert")

    def test_language_track_always_present(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("hello", language="english"))
        # language is set on ctx so should be in plan
        self.assertIn("language_track", plan)
        self.assertEqual(plan["language_track"], "english")

    def test_profile_read_detected(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("show my profile"))
        self.assertIn("profile_read", plan)

    def test_profile_read_dutch(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("mijn profiel"))
        self.assertIn("profile_read", plan)

    def test_profile_read_french(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("mon profil"))
        self.assertIn("profile_read", plan)

    def test_set_expertise_update(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("set my expertise to expert"))
        self.assertIn("profile_update", plan)
        self.assertEqual(plan["profile_update"]["expertise_level"], "expert")

    def test_set_tone_update(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("set my tone to formal"))
        self.assertIn("profile_update", plan)
        self.assertEqual(plan["profile_update"]["tone_preference"], "formal")

    def test_set_language_update(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("change my language to dutch"))
        self.assertIn("profile_update", plan)
        self.assertEqual(plan["profile_update"]["preferred_language"], "dutch")

    def test_no_plan_for_neutral_query(self):
        """A neutral query should still have language_track but nothing else."""
        agent = _make_agent()
        ctx = _make_ctx("hello there")
        plan = agent.plan(ctx)
        # language_track present because ctx has language
        self.assertIn("language_track", plan)
        # But no tone, expertise, profile_read, or profile_update
        self.assertNotIn("tone_override", plan)
        self.assertNotIn("tone_detect", plan)
        self.assertNotIn("expertise_override", plan)
        self.assertNotIn("profile_read", plan)
        self.assertNotIn("profile_update", plan)


# ---------------------------------------------------------------------------
# execute
# ---------------------------------------------------------------------------

class TestExecute(unittest.TestCase):
    """Execution logic — the agent produces the right result."""

    def test_tone_override_in_result(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("be formal")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data.get("effective_tone"), "formal")
        self.assertIn("tone-override", result.sources)

    def test_tone_detect_in_result(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("Could you please advise on the tax rules?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data.get("effective_tone"), "formal")

    def test_tone_fallback_to_stored(self):
        from anora_core.profile.models import UserProfile
        profile = UserProfile(user_id="default", tone_preference="formal")
        store = _FakeProfileStore(profile=profile)
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("generic query no tone signals")
        result = agent.run(ctx)
        self.assertEqual(result.data.get("effective_tone"), "formal")

    def test_expertise_override_in_result(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("explain simply what is DNS")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data.get("effective_expertise"), "beginner")
        self.assertIn("expertise-override", result.sources)

    def test_expertise_fallback_to_stored(self):
        from anora_core.profile.models import UserProfile
        profile = UserProfile(user_id="default", expertise_level="expert")
        store = _FakeProfileStore(profile=profile)
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("generic query")
        result = agent.run(ctx)
        self.assertEqual(result.data.get("effective_expertise"), "expert")

    def test_expertise_default_intermediate(self):
        """Without a profile store, expertise defaults to intermediate."""
        agent = _make_agent(profile_store=None)
        ctx = _make_ctx("generic query")
        result = agent.run(ctx)
        self.assertEqual(result.data.get("effective_expertise"), "intermediate")

    def test_language_switch_audit(self):
        """When language usage triggers auto-switch, audit is called."""
        from anora_core.profile.models import UserProfile
        # Set up profile already at the threshold
        counts = {"dutch": 49, "english": 1}
        profile = UserProfile(
            user_id="default",
            language_usage_counts=counts,
            preferred_language="english",
        )
        store = _FakeProfileStore(profile=profile)
        audit_calls = []
        agent = _make_agent(
            profile_store=store,
            audit_fn=lambda evt, **kw: audit_calls.append(evt),
        )
        ctx = _make_ctx("some query", language="dutch")
        result = agent.run(ctx)
        # After 50 dutch queries (49+1), with ratio 50/51 > 0.6, should switch
        self.assertEqual(result.data.get("language_switched"), "dutch")
        self.assertIn("language-switch", result.sources)
        self.assertTrue(any(
            evt.get("type") == "language_auto_switch" for evt in audit_calls
        ))

    def test_profile_read(self):
        from anora_core.profile.models import UserProfile
        profile = UserProfile(
            user_id="test_user",
            preferred_language="dutch",
            expertise_level="expert",
            tone_preference="formal",
            region="flanders",
        )
        store = _FakeProfileStore(profile=profile)
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("show my profile")
        result = agent.run(ctx)
        self.assertIn("profile-read", result.sources)
        snapshot = result.data.get("profile_snapshot")
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot["preferred_language"], "dutch")
        self.assertEqual(snapshot["expertise_level"], "expert")
        self.assertEqual(snapshot["tone_preference"], "formal")
        self.assertEqual(snapshot["region"], "flanders")

    def test_profile_read_body_contains_summary(self):
        from anora_core.profile.models import UserProfile
        profile = UserProfile(user_id="default", expertise_level="beginner")
        store = _FakeProfileStore(profile=profile)
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("my profile")
        result = agent.run(ctx)
        self.assertIn("Your profile:", result.body)
        self.assertIn("beginner", result.body.lower())

    def test_profile_update_expertise(self):
        store = _FakeProfileStore()
        audit_calls = []
        agent = _make_agent(
            profile_store=store,
            audit_fn=lambda evt, **kw: audit_calls.append(evt),
        )
        ctx = _make_ctx("set my expertise to expert")
        result = agent.run(ctx)
        self.assertIn("profile-update", result.sources)
        self.assertEqual(result.data["profile_updated"]["expertise_level"], "expert")
        self.assertEqual(store._profile.expertise_level, "expert")
        self.assertTrue(store._saved)
        self.assertTrue(any(
            evt.get("type") == "profile_update" for evt in audit_calls
        ))

    def test_profile_update_tone(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("set my tone to formal")
        result = agent.run(ctx)
        self.assertIn("profile-update", result.sources)
        self.assertEqual(result.data["profile_updated"]["tone_preference"], "formal")
        self.assertEqual(store._profile.tone_preference, "formal")

    def test_profile_update_language(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("change my language to french")
        result = agent.run(ctx)
        self.assertIn("profile-update", result.sources)
        self.assertEqual(result.data["profile_updated"]["preferred_language"], "french")

    def test_no_profile_store_graceful(self):
        """Without a profile store, execute still returns a valid result."""
        agent = _make_agent(profile_store=None)
        ctx = _make_ctx("explain simply what is TCP")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data.get("effective_expertise"), "beginner")

    def test_empty_result_for_neutral(self):
        """A neutral query gets declined — profile agent only handles
        profile-related queries."""
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("hello there")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_neutral_with_require_flag(self):
        """When coordinator forces profile via extra, neutral query succeeds."""
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("hello there", extra={"require_profile": True})
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("effective_expertise", result.data)
        self.assertIn("effective_tone", result.data)

    def test_confidence_scales_with_sources(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        # Query that triggers multiple sources
        ctx = _make_ctx("show my profile and be formal")
        result = agent.run(ctx)
        # Multiple sources should give higher confidence
        self.assertGreater(result.confidence, 0.5)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain(unittest.TestCase):
    """Explain output formatting."""

    def test_explain_success_tone(self):
        agent = _make_agent()
        result = AgentResult.success(
            "Tone override: formal",
            sources=["tone-override"],
            data={"effective_tone": "formal", "effective_expertise": "intermediate"},
        )
        explanation = agent.explain(result)
        self.assertIn("profile", explanation)
        self.assertIn("tone=formal", explanation)

    def test_explain_success_expertise(self):
        agent = _make_agent()
        result = AgentResult.success(
            "Expertise override: beginner",
            sources=["expertise-override"],
            data={"effective_expertise": "beginner"},
        )
        explanation = agent.explain(result)
        self.assertIn("expertise=beginner", explanation)

    def test_explain_profile_update(self):
        agent = _make_agent()
        result = AgentResult.success(
            "Updated",
            sources=["profile-update"],
            data={"profile_updated": {"expertise_level": "expert"}},
        )
        explanation = agent.explain(result)
        self.assertIn("updated", explanation)
        self.assertIn("expertise_level", explanation)

    def test_explain_profile_read(self):
        agent = _make_agent()
        result = AgentResult.success(
            "Your profile: ...",
            sources=["profile-read"],
            data={"profile_snapshot": {"user_id": "test"}},
        )
        explanation = agent.explain(result)
        self.assertIn("profile read", explanation)

    def test_explain_language_switch(self):
        agent = _make_agent()
        result = AgentResult.success(
            "Switched",
            sources=["language-switch"],
            data={"language_switched": "dutch"},
        )
        explanation = agent.explain(result)
        self.assertIn("lang→dutch", explanation)

    def test_explain_declined(self):
        agent = _make_agent()
        result = AgentResult.declined("not profile")
        explanation = agent.explain(result)
        self.assertIn("declined", explanation)

    def test_explain_error(self):
        agent = _make_agent()
        result = AgentResult.error("boom")
        explanation = agent.explain(result)
        self.assertIn("error", explanation)
        self.assertIn("boom", explanation)

    def test_explain_no_adaptation(self):
        agent = _make_agent()
        result = AgentResult.success("", data={})
        explanation = agent.explain(result)
        self.assertIn("no adaptation needed", explanation)


# ---------------------------------------------------------------------------
# run() lifecycle integration
# ---------------------------------------------------------------------------

class TestRunLifecycle(unittest.TestCase):
    """Full run() lifecycle — can_handle → plan → execute."""

    def test_run_declined_for_unrelated(self):
        agent = _make_agent()
        ctx = _make_ctx("play some music")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_success_for_tone_override(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("be formal please")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data["effective_tone"], "formal")

    def test_run_success_for_profile_read(self):
        from anora_core.profile.models import UserProfile
        profile = UserProfile(user_id="default", region="brussels")
        store = _FakeProfileStore(profile=profile)
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("what are my preferences?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("profile-read", result.sources)

    def test_run_success_for_profile_update(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("set my expertise to beginner")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(store._profile.expertise_level, "beginner")

    def test_trace_records_phases(self):
        store = _FakeProfileStore()
        agent = _make_agent(profile_store=store)
        ctx = _make_ctx("show my profile")
        result = agent.run(ctx)
        # Trace should have entries for can_handle, plan, execute
        phases = [e.phase for e in ctx.trace.entries]
        self.assertIn("can_handle", phases)
        self.assertIn("plan", phases)
        self.assertIn("execute", phases)


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

class TestNormalization(unittest.TestCase):
    """Normalization of multilingual values."""

    def test_expertise_french_beginner(self):
        from anora_core.agents.profile_agent import _normalize_expertise
        self.assertEqual(_normalize_expertise("débutant"), "beginner")

    def test_expertise_unknown_defaults_intermediate(self):
        from anora_core.agents.profile_agent import _normalize_expertise
        self.assertEqual(_normalize_expertise("xyz"), "intermediate")

    def test_tone_dutch_formal(self):
        from anora_core.agents.profile_agent import _normalize_tone
        self.assertEqual(_normalize_tone("formeel"), "formal")

    def test_tone_french_casual(self):
        from anora_core.agents.profile_agent import _normalize_tone
        self.assertEqual(_normalize_tone("décontracté"), "casual")

    def test_tone_unknown_defaults_casual(self):
        from anora_core.agents.profile_agent import _normalize_tone
        self.assertEqual(_normalize_tone("xyz"), "casual")

    def test_language_dutch_variations(self):
        from anora_core.agents.profile_agent import _normalize_language
        self.assertEqual(_normalize_language("nederlands"), "dutch")
        self.assertEqual(_normalize_language("néerlandais"), "dutch")
        self.assertEqual(_normalize_language("dutch"), "dutch")

    def test_language_french_variations(self):
        from anora_core.agents.profile_agent import _normalize_language
        self.assertEqual(_normalize_language("français"), "french")
        self.assertEqual(_normalize_language("frans"), "french")

    def test_language_unknown_passthrough(self):
        from anora_core.agents.profile_agent import _normalize_language
        self.assertEqual(_normalize_language("German"), "german")


# ---------------------------------------------------------------------------
# Import from package
# ---------------------------------------------------------------------------

class TestImport(unittest.TestCase):
    """ProfileAgent is importable from the agents package."""

    def test_import_from_package(self):
        from anora_core.agents import ProfileAgent
        self.assertIsNotNone(ProfileAgent)

    def test_in_all(self):
        import anora_core.agents as agents
        self.assertIn("ProfileAgent", agents.__all__)


if __name__ == "__main__":
    unittest.main()
