"""
Validation Tests for Cache, Token, and Approval Systems
========================================================

Tests for:
1. Knowledge Cache (TTL, max items, pruning, expiry)
2. Token Manager (issue, validate, purge, revoke, revoke_all)
3. Session Approval Cache (approve, is_approved, purge)

Run: python -m pytest tests/test_cache_token_approval.py -v
"""

import os
import sys
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import anora
from anora_core.knowledge import cache as _cache_mod
from anora_core.utils import flush_deferred_writes


class TestKnowledgeCache(unittest.TestCase):
    """Test knowledge cache TTL, max items, and pruning behavior."""

    def setUp(self):
        """Reset cache before each test."""
        # Flush any pending deferred writes from prior tests so background
        # thread doesn't race with our save_json on the same .tmp file.
        flush_deferred_writes()
        # Reset the actual cache module state (moved from anora.py during refactoring).
        _cache_mod._knowledge_cache = None
        _cache_mod._knowledge_lru.clear()
        _cache_mod._knowledge_cache_last_maintain = 0
        # Use a temp file for the cache so tests don't collide with each
        # other or with the background write-flusher on the real path.
        self._tmp_dir = tempfile.mkdtemp()
        self._tmp_cache = os.path.join(self._tmp_dir, "test_knowledge_cache.json")
        anora.CFG["knowledge_cache_file"] = self._tmp_cache
        anora.CFG["knowledge_cache_ttl_seconds"] = 86400
        anora.CFG["knowledge_cache_max_items"] = 500

    def test_cache_set_and_get(self):
        """Test basic cache set and get operations."""
        query = "hello world"
        answer = "This is a test answer"
        
        anora.knowledge_cache_set(query, answer, "english")
        cached = anora.knowledge_cache_get(query, "english")
        
        self.assertEqual(cached, answer, "Retrieved answer should match stored answer")

    def test_cache_get_nonexistent_key(self):
        """Test getting a key that doesn't exist."""
        result = anora.knowledge_cache_get("nonexistent query xyz", "english")
        self.assertIsNone(result, "Should return None for nonexistent key")

    def test_cache_ttl_expiry(self):
        """Test that cached items expire after TTL."""
        anora.CFG["knowledge_cache_ttl_seconds"] = 1  # 1 second TTL
        
        query = "expiring query"
        answer = "This will expire"
        
        anora.knowledge_cache_set(query, answer, "english")
        cached = anora.knowledge_cache_get(query, "english")
        self.assertEqual(cached, answer, "Should retrieve before expiry")
        
        time.sleep(1.1)  # Wait for expiry
        
        expired = anora.knowledge_cache_get(query, "english")
        self.assertIsNone(expired, "Should return None after TTL expiry")

    def test_cache_max_items_enforcement(self):
        """Test that cache enforces max item limit."""
        anora.CFG["knowledge_cache_max_items"] = 5
        
        # Add 7 items (exceeds limit of 5)
        for i in range(7):
            query = f"query_{i}"
            answer = f"answer_{i}"
            anora.knowledge_cache_set(query, answer, "english")
            time.sleep(0.01)  # Ensure different timestamps
        
        count = anora.knowledge_cache_count()
        self.assertEqual(count, 5, f"Cache should have max 5 items, got {count}")

    def test_cache_oldest_first_pruning(self):
        """Test that oldest entries are removed first during pruning."""
        anora.CFG["knowledge_cache_max_items"] = 3
        
        # Add 4 items in sequence
        queries = []
        for i in range(4):
            query = f"old_query_{i}"
            answer = f"old_answer_{i}"
            anora.knowledge_cache_set(query, answer, "english")
            queries.append(query)
            time.sleep(0.05)  # Ensure different timestamps
        
        # First item should be pruned (oldest)
        first_still_exists = anora.knowledge_cache_get(queries[0], "english")
        self.assertIsNone(first_still_exists, "Oldest entry should be pruned first")
        
        # Latest items should still exist
        last_exists = anora.knowledge_cache_get(queries[3], "english")
        self.assertIsNotNone(last_exists, "Latest entry should still exist")

    def test_cache_language_isolation(self):
        """Test that cache keys are isolated by language."""
        query = "same question"
        en_answer = "English answer"
        nl_answer = "Dutch answer"
        
        anora.knowledge_cache_set(query, en_answer, "english")
        anora.knowledge_cache_set(query, nl_answer, "dutch")
        
        en_cached = anora.knowledge_cache_get(query, "english")
        nl_cached = anora.knowledge_cache_get(query, "dutch")
        
        self.assertEqual(en_cached, en_answer, "English cache should be isolated")
        self.assertEqual(nl_cached, nl_answer, "Dutch cache should be isolated")

    def test_cache_empty_answer_rejected(self):
        """Test that empty answers are not cached."""
        query = "empty test"
        
        anora.knowledge_cache_set(query, "", "english")
        anora.knowledge_cache_set(query, "   ", "english")
        
        cached = anora.knowledge_cache_get(query, "english")
        self.assertIsNone(cached, "Empty answers should not be cached")

    def test_cache_count_reflects_state(self):
        """Test that cache count is accurate."""
        anora.CFG["knowledge_cache_max_items"] = 1000
        
        initial_count = anora.knowledge_cache_count()
        
        for i in range(10):
            anora.knowledge_cache_set(f"query_{i}", f"answer_{i}", "english")
        
        final_count = anora.knowledge_cache_count()
        self.assertEqual(final_count, initial_count + 10, "Count should reflect additions")


