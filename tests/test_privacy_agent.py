"""Tests for PrivacyAgent — privacy, audit, encryption, and vault domain agent.

Covers:
- can_handle: privacy/audit/encryption/vault phrases (trilingual), rejects unrelated
- plan: classifies into correct sub-domain
- execute: routes to correct handler, handles missing dependencies gracefully
- collaboration flows: PrivacyAgent → MemoryAgent
- registration in AgentRegistry
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from anora_core.agents.privacy_agent import (
    PrivacyAgent,
    _ALL_PRIVACY_KEYWORDS,
    _AUDIT_KEYWORDS,
    _ENCRYPTION_KEYWORDS,
    _PLAN_AUDIT,
    _PLAN_ENCRYPTION,
    _PLAN_PRIVACY,
    _PLAN_VAULT,
    _PRIVACY_KEYWORDS,
    _VAULT_KEYWORDS,
)
from anora_core.agents.base import AgentCapability
from anora_core.agents.collaboration import ALLOWED_FLOWS, CollaborationPolicy
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _noop_audit(*args, **kwargs):
    """No-op audit function for testing."""
    pass


def _make_ctx(text: str, **extra_kw) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    return AgentContext(
        user_text=text,
        normalized_query=text.lower().strip(),
        language="english",
        trace=AgentTrace(),
        extra=extra_kw,
    )


@pytest.fixture
def agent() -> PrivacyAgent:
    """Return a PrivacyAgent with no-op audit and no dependencies."""
    return PrivacyAgent(cfg={}, audit_fn=_noop_audit)


@pytest.fixture
def agent_full() -> PrivacyAgent:
    """Return a PrivacyAgent with mock dependencies wired up."""
    mock_report = MagicMock()
    mock_report.issues = []
    mock_report.encryption_enabled = True
    mock_report.vault_document_count = 3
    mock_report.external_bytes_sent = 0

    mock_audit_report = MagicMock()
    mock_audit_check = MagicMock()
    mock_audit_check.passed = True
    mock_audit_check.name = "no_unencrypted_pii"
    mock_audit_check.detail = "OK"
    mock_audit_report.checks = [mock_audit_check]

    mock_vault = MagicMock()
    mock_doc = MagicMock()
    mock_doc.name = "Fire Insurance"
    mock_doc.category = "insurance"
    mock_vault.list_documents.return_value = [mock_doc]

    return PrivacyAgent(
        cfg={"encryption_enabled": True},
        audit_fn=_noop_audit,
        privacy_report_fn=MagicMock(return_value=mock_report),
        full_audit_fn=MagicMock(return_value=mock_audit_report),
        vault=mock_vault,
    )


# ---------------------------------------------------------------------------
# Metadata tests
# ---------------------------------------------------------------------------

class TestPrivacyAgentMetadata:
    """Test agent name, capability, and priority."""

    def test_name(self, agent: PrivacyAgent):
        assert agent.name == "privacy"

    def test_capability_domains(self, agent: PrivacyAgent):
        cap = agent.capability
        assert isinstance(cap, AgentCapability)
        assert "privacy" in cap.domains
        assert "audit" in cap.domains
        assert "encryption" in cap.domains
        assert "vault" in cap.domains

    def test_priority(self, agent: PrivacyAgent):
        assert agent.capability.priority == 6

    def test_priority_lower_than_smart_home(self, agent: PrivacyAgent):
        """PrivacyAgent (6) should be checked before SmartHomeAgent (8)."""
        assert agent.capability.priority < 8

    def test_priority_higher_than_safety(self, agent: PrivacyAgent):
        """PrivacyAgent (6) should be checked after SafetyAgent (0)."""
        assert agent.capability.priority > 0


# ---------------------------------------------------------------------------
# can_handle — privacy phrases (trilingual)
# ---------------------------------------------------------------------------

class TestCanHandlePrivacy:
    """Privacy phrase detection — trilingual."""

    def test_empty_input_declined(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx(""))

    def test_whitespace_only_declined(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("   "))

    # -- English privacy phrases --

    def test_privacy_status_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("privacy status"))

    def test_how_private_am_i_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("how private am I?"))

    def test_privacy_audit_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("run a privacy audit"))

    def test_encryption_status_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("encryption status"))

    def test_vault_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("what documents do I have?"))

    def test_store_document_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("store my fire insurance"))

    def test_where_is_my_en(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("where is my insurance?"))

    # -- Dutch privacy phrases --

    def test_privacy_status_nl(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("hoe privé ben ik"))

    def test_versleuteling_nl(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("versleuteling status"))

    def test_kluis_nl(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("welke documenten heb ik in mijn kluis?"))

    # -- French privacy phrases --

    def test_confidentialite_fr(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("statut de confidentialité"))

    def test_audit_fr(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("audit de confidentialité"))

    def test_coffre_fort_fr(self, agent: PrivacyAgent):
        assert agent.can_handle(_make_ctx("coffre-fort numérique"))


# ---------------------------------------------------------------------------
# can_handle — negative cases
# ---------------------------------------------------------------------------

class TestCanHandleRejectsUnrelated:
    """PrivacyAgent must NOT handle unrelated queries."""

    def test_weather(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("what's the weather?"))

    def test_joke(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("tell me a joke"))

    def test_how_are_you(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("how are you"))

    def test_grocery_list(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("add milk to the grocery list"))

    def test_set_timer(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("set a timer for 5 minutes"))

    def test_emergency(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("I smell gas"))

    def test_medication(self, agent: PrivacyAgent):
        assert not agent.can_handle(_make_ctx("I took my pills"))


# ---------------------------------------------------------------------------
# plan — classification
# ---------------------------------------------------------------------------

class TestPlan:
    """plan() should classify into the correct sub-domain."""

    def test_plan_privacy_status(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("how private am I?"))
        assert plan is not None
        assert plan.get(_PLAN_PRIVACY) is True

    def test_plan_audit(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("run a privacy audit"))
        assert plan is not None
        assert plan.get(_PLAN_AUDIT) is True

    def test_plan_encryption(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("encryption status"))
        assert plan is not None
        assert plan.get(_PLAN_ENCRYPTION) is True

    def test_plan_vault(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("what documents do I have?"))
        assert plan is not None
        assert plan.get(_PLAN_VAULT) is True

    def test_plan_audit_takes_priority_over_privacy(self, agent: PrivacyAgent):
        """'privacy audit' matches both audit and privacy — audit wins."""
        plan = agent.plan(_make_ctx("privacy audit"))
        assert plan is not None
        assert plan.get(_PLAN_AUDIT) is True
        assert _PLAN_PRIVACY not in plan

    def test_plan_unrelated_returns_none(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("what's the weather?"))
        assert plan is None

    def test_plan_deep_audit_en(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("deep audit"))
        assert plan is not None
        assert plan.get(_PLAN_AUDIT) is True

    def test_plan_vault_store_my(self, agent: PrivacyAgent):
        plan = agent.plan(_make_ctx("store my fire insurance"))
        assert plan is not None
        assert plan.get(_PLAN_VAULT) is True


# ---------------------------------------------------------------------------
# execute — routing + result contents
# ---------------------------------------------------------------------------

class TestExecute:
    """execute() should route to the correct handler."""

    def test_execute_no_plan_declined(self, agent: PrivacyAgent):
        result = agent.execute(_make_ctx(""), plan=None)
        assert result.status == AgentStatus.DECLINED

    def test_execute_empty_plan_declined(self, agent: PrivacyAgent):
        result = agent.execute(_make_ctx(""), plan={})
        assert result.status == AgentStatus.DECLINED

    # -- Privacy status --

    def test_execute_privacy_status_with_fn(self, agent_full: PrivacyAgent):
        result = agent_full.execute(
            _make_ctx("how private am I?"),
            plan={_PLAN_PRIVACY: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "0 bytes sent externally" in result.body
        assert result.data["type"] == "privacy_status"

    def test_execute_privacy_status_no_fn(self, agent: PrivacyAgent):
        result = agent.execute(
            _make_ctx("how private am I?"),
            plan={_PLAN_PRIVACY: True},
        )
        assert result.status == AgentStatus.PARTIAL
        assert "not configured" in result.body

    # -- Audit --

    def test_execute_audit_all_pass(self, agent_full: PrivacyAgent):
        result = agent_full.execute(
            _make_ctx("run a privacy audit"),
            plan={_PLAN_AUDIT: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "all" in result.body.lower()
        assert "passed" in result.body.lower()
        assert result.data["failed"] == 0

    def test_execute_audit_with_failures(self):
        mock_report = MagicMock()
        check_ok = MagicMock(passed=True, name="check_ok", detail="OK")
        check_fail = MagicMock(
            passed=False, name="stale_blocklists",
            detail="Blocklists older than 30 days",
        )
        mock_report.checks = [check_ok, check_fail]

        agent = PrivacyAgent(
            cfg={},
            audit_fn=_noop_audit,
            full_audit_fn=MagicMock(return_value=mock_report),
        )
        result = agent.execute(
            _make_ctx("run a privacy audit"),
            plan={_PLAN_AUDIT: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert result.data["failed"] == 1
        assert "1 of 2" in result.body

    def test_execute_audit_no_fn(self, agent: PrivacyAgent):
        result = agent.execute(
            _make_ctx("run a privacy audit"),
            plan={_PLAN_AUDIT: True},
        )
        assert result.status == AgentStatus.PARTIAL
        assert "not configured" in result.body

    # -- Vault --

    def test_execute_vault_with_docs(self, agent_full: PrivacyAgent):
        result = agent_full.execute(
            _make_ctx("what documents do I have?"),
            plan={_PLAN_VAULT: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "Fire Insurance" in result.body
        assert result.data["document_count"] == 1

    def test_execute_vault_empty(self):
        mock_vault = MagicMock()
        mock_vault.list_documents.return_value = []
        agent = PrivacyAgent(
            cfg={},
            audit_fn=_noop_audit,
            vault=mock_vault,
        )
        result = agent.execute(
            _make_ctx("what documents do I have?"),
            plan={_PLAN_VAULT: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "empty" in result.body.lower()

    def test_execute_vault_no_vault(self, agent: PrivacyAgent):
        result = agent.execute(
            _make_ctx("what documents do I have?"),
            plan={_PLAN_VAULT: True},
        )
        assert result.status == AgentStatus.PARTIAL
        assert "not configured" in result.body

    # -- Encryption --

    def test_execute_encryption_enabled(self, agent_full: PrivacyAgent):
        result = agent_full.execute(
            _make_ctx("encryption status"),
            plan={_PLAN_ENCRYPTION: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "enabled" in result.body.lower()
        assert result.data["enabled"] is True

    def test_execute_encryption_disabled(self, agent: PrivacyAgent):
        result = agent.execute(
            _make_ctx("encryption status"),
            plan={_PLAN_ENCRYPTION: True},
        )
        assert result.status == AgentStatus.SUCCESS
        assert "disabled" in result.body.lower()
        assert result.data["enabled"] is False


# ---------------------------------------------------------------------------
# execute — error handling
# ---------------------------------------------------------------------------

class TestExecuteErrors:
    """execute() handles exceptions gracefully."""

    def test_privacy_report_fn_raises(self):
        agent = PrivacyAgent(
            cfg={},
            audit_fn=_noop_audit,
            privacy_report_fn=MagicMock(side_effect=RuntimeError("boom")),
        )
        result = agent.execute(
            _make_ctx("how private am I?"),
            plan={_PLAN_PRIVACY: True},
        )
        assert result.status == AgentStatus.ERROR
        assert "boom" in result.error_message

    def test_full_audit_fn_raises(self):
        agent = PrivacyAgent(
            cfg={},
            audit_fn=_noop_audit,
            full_audit_fn=MagicMock(side_effect=RuntimeError("audit crash")),
        )
        result = agent.execute(
            _make_ctx("run a privacy audit"),
            plan={_PLAN_AUDIT: True},
        )
        assert result.status == AgentStatus.ERROR
        assert "audit crash" in result.error_message

    def test_vault_raises(self):
        mock_vault = MagicMock()
        mock_vault.list_documents.side_effect = OSError("disk error")
        agent = PrivacyAgent(
            cfg={},
            audit_fn=_noop_audit,
            vault=mock_vault,
        )
        result = agent.execute(
            _make_ctx("what documents do I have?"),
            plan={_PLAN_VAULT: True},
        )
        assert result.status == AgentStatus.ERROR
        assert "disk error" in result.error_message


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain:
    """explain() returns human-readable summaries."""

    def test_explain_privacy_status_clean(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "privacy_status", "issues": []},
        )
        assert "all clear" in agent.explain(result)

    def test_explain_privacy_status_issues(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "privacy_status", "issues": ["stale blocklists"]},
        )
        assert "1 issue" in agent.explain(result)

    def test_explain_audit_all_pass(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "audit", "total_checks": 8, "failed": 0},
        )
        explanation = agent.explain(result)
        assert "8" in explanation
        assert "passed" in explanation

    def test_explain_audit_failures(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "audit", "total_checks": 8, "failed": 2},
        )
        explanation = agent.explain(result)
        assert "2/8" in explanation
        assert "failed" in explanation

    def test_explain_vault(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "vault", "document_count": 5},
        )
        assert "5 document" in agent.explain(result)

    def test_explain_encryption_enabled(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "encryption", "enabled": True},
        )
        assert "enabled" in agent.explain(result)

    def test_explain_encryption_disabled(self, agent: PrivacyAgent):
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="ok",
            data={"type": "encryption", "enabled": False},
        )
        assert "disabled" in agent.explain(result)


# ---------------------------------------------------------------------------
# run() lifecycle — full integration
# ---------------------------------------------------------------------------

class TestRunLifecycle:
    """Test the full can_handle → plan → execute lifecycle via run()."""

    def test_run_privacy_status(self, agent_full: PrivacyAgent):
        result = agent_full.run(_make_ctx("how private am I?"))
        assert result.status == AgentStatus.SUCCESS
        assert result.agent_name == "privacy"

    def test_run_audit(self, agent_full: PrivacyAgent):
        result = agent_full.run(_make_ctx("run a privacy audit"))
        assert result.status == AgentStatus.SUCCESS
        assert "passed" in result.body.lower()

    def test_run_vault(self, agent_full: PrivacyAgent):
        result = agent_full.run(_make_ctx("what documents do I have?"))
        assert result.status == AgentStatus.SUCCESS
        assert "Fire Insurance" in result.body

    def test_run_encryption(self, agent_full: PrivacyAgent):
        result = agent_full.run(_make_ctx("encryption status"))
        assert result.status == AgentStatus.SUCCESS

    def test_run_unrelated_declined(self, agent: PrivacyAgent):
        result = agent.run(_make_ctx("what's the weather?"))
        assert result.status == AgentStatus.DECLINED


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

class TestRegistration:
    """PrivacyAgent can be registered in AgentRegistry."""

    def test_register_in_registry(self, agent: PrivacyAgent):
        registry = AgentRegistry()
        registry.register(agent)
        found = registry.get("privacy")
        assert found is agent

    def test_registered_with_correct_priority(self, agent: PrivacyAgent):
        registry = AgentRegistry()
        registry.register(agent)
        found = registry.get("privacy")
        assert found.capability.priority == 6


# ---------------------------------------------------------------------------
# Collaboration flows
# ---------------------------------------------------------------------------

class TestCollaborationFlows:
    """PrivacyAgent collaboration policy."""

    def test_privacy_to_memory_allowed(self):
        assert ("privacy", "memory") in ALLOWED_FLOWS

    def test_privacy_to_random_not_allowed(self):
        assert ("privacy", "random_agent") not in ALLOWED_FLOWS

    def test_collaboration_policy_validates(self):
        policy = CollaborationPolicy()
        assert policy.is_allowed("privacy", "memory")
        assert not policy.is_allowed("privacy", "safety")


# ---------------------------------------------------------------------------
# Keyword coverage sanity
# ---------------------------------------------------------------------------

class TestKeywordCoverage:
    """Ensure keyword tuples are non-empty and well-formed."""

    def test_privacy_keywords_non_empty(self):
        assert len(_PRIVACY_KEYWORDS) > 0

    def test_audit_keywords_non_empty(self):
        assert len(_AUDIT_KEYWORDS) > 0

    def test_encryption_keywords_non_empty(self):
        assert len(_ENCRYPTION_KEYWORDS) > 0

    def test_vault_keywords_non_empty(self):
        assert len(_VAULT_KEYWORDS) > 0

    def test_all_keywords_is_superset(self):
        combined = set(
            _PRIVACY_KEYWORDS + _AUDIT_KEYWORDS
            + _ENCRYPTION_KEYWORDS + _VAULT_KEYWORDS
        )
        assert combined == set(_ALL_PRIVACY_KEYWORDS)

    def test_no_empty_strings_in_keywords(self):
        for kw in _ALL_PRIVACY_KEYWORDS:
            assert kw.strip(), f"Empty or whitespace-only keyword found: {kw!r}"
