"""
Anora – System-tray presence (Windows).

Provides a tray icon with a right-click context menu:
  Ask Anora · Daily Brief · Tasks · Mute / Unmute · Quit

Requires: pystray, Pillow (PIL)
"""

import os
import sys
import threading
import requests
from PIL import Image
import pystray

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_URL = os.environ.get("ANORA_URL", "http://127.0.0.1:8787")
API_COMMAND = f"{BASE_URL}/api/command"
AUTH_TOKEN = os.environ.get("ANORA_TOKEN", "")
ICON_PATH = os.path.join(os.path.dirname(__file__), "..", "assets", "anora_new.ico")

_muted = False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _headers():
    h = {"Content-Type": "application/json"}
    if AUTH_TOKEN:
        h["Authorization"] = f"Bearer {AUTH_TOKEN}"
    return h


def _send_command(text: str) -> str:
    """Send a text command to the Anora server and return the reply."""
    try:
        resp = requests.post(
            API_COMMAND, json={"text": text}, headers=_headers(), timeout=30
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("reply", data.get("response", str(data)))
    except Exception as exc:
        return f"[tray] Error: {exc}"


# ---------------------------------------------------------------------------
# Menu actions
# ---------------------------------------------------------------------------
def _on_ask(icon, item):  # noqa: ARG001
    """Open a quick-input dialog via the hotkey module (if available)."""
    try:
        from desktop.hotkey import show_quick_input
        threading.Thread(target=show_quick_input, daemon=True).start()
    except ImportError:
        _send_command("hello")


def _on_daily_brief(icon, item):  # noqa: ARG001
    threading.Thread(target=_send_command, args=("daily brief",), daemon=True).start()


def _on_tasks(icon, item):  # noqa: ARG001
    threading.Thread(target=_send_command, args=("show tasks",), daemon=True).start()


def _on_mute_toggle(icon, item):  # noqa: ARG001
    global _muted
    if _muted:
        _send_command("unmute")
        _muted = False
    else:
        _send_command("mute")
        _muted = True
    # Rebuild menu to reflect new label
    icon.menu = _build_menu()
    icon.update_menu()


def _mute_label(item):  # noqa: ARG001
    return "Unmute" if _muted else "Mute"


def _on_quit(icon, item):  # noqa: ARG001
    icon.stop()


# ---------------------------------------------------------------------------
# Menu builder
# ---------------------------------------------------------------------------
def _build_menu():
    return pystray.Menu(
        pystray.MenuItem("Ask Anora", _on_ask),
        pystray.MenuItem("Daily Brief", _on_daily_brief),
        pystray.MenuItem("Tasks", _on_tasks),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(_mute_label, _on_mute_toggle),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", _on_quit),
    )


def _load_icon() -> Image.Image:
    if os.path.isfile(ICON_PATH):
        return Image.open(ICON_PATH)
    # Fallback: tiny coloured square
    img = Image.new("RGBA", (64, 64), (90, 50, 168, 255))
    return img


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def run_tray():
    """Block the calling thread and run the system-tray icon."""
    icon = pystray.Icon("Anora", _load_icon(), "Anora", _build_menu())
    icon.run()


def start_tray_thread() -> threading.Thread:
    """Start the tray icon on a daemon thread and return the thread."""
    t = threading.Thread(target=run_tray, daemon=True, name="anora-tray")
    t.start()
    return t


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    run_tray()
