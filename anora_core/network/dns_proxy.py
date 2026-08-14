"""DNS proxy server — intercept, filter and forward DNS queries.

Runs a UDP listener on a configurable port (default 53).  Incoming DNS
queries are checked against the :class:`~anora_core.network.dns_filter.DNSFilter`;
blocked domains receive an ``NXDOMAIN`` response while allowed queries
are forwarded to an upstream resolver and the reply relayed back to the
client.

Requires the ``dnspython`` package (``pip install dnspython``).

Typical usage::

    from anora_core.network.dns_filter import DNSFilter
    from anora_core.network.dns_proxy import DNSProxy

    filt = DNSFilter.from_directory("data/runtime/blocklists")
    proxy = DNSProxy(dns_filter=filt, upstream="1.1.1.1")
    proxy.start()          # non-blocking (daemon thread)
    # ...
    proxy.stop()           # clean shutdown
"""

from __future__ import annotations

import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import dns.message
import dns.name
import dns.opcode
import dns.rcode
import dns.rdatatype

from anora_core.network.dns_filter import DNSFilter

logger = logging.getLogger(__name__)

# Maximum size of a DNS UDP message (RFC 1035 §2.3.4).
_MAX_UDP = 512
# Receive buffer — allow EDNS0 jumbo packets so we can still parse them.
_RECV_BUF = 4096
# Default timeout for upstream requests (seconds).
_UPSTREAM_TIMEOUT = 5.0


@dataclass
class DNSProxyStats:
    """Counters for DNS proxy activity."""

    queries_total: int = 0
    queries_blocked: int = 0
    queries_forwarded: int = 0
    queries_failed: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_blocked(self) -> None:
        with self._lock:
            self.queries_total += 1
            self.queries_blocked += 1

    def record_forwarded(self) -> None:
        with self._lock:
            self.queries_total += 1
            self.queries_forwarded += 1

    def record_failed(self) -> None:
        with self._lock:
            self.queries_total += 1
            self.queries_failed += 1

    def snapshot(self) -> dict:
        """Return a copy of current stats as a plain dict."""
        with self._lock:
            return {
                "queries_total": self.queries_total,
                "queries_blocked": self.queries_blocked,
                "queries_forwarded": self.queries_forwarded,
                "queries_failed": self.queries_failed,
            }