class TestTokenManager(unittest.TestCase):
    """Test remote access token lifecycle."""

    def setUp(self):
        """Create fresh token manager before each test."""
        self.tokens = anora.TokenManager()
        anora.CFG["remote_token_ttl_seconds"] = 300

    def test_issue_token(self):
        """Test issuing a token."""
        token = self.tokens.issue(300)
        self.assertIsNotNone(token, "Should return a token")
        self.assertTrue(token.startswith("tk_"), "Token should start with tk_ prefix")
        self.assertGreater(len(token), 20, "Token should be reasonably long")

    def test_validate_valid_token(self):
        """Test validation of a valid token."""
        token = self.tokens.issue(300)
        is_valid = self.tokens.validate(token)
        self.assertTrue(is_valid, "Fresh token should be valid")

    def test_validate_invalid_token(self):
        """Test validation of an invalid token."""
        is_valid = self.tokens.validate("invalid_token_xyz")
        self.assertFalse(is_valid, "Invalid token should not validate")

    def test_token_expiry(self):
        """Test that tokens expire after TTL."""
        token = self.tokens.issue(1)  # 1 second TTL
        # Override the clamped expiry so the test can observe expiration quickly
        self.tokens.tokens[token] = time.time() + 1
        
        is_valid_before = self.tokens.validate(token)
        self.assertTrue(is_valid_before, "Should be valid before expiry")
        
        time.sleep(1.1)
        
        is_valid_after = self.tokens.validate(token)
        self.assertFalse(is_valid_after, "Should be invalid after expiry")

    def test_validate_removes_expired_token(self):
        """Test that validate() removes expired tokens."""
        token = self.tokens.issue(1)
        # Override the clamped expiry so the test can observe expiration quickly
        self.tokens.tokens[token] = time.time() + 1
        self.assertIn(token, self.tokens.tokens, "Token should be in storage")
        
        time.sleep(1.1)
        
        self.tokens.validate(token)  # This should remove it
        self.assertNotIn(token, self.tokens.tokens, "Expired token should be removed")

    def test_revoke_token(self):
        """Test revoking a single token."""
        token = self.tokens.issue(300)
        self.assertTrue(self.tokens.validate(token), "Token should be valid")
        
        revoked = self.tokens.revoke(token)
        self.assertTrue(revoked, "Revoke should return True for existing token")
        
        is_valid = self.tokens.validate(token)
        self.assertFalse(is_valid, "Should be invalid after revoke")

    def test_revoke_nonexistent_token(self):
        """Test revoking a token that doesn't exist."""
        revoked = self.tokens.revoke("fake_token")
        self.assertFalse(revoked, "Should return False for nonexistent token")

    def test_revoke_all_tokens(self):
        """Test revoking all tokens at once."""
        token1 = self.tokens.issue(300)
        token2 = self.tokens.issue(300)
        token3 = self.tokens.issue(300)
        
        count = self.tokens.revoke_all()
        
        self.assertEqual(count, 3, "Should revoke all 3 tokens")
        self.assertFalse(self.tokens.validate(token1), "Token1 should be invalid")
        self.assertFalse(self.tokens.validate(token2), "Token2 should be invalid")
        self.assertFalse(self.tokens.validate(token3), "Token3 should be invalid")

    def test_purge_removes_expired_tokens(self):
        """Test that purge() removes all expired tokens."""
        token1 = self.tokens.issue(1)  # Expires quickly
        # Override the clamped expiry so the test can observe expiration quickly
        self.tokens.tokens[token1] = time.time() + 1
        time.sleep(0.1)
        token2 = self.tokens.issue(300)  # Valid for longer
        
        time.sleep(1.1)  # Wait for token1 to expire
        
        self.tokens.purge()
        
        self.assertNotIn(token1, self.tokens.tokens, "Expired token1 should be purged")
        self.assertIn(token2, self.tokens.tokens, "Valid token2 should remain")

    def test_purge_keeps_valid_tokens(self):
        """Test that purge() doesn't remove valid tokens."""
        tokens = [self.tokens.issue(300) for _ in range(5)]
        
        self.tokens.purge()
        
        for token in tokens:
            self.assertIn(token, self.tokens.tokens, "Valid tokens should be kept during purge")

    def test_token_uniqueness(self):
        """Test that each issued token is unique."""
        tokens = [self.tokens.issue(300) for _ in range(10)]
        
        self.assertEqual(len(tokens), len(set(tokens)), "All tokens should be unique")

    def test_token_thread_safety(self):
        """Test that token operations are thread-safe."""
        results = {}
        errors = []

        def issue_and_validate(thread_id):
            try:
                for _ in range(10):
                    token = self.tokens.issue(60)
                    is_valid = self.tokens.validate(token)
                    if not is_valid:
                        errors.append(f"Thread {thread_id}: Token invalid immediately after issue")
            except Exception as exc:
                errors.append(f"Thread {thread_id}: {exc}")

        threads = [threading.Thread(target=issue_and_validate, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Thread safety errors: {errors}")


class TestSessionApprovalCache(unittest.TestCase):
    """Test session approval cache for PIN-verified users."""

    def setUp(self):
        """Create fresh approval cache before each test."""
        self.approvals = anora.SessionApprovalCache()
        anora.CFG["session_approval_ttl_seconds"] = 3600

    def test_approve_ip(self):
        """Test approving an IP address."""
        ip = "192.168.1.100"
        self.approvals.approve(ip, ttl_seconds=3600)
        
        is_approved = self.approvals.is_approved(ip)
        self.assertTrue(is_approved, "Approved IP should be approved")

    def test_unapproved_ip(self):
        """Test that unapproved IP is not approved."""
        ip = "10.0.0.1"
        is_approved = self.approvals.is_approved(ip)
        self.assertFalse(is_approved, "Unapproved IP should not be approved")

    def test_approval_expiry(self):
        """Test that approval expires after TTL."""
        ip = "172.16.0.50"
        self.approvals.approve(ip, ttl_seconds=1)
        # Override the clamped expiry so the test can observe expiration quickly
        self.approvals.approved_ips[ip] = time.time() + 1
        
        is_approved_before = self.approvals.is_approved(ip)
        self.assertTrue(is_approved_before, "Should be approved before expiry")
        
        time.sleep(1.1)
        
        is_approved_after = self.approvals.is_approved(ip)
        self.assertFalse(is_approved_after, "Should not be approved after expiry")

    def test_approval_minimum_ttl(self):
        """Test that approval enforces minimum TTL (60s)."""
        ip = "127.0.0.1"
        self.approvals.approve(ip, ttl_seconds=1)  # Try to set 1s (less than min 60s)
        
        # Should still be approved after 1s because minimum is enforced
        time.sleep(1.1)
        is_approved = self.approvals.is_approved(ip)
        self.assertTrue(is_approved, "Should enforce minimum 60s TTL")

    def test_multiple_ips_isolated(self):
        """Test that approvals for different IPs are isolated."""
        ip1 = "192.168.1.1"
        ip2 = "192.168.1.2"
        
        self.approvals.approve(ip1, ttl_seconds=3600)
        
        is_ip1_approved = self.approvals.is_approved(ip1)
        is_ip2_approved = self.approvals.is_approved(ip2)
        
        self.assertTrue(is_ip1_approved, "IP1 should be approved")
        self.assertFalse(is_ip2_approved, "IP2 should not be approved")

    def test_purge_removes_expired_approvals(self):
        """Test that purge() removes expired approvals."""
        ip1 = "10.0.0.1"
        ip2 = "10.0.0.2"
        
        self.approvals.approve(ip1, ttl_seconds=1)
        # Override the clamped expiry so the test can observe expiration quickly
        self.approvals.approved_ips[ip1] = time.time() + 1
        self.approvals.approve(ip2, ttl_seconds=3600)
        
        time.sleep(1.1)
        
        self.approvals.purge()
        
        is_ip1_approved = self.approvals.is_approved(ip1)
        is_ip2_approved = self.approvals.is_approved(ip2)
        
        self.assertFalse(is_ip1_approved, "Expired IP1 should be removed by purge")
        self.assertTrue(is_ip2_approved, "Valid IP2 should remain after purge")

    def test_purge_keeps_valid_approvals(self):
        """Test that purge() keeps valid approvals."""
        ips = [f"192.168.1.{i}" for i in range(1, 6)]
        
        for ip in ips:
            self.approvals.approve(ip, ttl_seconds=3600)
        
        self.approvals.purge()
        
        for ip in ips:
            self.assertTrue(self.approvals.is_approved(ip), f"IP {ip} should remain after purge")

    def test_approval_thread_safety(self):
        """Test that approval operations are thread-safe."""
        errors = []

        def approve_and_check(thread_id):
            try:
                for i in range(10):
                    ip = f"192.168.{thread_id}.{i}"
                    self.approvals.approve(ip, ttl_seconds=60)
                    if not self.approvals.is_approved(ip):
                        errors.append(f"Thread {thread_id}: IP not approved immediately")
            except Exception as exc:
                errors.append(f"Thread {thread_id}: {exc}")

        threads = [threading.Thread(target=approve_and_check, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Thread safety errors: {errors}")


class TestIntegrationScenarios(unittest.TestCase):
    """Integration tests combining cache, tokens, and approvals."""

    def setUp(self):
        """Reset all systems before each test."""
        anora._knowledge_cache = None
        anora.CFG["knowledge_cache_ttl_seconds"] = 86400
        anora.CFG["knowledge_cache_max_items"] = 500
        anora.CFG["remote_token_ttl_seconds"] = 300
        anora.CFG["session_approval_ttl_seconds"] = 3600

    def test_complete_remote_auth_flow(self):
        """Test complete remote auth: PIN → Token → Session Approval."""
        tokens = anora.TokenManager()
        approvals = anora.SessionApprovalCache()
        ip = "192.168.1.100"
        
        # Step 1: Issue token (simulating PIN verification)
        token = tokens.issue(300)
        approval_ttl = 3600
        approvals.approve(ip, ttl_seconds=approval_ttl)
        
        # Step 2: Validate token on next request
        token_valid = tokens.validate(token)
        ip_approved = approvals.is_approved(ip)
        
        self.assertTrue(token_valid, "Token should be valid")
        self.assertTrue(ip_approved, "IP should be approved")
        
        # Step 3: Token expires but approval remains
        time.sleep(0.1)  # Short wait (token TTL much longer than this)
        
        # Step 4: Purge both
        tokens.purge()
        approvals.purge()
        
        self.assertTrue(tokens.validate(token), "Token should still be valid (no expiry yet)")
        self.assertTrue(approvals.is_approved(ip), "Approval should still be valid")

    def test_cache_with_token_encrypted_answer(self):
        """Test caching answers that might come from token-verified remote."""
        query = "secure question"
        answer = "secure answer from remote"
        
        # Cache the answer
        anora.knowledge_cache_set(query, answer, "english")
        
        # Retrieve and verify
        cached = anora.knowledge_cache_get(query, "english")
        self.assertEqual(cached, answer, "Should retrieve cached secure answer")

    def test_high_concurrency_all_systems(self):
        """Stress test all three systems under high concurrency."""
        cache_errors = []
        token_errors = []
        approval_errors = []
        
        tokens = anora.TokenManager()
        approvals = anora.SessionApprovalCache()
        
        def cache_worker():
            try:
                for i in range(20):
                    anora.knowledge_cache_set(f"cache_q_{i}", f"cache_a_{i}", "english")
                    anora.knowledge_cache_get(f"cache_q_{i}", "english")
            except Exception as exc:
                cache_errors.append(str(exc))
        
        def token_worker():
            try:
                for i in range(20):
                    t = tokens.issue(300)
                    tokens.validate(t)
            except Exception as exc:
                token_errors.append(str(exc))
        
        def approval_worker():
            try:
                for i in range(20):
                    ip = f"10.0.0.{i % 254}"
                    approvals.approve(ip, ttl_seconds=3600)
                    approvals.is_approved(ip)
            except Exception as exc:
                approval_errors.append(str(exc))
        
        threads = []
        for _ in range(5):
            threads.append(threading.Thread(target=cache_worker))
            threads.append(threading.Thread(target=token_worker))
            threads.append(threading.Thread(target=approval_worker))
        
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        
        all_errors = cache_errors + token_errors + approval_errors
        self.assertEqual(len(all_errors), 0, f"High concurrency errors: {all_errors}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
