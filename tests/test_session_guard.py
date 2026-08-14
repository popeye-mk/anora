"""
tests/test_session_guard.py

Tests for anora_core/security/session_guard.py

Covers:
  - Session creation: crypto-random IDs, uniqueness
  - Session fixation: unknown IDs rejected, IDs never accepted from client
  - Session replay: invalidated/expired IDs rejected with alert
  - Session hijacking: context mismatch detected
  - Concurrent IP abuse: multiple IPs flagged, >2 IPs invalidates session
  - Session expiry: old sessions rejected
  - Session rotation: old ID invalidated, new ID issued on privilege elevation
  - Force logout: all sessions for user cleared
  - Thread safety: concurrent validation doesn't corrupt state
  - Legitimate usage: normal create → validate → invalidate flow
"""

import pytest
import time
import threading

from anora_core.security.session_guard import (
    SessionGuard,
    build_context_hash,
    get_session_guard,
)


@pytest.fixture
def guard():
    return SessionGuard(max_age=3600, max_concurrent_ips=1)


@pytest.fixture
def short_guard():
    """Guard with very short expiry for expiry tests."""
    return SessionGuard(max_age=0.05, max_concurrent_ips=1)  # 50ms


CTX = build_context_hash("user_alice", "Anora-Voice/1.0")
CTX2 = build_context_hash("user_bob", "Anora-Web/1.0")


# ===========================================================================
# Session creation
# ===========================================================================

