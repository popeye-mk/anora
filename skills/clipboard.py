"""Clipboard skills: summarize clipboard, save clipboard to notes."""

import os
import shutil
import subprocess


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_clipboard_text() -> str:
    """Read the current clipboard text (Windows: PowerShell, Linux: xclip/xsel)."""
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True, text=True, timeout=5,
            )
            return result.stdout.strip()

        # Linux — try xclip, then xsel
        for cmd in (
            ["xclip", "-selection", "clipboard", "-o"],
            ["xsel", "--clipboard", "--output"],
        ):
            if shutil.which(cmd[0]):
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    return result.stdout.strip()
        return ""
    except Exception:
        return ""


def skill_clipboard(args, speaker):
    """Summarize the current clipboard content via Ollama."""
    del args, speaker
    rt = _rt()
    text = _get_clipboard_text()
    if not text:
        return rt.CommandResult(False, "Clipboard is empty or unreadable.")

    prompt = f"Summarize the following text concisely:\n\n{text}"
    summary = rt.try_local_llm(prompt, llm_sub_intent="summary", fast_mode=True)
    if summary:
        return rt.CommandResult(True, summary)
    return rt.CommandResult(False, "Could not summarize — no LLM response.")


def skill_clipboard_save(args, speaker):
    """Save clipboard content as a note in memory."""
    del speaker
    rt = _rt()
    text = _get_clipboard_text()
    if not text:
        return rt.CommandResult(False, "Clipboard is empty or unreadable.")

    label = args.strip() if args and args.strip() else "clipboard note"
    from anora_core.memory import memory_set_many
    memory_set_many([{"key": label, "value": text}])
    preview = text[:120] + ("…" if len(text) > 120 else "")
    return rt.CommandResult(True, f"Saved clipboard to notes as \"{label}\".\n{preview}")


SKILLS = [
    {
        "name": "clipboard",
        "fn": skill_clipboard,
        "aliases": [
            "summarize my clipboard",
            "clipboard summary",
            "summarize clipboard",
            "what's on my clipboard",
            "read clipboard",
        ],
    },
    {
        "name": "clipboard_save",
        "fn": skill_clipboard_save,
        "aliases": [
            "save clipboard to notes",
            "save clipboard",
            "clipboard to notes",
            "store clipboard",
            "save my clipboard",
        ],
    },
]
