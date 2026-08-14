"""Voice and sound skills: mute, unmute, volume controls."""

import os
import shutil
import subprocess


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _set_system_volume(delta):
    if os.name == "nt":
        script = (
            "$wshShell = New-Object -ComObject WScript.Shell; "
            f"1..{abs(int(delta * 50))} | ForEach-Object {{ "
            + ("$wshShell.SendKeys([char]175)" if delta > 0 else "$wshShell.SendKeys([char]174)")
            + " }"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       capture_output=True, timeout=8)
    else:
        # Linux — try pactl (PulseAudio/PipeWire) then amixer (ALSA)
        pct = f"{'+' if delta > 0 else '-'}{abs(int(delta * 100))}%"
        if shutil.which("pactl"):
            subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", pct],
                           capture_output=True, timeout=8)
        elif shutil.which("amixer"):
            amixer_pct = f"{abs(int(delta * 100))}%{'+' if delta > 0 else '-'}"
            subprocess.run(["amixer", "sset", "Master", amixer_pct],
                           capture_output=True, timeout=8)
        else:
            raise RuntimeError("No volume control found (install pactl or amixer)")
    return "up" if delta > 0 else "down"


def skill_mute(args, speaker):
    rt = _rt()
    del args
    speaker.mute()
    rt.audit({"type": "tts_muted"})
    return rt.CommandResult(True, rt.localized_text("voice_output_muted"))


def skill_unmute(args, speaker):
    rt = _rt()
    del args
    speaker.unmute()
    rt.audit({"type": "tts_unmuted"})
    return rt.CommandResult(True, rt.localized_text("voice_output_enabled"))


def skill_volumeup(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        _set_system_volume(0.3)
        rt.audit({"type": "volume_up"})
        return rt.CommandResult(True, "Volume increased.")
    except Exception as exc:
        return rt.CommandResult(False, f"Volume control failed: {exc}")


def skill_volumedown(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        _set_system_volume(-0.3)
        rt.audit({"type": "volume_down"})
        return rt.CommandResult(True, "Volume decreased.")
    except Exception as exc:
        return rt.CommandResult(False, f"Volume control failed: {exc}")


def skill_volumemute(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        if os.name == "nt":
            script = (
                "$wshShell = New-Object -ComObject WScript.Shell; "
                "$wshShell.SendKeys([char]173)"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", script],
                           capture_output=True, timeout=8)
        else:
            if shutil.which("pactl"):
                subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
                               capture_output=True, timeout=8)
            elif shutil.which("amixer"):
                subprocess.run(["amixer", "sset", "Master", "toggle"],
                               capture_output=True, timeout=8)
            else:
                return rt.CommandResult(False, "No volume control found (install pactl or amixer).")
        rt.audit({"type": "system_volume_toggled"})
        return rt.CommandResult(True, "System volume mute toggled.")
    except Exception as exc:
        return rt.CommandResult(False, f"Mute failed: {exc}")


SKILLS = [
    {
        "name": "mute",
        "fn": skill_mute,
        "aliases": [
            "be quiet", "silent mode", "shh", "quiet", "no sound", "stop talking",
            "stil", "wees stil", "dempen", "silence", "tais toi", "coupe le son",
        ],
    },
    {
        "name": "unmute",
        "fn": skill_unmute,
        "aliases": [
            "speak again", "voice on", "sound on", "talk again",
            "praat weer", "geluid aan", "parle encore", "remets le son",
        ],
    },
    {
        "name": "volumeup",
        "fn": skill_volumeup,
        "aliases": [
            "volume up", "louder", "increase volume", "turn up", "turn it up",
        ],
    },
    {
        "name": "volumedown",
        "fn": skill_volumedown,
        "aliases": [
            "volume down", "quieter", "decrease volume", "turn down", "turn it down",
        ],
    },
    {
        "name": "volumemute",
        "fn": skill_volumemute,
        "aliases": [
            "mute volume", "mute system", "system mute", "toggle mute",
        ],
    },
]
