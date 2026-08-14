"""Time and date skills: time, date, timer, stopwatch."""

import threading
import time


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_time(args, speaker):
    rt = _rt()
    del args, speaker
    return rt.CommandResult(True, f"Current time: {time.strftime('%H:%M:%S')}")


def skill_date(args, speaker):
    rt = _rt()
    del args, speaker
    return rt.CommandResult(True, f"Today is {time.strftime('%A, %d %B %Y')}")


def skill_timer(args, speaker):
    rt = _rt()
    parts = (args or "").strip().split(None, 1)
    if not parts:
        return rt.CommandResult(False, "Use: timer <seconds> [label]")
    try:
        seconds = int(parts[0])
    except ValueError:
        return rt.CommandResult(False, "Use: timer <seconds> [label]  e.g. timer 30 pasta")
    if seconds < 1 or seconds > 3600:
        return rt.CommandResult(False, "Timer must be between 1 and 3600 seconds.")
    label = parts[1] if len(parts) > 1 else "Timer"

    def _fire():
        time.sleep(seconds)
        speaker.speak(f"{label} done! {seconds} seconds are up.")
        rt.audit({"type": "timer_fired", "label": label, "seconds": seconds})

    threading.Thread(target=_fire, daemon=True).start()
    return rt.CommandResult(True, f"{label} set for {seconds} seconds.")


def skill_stopwatch(args, speaker):
    rt = _rt()
    del speaker
    action = (args or "start").strip().lower()
    key = "__stopwatch_start__"
    if action in ("start", "go"):
        rt.memory_set(key, time.time(), triggered_by="stopwatch_started")
        return rt.CommandResult(True, "Stopwatch started.")
    if action in ("stop", "end", "check", "lap"):
        start = rt.memory_get(key)
        if not start:
            return rt.CommandResult(False, "No stopwatch running. Say: stopwatch start")
        elapsed = time.time() - float(start)
        mins, secs = divmod(int(elapsed), 60)
        result = f"Elapsed: {mins}m {secs}s"
        if action in ("stop", "end"):
            rt.memory_forget(key)
        return rt.CommandResult(True, result)
    return rt.CommandResult(False, "Use: stopwatch start / stop / check")


SKILLS = [
    {
        "name": "time",
        "fn": skill_time,
        "aliases": [
            "what time is it", "current time", "tell me the time", "what's the time",
            "clock", "the time please",
            "hoe laat is het", "tijd", "quelle heure est il", "heure",
        ],
    },
    {
        "name": "date",
        "fn": skill_date,
        "aliases": [
            "what day is it", "today", "what's today", "current date",
            "what's the date", "what date is it", "today's date", "date today", "day today",
            "welke dag is het", "datum", "quelle date sommes nous", "date",
        ],
    },
    {
        "name": "timer",
        "fn": skill_timer,
        "aliases": ["set timer", "start timer", "start a timer",
                    "set alarm", "set an alarm", "alarm"],
    },
    {
        "name": "stopwatch",
        "fn": skill_stopwatch,
        "aliases": ["start stopwatch", "time me"],
    },
]
