"""Structured error/warning report logger.

Writes entries to a rotating log file at ``data/reports/anora_errors.log``
(override via ``ANORA_REPORT_DIR`` env-var).
"""

import logging
import logging.handlers
import os
import traceback
from typing import Optional

_REPORT_DIR = os.environ.get(
    "ANORA_REPORT_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "reports"),
)
os.makedirs(_REPORT_DIR, exist_ok=True)

_error_logger = logging.getLogger("anora.errors")
_error_logger.setLevel(logging.DEBUG)
_error_log_path = os.path.join(_REPORT_DIR, "anora_errors.log")
_error_handler = logging.handlers.RotatingFileHandler(
    _error_log_path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8",
)
_error_handler.setFormatter(
    logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"),
)
_error_logger.addHandler(_error_handler)


# ── Debug re-raise (troubleshooting) ────────────────────────────────────────
# When enabled, report_error() re-raises the reported exception instead of
# letting the caller swallow it — so a normally-hidden failure surfaces during
# a troubleshooting session. Default OFF (production behaviour unchanged).
# Initialised from the ANORA_DEBUG_RERAISE env-var; also settable at runtime
# via set_debug_reraise() (wired to the ``debug_reraise_errors`` config key).
_DEBUG_RERAISE = os.environ.get("ANORA_DEBUG_RERAISE", "").strip().lower() in (
    "1", "true", "yes", "on",
)


def set_debug_reraise(enabled: bool) -> None:
    """Enable/disable troubleshooting re-raise mode for report_error()."""
    global _DEBUG_RERAISE
    _DEBUG_RERAISE = bool(enabled)


def debug_reraise_enabled() -> bool:
    return _DEBUG_RERAISE


def report_error(
    category: str,
    message: str,
    *,
    exc: Optional[BaseException] = None,
    reraise: Optional[bool] = None,
) -> None:
    """Write a structured error entry to the report log.

    If troubleshooting re-raise is active (global flag, or ``reraise=True``)
    and an exception was supplied, the exception is re-raised after logging so
    the failure is no longer silently swallowed. Defaults preserve the old
    behaviour: log and return.
    """
    tb = ""
    if exc is not None:
        tb = "\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    _error_logger.error("[%s] %s%s", category, message, tb)

    do_reraise = _DEBUG_RERAISE if reraise is None else bool(reraise)
    if do_reraise and exc is not None:
        raise exc


def report_warning(category: str, message: str) -> None:
    """Write a warning-level entry to the report log."""
    _error_logger.warning("[%s] %s", category, message)
