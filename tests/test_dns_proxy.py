"""Tests for anora_core.network.dns_proxy — DNS proxy server (mock socket)."""

from __future__ import annotations

import socket
import struct
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

import dns.message
import dns.name
import dns.opcode
import dns.rcode
import dns.rdatatype

from anora_core.network.dns_filter import DNSFilter
from anora_core.network.dns_proxy import DNSProxy, DNSProxyStats


# ── Helpers ──────────────────────────────────────────────────────────


def _build_query(domain: str, rdtype=dns.rdatatype.A) -> bytes:
    """Build a raw DNS query for *domain*."""
    q = dns.message.make_query(dns.name.from_text(domain), rdtype)
    return q.to_wire()


def _parse_response(data: bytes) -> dns.message.Message:
    """Parse a raw DNS response."""
    return dns.message.from_wire(data)


class FakeSocket:
    """In-process fake UDP socket for deterministic testing.

    Feeding data via :meth:`inject_recv` lets the proxy server loop
    pick it up without real network I/O.  Responses sent via
    :meth:`sendto` are collected in :attr:`sent`.
    """

    def __init__(self) -> None:
        self._recv_queue: list[tuple[bytes, tuple]] = []
        self._lock = threading.Lock()
        self._has_data = threading.Event()
        self.sent: list[tuple[bytes, tuple]] = []
        self._closed = False
        self._timeout: float | None = None

    # -- socket API surface used by DNSProxy --

    def setsockopt(self, *args, **kwargs) -> None:
        pass

    def settimeout(self, t: float | None) -> None:
        self._timeout = t

    def bind(self, addr: tuple) -> None:
        self.bound_addr = addr

    def recvfrom(self, bufsize: int) -> tuple[bytes, tuple]:
        # Wait up to timeout for data.
        got = self._has_data.wait(timeout=self._timeout)
        if self._closed:
            raise OSError("socket closed")
        if not got:
            raise socket.timeout("timed out")
        with self._lock:
            if not self._recv_queue:
                raise socket.timeout("timed out")
            item = self._recv_queue.pop(0)
            if not self._recv_queue:
                self._has_data.clear()
            return item

    def sendto(self, data: bytes, addr: tuple) -> int:
        self.sent.append((data, addr))
        return len(data)

    def close(self) -> None:
        self._closed = True
        self._has_data.set()  # unblock any waiters

    # -- Test helpers --

    def inject_recv(self, data: bytes, addr: tuple = ("127.0.0.1", 12345)) -> None:
        """Enqueue *data* as if received from *addr*."""
        with self._lock:
            self._recv_queue.append((data, addr))
            self._has_data.set()


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture()
def blocklists() -> dict[str, set[str]]:
    return {
        "ads": {"ads.example.com", "tracker.example.com"},
        "malware": {"malware.evil.org"},
    }


@pytest.fixture()
def dns_filter(blocklists) -> DNSFilter:
    return DNSFilter(blocklists)


@pytest.fixture()
def fake_socket() -> FakeSocket:
    return FakeSocket()


@pytest.fixture()
def proxy(dns_filter, fake_socket) -> DNSProxy:
    """A DNSProxy wired to a fake socket (no real network)."""
    return DNSProxy(
        dns_filter=dns_filter,
        upstream="8.8.8.8",
        listen_address="127.0.0.1",
        listen_port=15353,
        socket_factory=lambda: fake_socket,
    )


# ── DNSProxyStats ────────────────────────────────────────────────────


