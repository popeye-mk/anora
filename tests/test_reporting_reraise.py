"""Tests for the report_error debug re-raise behaviour (P1 — silent failure surface).

Default behaviour must be log-and-swallow (unchanged). When troubleshooting
re-raise is enabled (config flag / env / explicit arg), report_error must
re-raise the supplied exception so hot-path handlers stop hiding failures.
"""

import pytest

from anora_core import reporting


@pytest.fixture(autouse=True)
def _reset_reraise():
    """Ensure global flag is off before/after each test (no cross-test leak)."""
    reporting.set_debug_reraise(False)
    yield
    reporting.set_debug_reraise(False)


def test_default_swallows_and_logs():
    # Default: no exception propagates out of report_error.
    reporting.report_error("TEST", "boom", exc=ValueError("x"))  # must not raise
    assert reporting.debug_reraise_enabled() is False


def test_explicit_reraise_arg_raises():
    with pytest.raises(ValueError, match="x"):
        reporting.report_error("TEST", "boom", exc=ValueError("x"), reraise=True)


def test_global_flag_causes_reraise():
    reporting.set_debug_reraise(True)
    assert reporting.debug_reraise_enabled() is True
    with pytest.raises(RuntimeError, match="kaboom"):
        reporting.report_error("TEST", "boom", exc=RuntimeError("kaboom"))


def test_reraise_only_when_exc_supplied():
    reporting.set_debug_reraise(True)
    # No exc → nothing to re-raise, must return cleanly even in reraise mode.
    reporting.report_error("TEST", "message only")  # must not raise


def test_explicit_false_overrides_global():
    reporting.set_debug_reraise(True)
    # reraise=False must win over the global flag.
    reporting.report_error("TEST", "boom", exc=ValueError("x"), reraise=False)


def test_swallowing_handler_surfaces_in_debug_mode():
    """Simulate a hot-path handler: it swallows and returns a fallback normally,
    but the same code surfaces the error once debug re-raise is on."""
    def hot_path():
        try:
            raise IOError("disk gone")
        except Exception as exc:
            reporting.report_error("HOTPATH", "operation failed", exc=exc)
            return "fallback"

    # Normal mode: fallback returned, nothing raised.
    assert hot_path() == "fallback"

    # Debug mode: the previously-hidden failure now propagates.
    reporting.set_debug_reraise(True)
    with pytest.raises(IOError, match="disk gone"):
        hot_path()
