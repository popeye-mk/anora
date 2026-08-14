"""
Anora Resilience Module
========================

Centralized error handling, circuit breaker, and service health utilities.

Classes:
- CircuitBreaker: Prevents repeated calls to failing services
- ServiceError: Typed exception for classifying failures

Functions:
- check_ollama_health(): Quick probe for Ollama availability
- classify_error(): Classify an exception as transient or permanent
"""

import logging
import threading
import time
from enum import Enum
from typing import Any, Callable, Dict, Optional, TypeVar

import requests

_log = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Error classification
# ---------------------------------------------------------------------------

class ErrorKind(Enum):
    """Classifies failures for caller decision-making."""
    TRANSIENT = "transient"      # retry may succeed (network blip, timeout)
    PERMANENT = "permanent"      # retry won't help (bad input, 404)
    CONFIG = "config"            # misconfiguration (wrong URL, missing model)
    RESOURCE = "resource"        # disk full, permission denied, OOM


class ServiceError(Exception):
    """Typed wrapper that carries error classification."""
    def __init__(self, message: str, kind: ErrorKind, cause: Optional[Exception] = None):
        super().__init__(message)
        self.kind = kind
        self.cause = cause


def classify_error(exc: Exception) -> ErrorKind:
    """Classify an exception into an ErrorKind for callers."""
    if isinstance(exc, (requests.exceptions.Timeout,
                        requests.exceptions.ConnectionError,
                        ConnectionResetError, BrokenPipeError,
                        TimeoutError)):
        return ErrorKind.TRANSIENT
    if isinstance(exc, PermissionError):
        return ErrorKind.RESOURCE
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (28, 122):
        # errno 28 = ENOSPC (disk full), 122 = EDQUOT
        return ErrorKind.RESOURCE
    if isinstance(exc, (FileNotFoundError, IsADirectoryError)):
        return ErrorKind.CONFIG
    if isinstance(exc, (json.JSONDecodeError,)):
        return ErrorKind.PERMANENT
    if isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(exc.response, "status_code", 0) if exc.response else 0
        if 500 <= status < 600:
            return ErrorKind.TRANSIENT
        return ErrorKind.PERMANENT
    return ErrorKind.TRANSIENT  # default: assume transient, worth retrying


# Need json for classify_error
import json  # noqa: E402 (intentional late import to keep classify_error near its enum)


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Lightweight circuit breaker for external service calls.

    States:
      CLOSED   – requests pass through normally.
      OPEN     – requests are rejected immediately (fast-fail).
      HALF_OPEN – one probe request is allowed; success resets, failure re-opens.

    Parameters:
      failure_threshold: consecutive failures before opening the circuit (default 3)
      recovery_timeout:  seconds to wait before probing again (default 30)
      name:              label for logging
    """

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"

    def __init__(
        self,
        name: str = "service",
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._state = self.CLOSED
        self._failure_count = 0
        self._last_failure_time: float = 0.0
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == self.OPEN:
                if time.monotonic() - self._last_failure_time >= self.recovery_timeout:
                    self._state = self.HALF_OPEN
            return self._state

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._state = self.CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()
            if self._failure_count >= self.failure_threshold:
                if self._state != self.OPEN:
                    _log.warning(
                        "Circuit breaker [%s] OPEN after %d failures — "
                        "fast-failing for %.0fs",
                        self.name, self._failure_count, self.recovery_timeout,
                    )
                self._state = self.OPEN

    def allow_request(self) -> bool:
        """Return True if a request should proceed, False to fast-fail."""
        return self.state != self.OPEN

    def call(
        self,
        fn: Callable[..., T],
        *args: Any,
        fallback: Optional[Callable[..., T]] = None,
        **kwargs: Any,
    ) -> T:
        """Execute *fn* through the circuit breaker.

        If the circuit is OPEN and a *fallback* is provided, the fallback
        is called instead.  If no fallback, raises ServiceError.
        """
        if not self.allow_request():
            if fallback is not None:
                return fallback(*args, **kwargs)
            raise ServiceError(
                f"Circuit breaker [{self.name}] is OPEN — service unavailable",
                kind=ErrorKind.TRANSIENT,
            )
        try:
            result = fn(*args, **kwargs)
            self.record_success()
            return result
        except Exception as exc:
            kind = classify_error(exc)
            if kind == ErrorKind.TRANSIENT:
                self.record_failure()
            raise

    def reset(self) -> None:
        """Manually reset the circuit breaker to CLOSED."""
        with self._lock:
            self._failure_count = 0
            self._state = self.CLOSED

    def status(self) -> Dict[str, Any]:
        """Current breaker state for diagnostics."""
        with self._lock:
            return {
                "name": self.name,
                "state": self._state,
                "failures": self._failure_count,
                "threshold": self.failure_threshold,
                "recovery_timeout": self.recovery_timeout,
            }


# ---------------------------------------------------------------------------
# Shared circuit breakers (importable singletons)
# ---------------------------------------------------------------------------

ollama_breaker = CircuitBreaker(name="ollama", failure_threshold=5, recovery_timeout=30.0)
web_breaker = CircuitBreaker(name="web", failure_threshold=5, recovery_timeout=60.0)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

def check_ollama_health(
    base_url: str = "http://localhost:11434",
    timeout: float = 3.0,
) -> Dict[str, Any]:
    """Quick probe to check if Ollama is reachable.

    Returns dict with 'available' (bool), 'latency_ms' (float), and
    optionally 'error' (str).
    """
    start = time.monotonic()
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
        latency = (time.monotonic() - start) * 1000
        if resp.status_code == 200:
            ollama_breaker.record_success()
            return {"available": True, "latency_ms": round(latency, 1)}
        return {
            "available": False,
            "latency_ms": round(latency, 1),
            "error": f"HTTP {resp.status_code}",
        }
    except requests.exceptions.ConnectionError:
        ollama_breaker.record_failure()
        return {"available": False, "error": "connection_refused"}
    except requests.exceptions.Timeout:
        ollama_breaker.record_failure()
        return {"available": False, "error": "timeout"}
    except Exception as exc:
        return {"available": False, "error": str(exc)}
