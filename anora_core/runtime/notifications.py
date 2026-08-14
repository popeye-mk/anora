"""Desktop toast notifications for Anora (Windows).

Uses the *plyer* library to show native Windows toast notifications.
Falls back silently when plyer is unavailable or on a non-Windows platform.
"""

import os
import logging
from typing import Optional

log = logging.getLogger(__name__)

_ICON_PATH: Optional[str] = None


def _icon() -> Optional[str]:
    """Return the absolute path to the Anora .ico file, or None."""
    global _ICON_PATH
    if _ICON_PATH is not None:
        return _ICON_PATH or None
    try:
        candidate = os.path.join(
            os.path.dirname(__file__), os.pardir, os.pardir, "assets", "anora_new.ico"
        )
        candidate = os.path.normpath(candidate)
        if os.path.isfile(candidate):
            _ICON_PATH = candidate
        else:
            _ICON_PATH = ""
    except Exception:
        _ICON_PATH = ""
    return _ICON_PATH or None


def toast(title: str, message: str, *, timeout: int = 10) -> None:
    """Show a Windows toast notification.

    Parameters
    ----------
    title:
        Bold headline text.
    message:
        Body text shown below the title.
    timeout:
        Seconds the notification stays visible (default 10).
    """
    try:
        from plyer import notification  # type: ignore[import-untyped]

        notification.notify(
            title=title,
            message=message,
            app_name="Anora",
            app_icon=_icon(),
            timeout=timeout,
        )
    except Exception as exc:
        log.debug("Toast notification failed: %s", exc)