class TestDNSProxyStats:
    """Stats counter thread safety and correctness."""

    def test_initial_stats(self):
        s = DNSProxyStats()
        assert s.queries_total == 0
        assert s.queries_blocked == 0
        assert s.queries_forwarded == 0
        assert s.queries_failed == 0

    def test_record_blocked(self):
        s = DNSProxyStats()
        s.record_blocked()
        assert s.queries_total == 1
        assert s.queries_blocked == 1

    def test_record_forwarded(self):
        s = DNSProxyStats()
        s.record_forwarded()
        assert s.queries_total == 1
        assert s.queries_forwarded == 1

    def test_record_failed(self):
        s = DNSProxyStats()
        s.record_failed()
        assert s.queries_total == 1
        assert s.queries_failed == 1

    def test_snapshot(self):
        s = DNSProxyStats()
        s.record_blocked()
        s.record_forwarded()
        s.record_forwarded()
        s.record_failed()
        snap = s.snapshot()
        assert snap == {
            "queries_total": 4,
            "queries_blocked": 1,
            "queries_forwarded": 2,
            "queries_failed": 1,
        }

    def test_multiple_records(self):
        s = DNSProxyStats()
        for _ in range(10):
            s.record_blocked()
        for _ in range(5):
            s.record_forwarded()
        assert s.queries_total == 15
        assert s.queries_blocked == 10
        assert s.queries_forwarded == 5


# ── Lifecycle ────────────────────────────────────────────────────────


class TestLifecycle:
    """Start / stop / is_running behaviour."""

    def test_not_running_initially(self, proxy):
        assert proxy.is_running is False

    def test_start_sets_running(self, proxy):
        proxy.start()
        try:
            assert proxy.is_running is True
        finally:
            proxy.stop()

    def test_stop_clears_running(self, proxy):
        proxy.start()
        proxy.stop()
        assert proxy.is_running is False

    def test_double_start_is_safe(self, proxy):
        proxy.start()
        try:
            proxy.start()  # should warn but not crash
            assert proxy.is_running is True
        finally:
            proxy.stop()

    def test_double_stop_is_safe(self, proxy):
        proxy.start()
        proxy.stop()
        proxy.stop()  # should not crash
        assert proxy.is_running is False

    def test_stop_without_start(self, proxy):
        proxy.stop()  # no-op, should not crash


# ── Blocked domain handling ──────────────────────────────────────────


class TestBlockedDomains:
    """Queries for blocked domains receive NXDOMAIN."""

    def test_blocked_domain_nxdomain(self, proxy, fake_socket):
        proxy.start()
        try:
            query_wire = _build_query("ads.example.com")
            fake_socket.inject_recv(query_wire)
            # Give the handler thread time to process.
            deadline = time.monotonic() + 3
            while not fake_socket.sent and time.monotonic() < deadline:
                time.sleep(0.05)
            assert len(fake_socket.sent) == 1
            resp = _parse_response(fake_socket.sent[0][0])
            assert resp.rcode() == dns.rcode.NXDOMAIN
        finally:
            proxy.stop()

    def test_blocked_subdomain_nxdomain(self, proxy, fake_socket):
        proxy.start()
        try:
            query_wire = _build_query("sub.ads.example.com")
            fake_socket.inject_recv(query_wire)
            deadline = time.monotonic() + 3
            while not fake_socket.sent and time.monotonic() < deadline:
                time.sleep(0.05)
            assert len(fake_socket.sent) == 1
            resp = _parse_response(fake_socket.sent[0][0])
            assert resp.rcode() == dns.rcode.NXDOMAIN
        finally:
            proxy.stop()

    def test_blocked_stats_updated(self, proxy, fake_socket):
        proxy.start()
        try:
            fake_socket.inject_recv(_build_query("malware.evil.org"))
            deadline = time.monotonic() + 3
            while proxy.stats.queries_blocked == 0 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert proxy.stats.queries_blocked == 1
            assert proxy.stats.queries_forwarded == 0
        finally:
            proxy.stop()

    def test_on_block_callback_invoked(self, dns_filter, fake_socket):
        blocked_domains: list[str] = []

        def on_block(domain: str, addr: tuple) -> None:
            blocked_domains.append(domain)

        p = DNSProxy(
            dns_filter=dns_filter,
            upstream="8.8.8.8",
            listen_port=15354,
            on_block=on_block,
            socket_factory=lambda: fake_socket,
        )
        p.start()
        try:
            fake_socket.inject_recv(_build_query("tracker.example.com"))
            deadline = time.monotonic() + 3
            while not blocked_domains and time.monotonic() < deadline:
                time.sleep(0.05)
            assert "tracker.example.com" in blocked_domains
        finally:
            p.stop()

    def test_on_block_callback_exception_handled(self, dns_filter, fake_socket):
        """on_block raising should not crash the proxy."""

        def bad_callback(domain, addr):
            raise RuntimeError("boom")

        p = DNSProxy(
            dns_filter=dns_filter,
            upstream="8.8.8.8",
            listen_port=15355,
            on_block=bad_callback,
            socket_factory=lambda: fake_socket,
        )
        p.start()
        try:
            fake_socket.inject_recv(_build_query("ads.example.com"))
            deadline = time.monotonic() + 3
            while not fake_socket.sent and time.monotonic() < deadline:
                time.sleep(0.05)
            # Still got a response (NXDOMAIN) despite callback crash.
            assert len(fake_socket.sent) == 1
        finally:
            p.stop()