class TestSessionCreation:

    def test_creates_session_returns_string(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        assert isinstance(sid, str)
        assert len(sid) > 0

    def test_session_ids_are_unique(self, guard):
        ids = {guard.create_session("alice", CTX) for _ in range(50)}
        assert len(ids) == 50

    def test_session_id_is_hex(self, guard):
        sid = guard.create_session("alice", CTX)
        assert all(c in "0123456789abcdef" for c in sid)

    def test_session_id_length(self, guard):
        sid = guard.create_session("alice", CTX)
        assert len(sid) == 32  # 16 bytes = 32 hex chars

    def test_active_count_increments(self, guard):
        before = guard.active_count
        guard.create_session("alice", CTX)
        assert guard.active_count == before + 1


# ===========================================================================
# Normal validate flow
# ===========================================================================

class TestNormalValidation:

    def test_valid_session_passes(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        r = guard.validate(sid, CTX, ip="192.168.1.10")
        assert r.valid

    def test_valid_session_returns_record(self, guard):
        sid = guard.create_session("alice", CTX)
        r = guard.validate(sid, CTX)
        assert r.session is not None
        assert r.session.user == "alice"

    def test_no_session_id_rejected(self, guard):
        r = guard.validate("", CTX)
        assert not r.valid
        assert r.reason == "no_session_id"

    def test_none_session_id_rejected(self, guard):
        r = guard.validate(None, CTX)
        assert not r.valid


# ===========================================================================
# Session fixation
# ===========================================================================

class TestSessionFixation:

    def test_unknown_id_rejected(self, guard):
        r = guard.validate("deadbeefdeadbeefdeadbeefdeadbeef", CTX)
        assert not r.valid
        assert r.reason == "unknown_session_id"

    def test_unknown_id_triggers_alert(self, guard):
        r = guard.validate("deadbeefdeadbeefdeadbeefdeadbeef", CTX)
        assert r.alert
        assert r.alert_type == "session_fixation"

    def test_attacker_cannot_preset_id(self, guard):
        """Attacker tries to use an ID they chose themselves."""
        attacker_id = "aaaa" * 8  # attacker-chosen ID
        r = guard.validate(attacker_id, CTX, ip="1.2.3.4")
        assert not r.valid
        assert r.alert_type == "session_fixation"

    def test_sequential_id_rejected(self, guard):
        """Sequential/predictable IDs not issued by us are rejected."""
        r = guard.validate("00000000000000000000000000000001", CTX)
        assert not r.valid


# ===========================================================================
# Session replay
# ===========================================================================

class TestSessionReplay:

    def test_replay_after_invalidation_rejected(self, guard):
        sid = guard.create_session("alice", CTX)
        guard.invalidate(sid, reason="logout")
        r = guard.validate(sid, CTX)
        assert not r.valid
        assert r.alert
        assert r.alert_type == "session_replay"

    def test_replay_after_rotation_rejected(self, guard):
        sid = guard.create_session("alice", CTX)
        new_sid = guard.rotate(sid, CTX)
        # Old ID should now be rejected
        r = guard.validate(sid, CTX)
        assert not r.valid
        assert r.alert

    def test_new_id_from_rotation_valid(self, guard):
        sid = guard.create_session("alice", CTX)
        new_sid = guard.rotate(sid, CTX)
        assert new_sid is not None
        r = guard.validate(new_sid, CTX)
        assert r.valid

    def test_replay_after_expiry(self, short_guard):
        sid = short_guard.create_session("alice", CTX)
        time.sleep(0.1)  # wait for expiry
        r = short_guard.validate(sid, CTX)
        assert not r.valid

    def test_expired_session_removed_from_active(self, short_guard):
        sid = short_guard.create_session("alice", CTX)
        time.sleep(0.1)
        short_guard.validate(sid, CTX)  # triggers cleanup
        assert short_guard.active_count == 0


# ===========================================================================
# Session hijacking (context mismatch)
# ===========================================================================

class TestSessionHijacking:

    def test_different_context_rejected(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        # Attacker uses alice's session ID but from different context
        r = guard.validate(sid, CTX2, ip="10.0.0.1")
        assert not r.valid
        assert r.reason == "context_mismatch"
        assert r.alert_type == "session_hijacking"

    def test_same_context_passes(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        r = guard.validate(sid, CTX, ip="192.168.1.10")
        assert r.valid

    def test_no_context_hash_skips_check(self, guard):
        """If context hash is empty, skip binding check (voice mode)."""
        sid = guard.create_session("alice", "", ip="192.168.1.10")
        r = guard.validate(sid, "", ip="192.168.1.10")
        assert r.valid


# ===========================================================================
# Concurrent IP detection
# ===========================================================================

class TestConcurrentIPs:

    def test_two_ips_triggers_alert(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        r = guard.validate(sid, CTX, ip="192.168.1.20")
        assert r.alert
        assert r.alert_type == "concurrent_ip_warning"
        assert r.valid  # warning only, not blocked at 2 IPs

    def test_three_ips_invalidates_session(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        guard.validate(sid, CTX, ip="192.168.1.20")  # 2nd IP
        r = guard.validate(sid, CTX, ip="10.0.0.1")  # 3rd IP
        assert not r.valid
        assert r.alert_type == "session_hijacking"

    def test_same_ip_repeated_not_flagged(self, guard):
        sid = guard.create_session("alice", CTX, ip="192.168.1.10")
        r1 = guard.validate(sid, CTX, ip="192.168.1.10")
        r2 = guard.validate(sid, CTX, ip="192.168.1.10")
        assert r1.valid and not r1.alert
        assert r2.valid and not r2.alert


# ===========================================================================
# Session rotation
# ===========================================================================

class TestSessionRotation:

    def test_rotate_returns_new_id(self, guard):
        sid = guard.create_session("alice", CTX)
        new_sid = guard.rotate(sid, CTX)
        assert new_sid is not None
        assert new_sid != sid

    def test_rotate_nonexistent_returns_none(self, guard):
        result = guard.rotate("nonexistent" * 3, CTX)
        assert result is None

    def test_rotate_preserves_user(self, guard):
        sid = guard.create_session("alice", CTX)
        new_sid = guard.rotate(sid, CTX)
        r = guard.validate(new_sid, CTX)
        assert r.session.user == "alice"

    def test_active_count_stable_after_rotation(self, guard):
        sid = guard.create_session("alice", CTX)
        before = guard.active_count
        guard.rotate(sid, CTX)
        assert guard.active_count == before  # old gone, new added


# ===========================================================================
# Invalidation
# ===========================================================================

class TestInvalidation:

    def test_invalidate_returns_true(self, guard):
        sid = guard.create_session("alice", CTX)
        assert guard.invalidate(sid) is True

    def test_invalidate_nonexistent_returns_false(self, guard):
        assert guard.invalidate("nonexistent") is False

    def test_invalidate_all_for_user(self, guard):
        s1 = guard.create_session("alice", CTX)
        s2 = guard.create_session("alice", CTX)
        guard.create_session("bob", CTX2)
        count = guard.invalidate_all_for_user("alice")
        assert count == 2
        assert not guard.validate(s1, CTX).valid
        assert not guard.validate(s2, CTX).valid

    def test_invalidate_all_does_not_affect_other_users(self, guard):
        guard.create_session("alice", CTX)
        bob_sid = guard.create_session("bob", CTX2)
        guard.invalidate_all_for_user("alice")
        r = guard.validate(bob_sid, CTX2)
        assert r.valid


# ===========================================================================
# Purge expired
# ===========================================================================

class TestPurge:

    def test_purge_removes_expired(self, short_guard):
        short_guard.create_session("alice", CTX)
        short_guard.create_session("bob", CTX2)
        time.sleep(0.1)
        removed = short_guard.purge_expired()
        assert removed == 2
        assert short_guard.active_count == 0

    def test_purge_keeps_valid(self, guard):
        guard.create_session("alice", CTX)
        removed = guard.purge_expired()
        assert removed == 0
        assert guard.active_count == 1


# ===========================================================================
# Thread safety
# ===========================================================================

class TestThreadSafety:

    def test_concurrent_creates_are_safe(self, guard):
        results = []
        errors = []

        def create():
            try:
                sid = guard.create_session("alice", CTX)
                results.append(sid)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=create) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len(results) == 20
        assert len(set(results)) == 20  # all unique

    def test_concurrent_validates_are_safe(self, guard):
        sid = guard.create_session("alice", CTX)
        results = []
        errors = []

        def validate():
            try:
                r = guard.validate(sid, CTX)
                results.append(r.valid)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=validate) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0


# ===========================================================================
# Context hash helper
# ===========================================================================

class TestContextHash:

    def test_same_inputs_same_hash(self):
        h1 = build_context_hash("alice", "voice")
        h2 = build_context_hash("alice", "voice")
        assert h1 == h2

    def test_different_users_different_hash(self):
        h1 = build_context_hash("alice", "voice")
        h2 = build_context_hash("bob", "voice")
        assert h1 != h2

    def test_returns_string(self):
        h = build_context_hash("alice")
        assert isinstance(h, str)

    def test_empty_user_agent_ok(self):
        h = build_context_hash("alice", "")
        assert isinstance(h, str)


# ===========================================================================
# Singleton
# ===========================================================================

class TestSingleton:

    def test_get_session_guard_returns_instance(self):
        g = get_session_guard()
        assert isinstance(g, SessionGuard)

    def test_get_session_guard_is_reused(self):
        g1 = get_session_guard()
        g2 = get_session_guard()
        assert g1 is g2