class DNSProxy:
    """UDP DNS proxy with blocklist filtering.

    Parameters
    ----------
    dns_filter:
        The :class:`DNSFilter` instance used to decide whether a domain
        should be blocked.
    upstream:
        IP address of the upstream DNS resolver to forward allowed
        queries to.  Defaults to ``"1.1.1.1"`` (Cloudflare).
    listen_address:
        Local address to bind the UDP listener to.  Defaults to
        ``"0.0.0.0"`` (all interfaces).
    listen_port:
        UDP port to listen on.  Defaults to ``53``.
    upstream_timeout:
        Timeout in seconds for upstream DNS requests.
    on_block:
        Optional callback invoked as ``on_block(domain, client_addr)``
        whenever a query is blocked.  Useful for audit logging.
    socket_factory:
        Optional callable that returns a ``socket.socket`` (AF_INET,
        SOCK_DGRAM).  Used for testing / dependency injection.
    """

    def __init__(
        self,
        dns_filter: DNSFilter,
        upstream: str = "1.1.1.1",
        *,
        listen_address: str = "0.0.0.0",
        listen_port: int = 53,
        upstream_timeout: float = _UPSTREAM_TIMEOUT,
        on_block: Callable[[str, tuple], None] | None = None,
        socket_factory: Callable[[], socket.socket] | None = None,
    ) -> None:
        self._filter = dns_filter
        self._upstream = upstream
        self._listen_address = listen_address
        self._listen_port = listen_port
        self._upstream_timeout = upstream_timeout
        self._on_block = on_block
        self._socket_factory = socket_factory or self._default_socket
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self.stats = DNSProxyStats()

    # ── Lifecycle ────────────────────────────────────────────────────

    def start(self) -> None:
        """Bind the UDP socket and begin serving in a daemon thread."""
        if self._running.is_set():
            logger.warning("DNS proxy is already running")
            return

        self._sock = self._socket_factory()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.settimeout(1.0)  # allow periodic stop-check
        self._sock.bind((self._listen_address, self._listen_port))
        self._running.set()

        self._thread = threading.Thread(
            target=self._serve_loop, name="dns-proxy", daemon=True
        )
        self._thread.start()
        logger.info(
            "DNS proxy started on %s:%d (upstream=%s)",
            self._listen_address,
            self._listen_port,
            self._upstream,
        )

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the server loop to stop and wait for the thread."""
        if not self._running.is_set():
            return
        self._running.clear()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        logger.info("DNS proxy stopped")

    @property
    def is_running(self) -> bool:
        return self._running.is_set()

    # ── Main loop ────────────────────────────────────────────────────

    def _serve_loop(self) -> None:
        """Receive UDP datagrams and dispatch them."""
        assert self._sock is not None
        while self._running.is_set():
            try:
                data, addr = self._sock.recvfrom(_RECV_BUF)
            except socket.timeout:
                continue
            except OSError:
                if self._running.is_set():
                    logger.exception("Socket error in DNS proxy loop")
                break

            # Handle each query in a short-lived thread to avoid
            # blocking the receive loop during upstream look-ups.
            threading.Thread(
                target=self._handle_query,
                args=(data, addr),
                daemon=True,
            ).start()

    # ── Query handling ───────────────────────────────────────────────

    def _handle_query(self, data: bytes, client_addr: tuple) -> None:
        """Parse, filter and respond to a single DNS query."""
        try:
            query = dns.message.from_wire(data)
        except Exception:
            logger.debug("Malformed DNS packet from %s", client_addr)
            self.stats.record_failed()
            return

        # Only handle standard queries.
        if query.opcode() != dns.opcode.QUERY:
            self.stats.record_failed()
            return

        # Extract the first question (virtually all real-world queries
        # contain exactly one question).
        if not query.question:
            self.stats.record_failed()
            return

        qname = str(query.question[0].name).rstrip(".")
        qtype = query.question[0].rdtype

        if self._filter.should_block(qname):
            logger.info("BLOCKED  %s (from %s)", qname, client_addr[0])
            self.stats.record_blocked()
            response = self._make_nxdomain(query)
            if self._on_block:
                try:
                    self._on_block(qname, client_addr)
                except Exception:
                    logger.debug("on_block callback error", exc_info=True)
        else:
            response = self._forward_query(data)
            if response is None:
                logger.debug("Upstream failure for %s", qname)
                self.stats.record_failed()
                response = self._make_servfail(query)
            else:
                self.stats.record_forwarded()
                logger.debug("FORWARD  %s → upstream (from %s)", qname, client_addr[0])

        self._send_response(response, client_addr)

    # ── Upstream forwarding ──────────────────────────────────────────

    def _forward_query(self, raw_query: bytes) -> bytes | None:
        """Forward *raw_query* to the upstream resolver and return the raw reply."""
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(self._upstream_timeout)
            sock.sendto(raw_query, (self._upstream, 53))
            reply, _ = sock.recvfrom(_RECV_BUF)
            return reply
        except (OSError, socket.timeout):
            return None
        finally:
            if sock is not None:
                sock.close()

    # ── Response builders ────────────────────────────────────────────

    @staticmethod
    def _make_nxdomain(query: dns.message.Message) -> bytes:
        """Build an NXDOMAIN response for *query*."""
        response = dns.message.make_response(query)
        response.set_rcode(dns.rcode.NXDOMAIN)
        return response.to_wire()

    @staticmethod
    def _make_servfail(query: dns.message.Message) -> bytes:
        """Build a SERVFAIL response for *query*."""
        response = dns.message.make_response(query)
        response.set_rcode(dns.rcode.SERVFAIL)
        return response.to_wire()

    # ── Socket helpers ───────────────────────────────────────────────

    def _send_response(self, data: bytes, addr: tuple) -> None:
        """Send a DNS response back to the client."""
        if self._sock is None:
            return
        try:
            self._sock.sendto(data, addr)
        except OSError:
            logger.debug("Failed to send response to %s", addr)

    @staticmethod
    def _default_socket() -> socket.socket:
        return socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