# ── Forwarded domain handling ────────────────────────────────────────


class TestForwardedDomains:
    """Queries for allowed domains are forwarded upstream."""

    def test_allowed_domain_forwarded(self, proxy, fake_socket):
        """Allowed domain triggers upstream forward; mock the upstream socket."""
        upstream_reply = dns.message.make_query(
            dns.name.from_text("google.com"), dns.rdatatype.A
        )
        # Turn it into a fake "reply" — just needs to be valid wire.
        upstream_reply_wire = upstream_reply.to_wire()

        proxy.start()
        try:
            with patch("anora_core.network.dns_proxy.socket.socket") as mock_cls:
                mock_upstream = MagicMock()
                mock_cls.return_value = mock_upstream
                mock_upstream.recvfrom.return_value = (upstream_reply_wire, ("8.8.8.8", 53))

                fake_socket.inject_recv(_build_query("google.com"))
                deadline = time.monotonic() + 3
                while not fake_socket.sent and time.monotonic() < deadline:
                    time.sleep(0.05)

                assert len(fake_socket.sent) == 1
                assert proxy.stats.queries_forwarded == 1
        finally:
            proxy.stop()

    def test_upstream_timeout_returns_servfail(self, proxy, fake_socket):
        """When upstream times out, client gets SERVFAIL."""
        proxy.start()
        try:
            with patch("anora_core.network.dns_proxy.socket.socket") as mock_cls:
                mock_upstream = MagicMock()
                mock_cls.return_value = mock_upstream
                mock_upstream.recvfrom.side_effect = socket.timeout("timed out")

                fake_socket.inject_recv(_build_query("timeout.example.com"))
                deadline = time.monotonic() + 3
                while not fake_socket.sent and time.monotonic() < deadline:
                    time.sleep(0.05)

                assert len(fake_socket.sent) == 1
                resp = _parse_response(fake_socket.sent[0][0])
                assert resp.rcode() == dns.rcode.SERVFAIL
                assert proxy.stats.queries_failed == 1
        finally:
            proxy.stop()

    def test_upstream_oserror_returns_servfail(self, proxy, fake_socket):
        """When upstream raises OSError, client gets SERVFAIL."""
        proxy.start()
        try:
            with patch("anora_core.network.dns_proxy.socket.socket") as mock_cls:
                mock_upstream = MagicMock()
                mock_cls.return_value = mock_upstream
                mock_upstream.sendto.side_effect = OSError("network unreachable")

                fake_socket.inject_recv(_build_query("fail.example.com"))
                deadline = time.monotonic() + 3
                while not fake_socket.sent and time.monotonic() < deadline:
                    time.sleep(0.05)

                assert len(fake_socket.sent) == 1
                resp = _parse_response(fake_socket.sent[0][0])
                assert resp.rcode() == dns.rcode.SERVFAIL
        finally:
            proxy.stop()


# ── Malformed / edge-case packets ────────────────────────────────────


