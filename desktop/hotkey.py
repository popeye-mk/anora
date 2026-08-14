"""
Anora – Global hotkey activation (Windows).

Press Ctrl+Shift+A to pop up a quick-input dialog.
Type a question, press Enter, and see the answer in a message box.

Requires: keyboard
"""

import os
import threading
import tkinter as tk
from tkinter import messagebox
import requests
import keyboard

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_URL = os.environ.get("ANORA_URL", "http://127.0.0.1:8787")
API_COMMAND = f"{BASE_URL}/api/command"
AUTH_TOKEN = os.environ.get("ANORA_TOKEN", "")
HOTKEY = os.environ.get("ANORA_HOTKEY", "ctrl+shift+a")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _headers():
    h = {"Content-Type": "application/json"}
    if AUTH_TOKEN:
        h["Authorization"] = f"Bearer {AUTH_TOKEN}"
    return h


def _send_command(text: str) -> str:
    try:
        resp = requests.post(
            API_COMMAND, json={"text": text}, headers=_headers(), timeout=30
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("reply", data.get("response", str(data)))
    except Exception as exc:
        return f"[hotkey] Error: {exc}"


# ---------------------------------------------------------------------------
# Quick-input window
# ---------------------------------------------------------------------------
def show_quick_input():
    """Show a small Tk dialog, send the query, display the reply."""
    root = tk.Tk()
    root.title("Ask Anora")
    root.attributes("-topmost", True)
    root.geometry("420x48")
    root.resizable(False, False)

    entry = tk.Entry(root, font=("Segoe UI", 13))
    entry.pack(fill=tk.X, padx=6, pady=8)
    entry.focus_force()

    def _submit(event=None):  # noqa: ARG001
        query = entry.get().strip()
        if not query:
            root.destroy()
            return
        root.destroy()
        reply = _send_command(query)
        # Show reply in a non-blocking message box
        msg_root = tk.Tk()
        msg_root.withdraw()
        messagebox.showinfo("Anora", reply, parent=msg_root)
        msg_root.destroy()

    entry.bind("<Return>", _submit)
    entry.bind("<Escape>", lambda e: root.destroy())
    root.mainloop()


# ---------------------------------------------------------------------------
# Hotkey listener
# ---------------------------------------------------------------------------
def _on_hotkey():
    threading.Thread(target=show_quick_input, daemon=True).start()


def start_hotkey_listener():
    """Register the global hotkey. Call once; runs in the background."""
    keyboard.add_hotkey(HOTKEY, _on_hotkey, suppress=True)


def stop_hotkey_listener():
    """Remove all registered hotkeys."""
    keyboard.unhook_all_hotkeys()


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print(f"Listening for {HOTKEY} …  Press Ctrl+C to stop.")
    start_hotkey_listener()
    keyboard.wait()  # block until killed