class TestMalformedPackets:
    """Malformed or unusual DNS packets are handled gracefully."""

    def test_garbage_data_ignored(self, proxy, fake_socket):
        proxy.start()
        try:
            fake_socket.inject_recv(b"\x00\x01\x02\x03")
            # Give time for handler to process (and discard).
            time.sleep(0.3)
            assert fake_socket.sent == []
            assert proxy.stats.queries_failed == 1
        finally:
            proxy.stop()

    def test_empty_packet_ignored(self, proxy, fake_socket):
        proxy.start()
        try:
            fake_socket.inject_recv(b"")
            time.sleep(0.3)
            assert fake_socket.sent == []
            assert proxy.stats.queries_failed >= 1
        finally:
            proxy.stop()

    def test_multiple_queries_serial(self, proxy, fake_socket):
        """Multiple queries processed serially."""
        proxy.start()
        try:
            with patch("anora_core.network.dns_proxy.socket.socket") as mock_cls:
                upstream_wire = dns.message.make_query(
                    dns.name.from_text("safe.com"), dns.rdatatype.A
                ).to_wire()
                mock_upstream = MagicMock()
                mock_cls.return_value = mock_upstream
                mock_upstream.recvfrom.return_value = (upstream_wire, ("8.8.8.8", 53))

                # One blocked, one allowed.
                fake_socket.inject_recv(_build_query("ads.example.com"))
                fake_socket.inject_recv(_build_query("safe.com"))

                deadline = time.monotonic() + 5
                while len(fake_socket.sent) < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)

                assert len(fake_socket.sent) == 2
                assert proxy.stats.queries_blocked == 1
                assert proxy.stats.queries_forwarded == 1
        finally:
            proxy.stop()


# ── Response builders (unit tests) ───────────────────────────────────


class TestResponseBuilders:
    """Direct tests for NXDOMAIN and SERVFAIL response builders."""

    def test_nxdomain_response(self):
        query = dns.message.make_query(dns.name.from_text("bad.com"), dns.rdatatype.A)
        wire = DNSProxy._make_nxdomain(query)
        resp = dns.message.from_wire(wire)
        assert resp.rcode() == dns.rcode.NXDOMAIN
        assert resp.id == query.id

    def test_servfail_response(self):
        query = dns.message.make_query(dns.name.from_text("err.com"), dns.rdatatype.A)
        wire = DNSProxy._make_servfail(query)
        resp = dns.message.from_wire(wire)
        assert resp.rcode() == dns.rcode.SERVFAIL
        assert resp.id == query.id

    def test_nxdomain_preserves_question(self):
        query = dns.message.make_query(dns.name.from_text("blocked.org"), dns.rdatatype.AAAA)
        wire = DNSProxy._make_nxdomain(query)
        resp = dns.message.from_wire(wire)
        assert len(resp.question) == 1
        assert str(resp.question[0].name).rstrip(".") == "blocked.org"
        assert resp.question[0].rdtype == dns.rdatatype.AAAA


# ── Socket binding ───────────────────────────────────────────────────


class TestSocketBinding:
    """Socket bind address and port."""

    def test_binds_to_configured_address(self, dns_filter):
        fs = FakeSocket()
        p = DNSProxy(
            dns_filter=dns_filter,
            listen_address="127.0.0.1",
            listen_port=15356,
            socket_factory=lambda: fs,
        )
        p.start()
        try:
            assert fs.bound_addr == ("127.0.0.1", 15356)
        finally:
            p.stop()

    def test_default_listen_address(self):
        p = DNSProxy(dns_filter=DNSFilter(), listen_port=15357)
        assert p._listen_address == "0.0.0.0"
        assert p._listen_port == 15357


# ── Concurrency / thread safety ──────────────────────────────────────


class TestConcurrency:
    """Basic concurrency sanity checks."""

    def test_stats_thread_safe(self):
        s = DNSProxyStats()
        errors = []

        def hammer(fn, n):
            try:
                for _ in range(n):
                    fn()
            except Exception as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=hammer, args=(s.record_blocked, 100)),
            threading.Thread(target=hammer, args=(s.record_forwarded, 100)),
            threading.Thread(target=hammer, args=(s.record_failed, 100)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

        assert not errors
        assert s.queries_total == 300
        assert s.queries_blocked == 100
        assert s.queries_forwarded == 100
        assert s.queries_failed == 100
