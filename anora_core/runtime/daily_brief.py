"""Daily brief — delivered on the first interaction of each calendar day.

On startup, call ``maybe_deliver_brief(speaker)`` after the initial greeting.
It checks whether today's brief has already been shown; if not, it collects:
  - Pending (undone) task count from task_list()
  - Active reminder count from reminder_list()
  - Last session summary from episodic memory
Then speaks the assembled brief and records today's date so it won't repeat.

State is persisted to ``data/runtime/daily_brief_state.json``.
"""

import json
import os
from collections import Counter
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# State file helpers
# ---------------------------------------------------------------------------

def _state_path() -> str:
    try:
        from anora import CFG
        from anora_core.utils import data_path
        return data_path(CFG.get("daily_brief_state_file", "data/runtime/daily_brief_state.json"))
    except Exception:
        return os.path.join("data", "runtime", "daily_brief_state.json")


def _load_state() -> dict:
    try:
        with open(_state_path(), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_state(data: dict) -> None:
    path = _state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


# ---------------------------------------------------------------------------
# C3 — Belgian seasonal dates (month, day, label)
# ---------------------------------------------------------------------------

BELGIAN_KEY_DATES: List[Tuple[int, int, str]] = [
    # Public holidays
    (1, 1, "New Year's Day"),
    (5, 1, "Labour Day"),
    (7, 21, "Belgian National Day"),
    (8, 15, "Assumption of Mary"),
    (11, 1, "All Saints' Day"),
    (11, 11, "Armistice Day"),
    (12, 25, "Christmas Day"),
    # Administrative deadlines
    (6, 30, "Tax-on-web filing deadline"),
    # School holiday boundaries (Flemish Community, approximate)
    (7, 1, "Start of summer school holidays"),
    (9, 1, "End of summer school holidays"),
    (10, 28, "Start of autumn school break"),
    (11, 3, "End of autumn school break"),
    (12, 23, "Start of Christmas school break"),
    (1, 6, "End of Christmas school break"),
    (2, 24, "Start of carnival school break"),
    (3, 2, "End of carnival school break"),
    (4, 7, "Start of Easter school break"),
    (4, 21, "End of Easter school break"),
]

# Easter-dependent holidays are computed dynamically; see _easter_dates().


def _easter_sunday(year: int) -> date:
    """Compute Easter Sunday for *year* using the Anonymous Gregorian algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _easter_dates(year: int) -> List[Tuple[int, int, str]]:
    """Return (month, day, label) for Easter-dependent Belgian holidays."""
    easter = _easter_sunday(year)
    from datetime import timedelta
    return [
        ((easter + timedelta(days=1)).month, (easter + timedelta(days=1)).day, "Easter Monday"),
        ((easter + timedelta(days=39)).month, (easter + timedelta(days=39)).day, "Ascension Day"),
        ((easter + timedelta(days=50)).month, (easter + timedelta(days=50)).day, "Whit Monday"),
    ]


def get_upcoming_belgian_dates(days_ahead: int = 7) -> List[str]:
    """Return labels of Belgian key dates occurring within *days_ahead* days."""
    today = date.today()
    year = today.year

    all_dates = list(BELGIAN_KEY_DATES) + _easter_dates(year)
    # Also check dates from the next year (for January dates near Dec 31)
    all_dates += _easter_dates(year + 1)

    upcoming: List[str] = []
    for month, day, label in all_dates:
        try:
            for y in (year, year + 1):
                d = date(y, month, day)
                delta = (d - today).days
                if 0 <= delta <= days_ahead:
                    upcoming.append(label)
                    break
        except ValueError:
            continue
    return upcoming


# ---------------------------------------------------------------------------
# C4 — Usage pattern detection
# ---------------------------------------------------------------------------

def get_top_topics(min_interactions: int = 20, top_n: int = 3) -> List[Tuple[str, int]]:
    """Scan episodic memory for conversation events and return the top *top_n*
    topics/intents by frequency.

    Returns an empty list if fewer than *min_interactions* conversation
    episodes exist (not enough data to be meaningful).
    """
    try:
        from anora_core.memory.store import episodic_all
        from anora_core.conversation.session_store import detect_topic
    except Exception:
        return []

    episodes = episodic_all()
    conversation_eps = [
        ep for ep in episodes if ep.get("type") == "conversation"
    ]

    if len(conversation_eps) < min_interactions:
        return []

    counter: Counter = Counter()
    for ep in conversation_eps:
        # Try topic detection on the user text first
        user_text = ep.get("summary", "") or ep.get("details", {}).get("user_text", "")
        topic = detect_topic(user_text)
        if topic:
            counter[topic] += 1
        else:
            # Fall back to the skill/intent name
            intent = ep.get("details", {}).get("intent", "")
            if intent and intent not in ("unknown", "greeting", "farewell", "chitchat"):
                counter[intent] += 1

    return counter.most_common(top_n)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def should_show_brief() -> bool:
    """Return True if today's brief has not yet been delivered."""
    return _load_state().get("last_brief_date") != date.today().isoformat()


def mark_brief_shown() -> None:
    """Record that today's brief has been delivered."""
    state = _load_state()
    state["last_brief_date"] = date.today().isoformat()
    _save_state(state)


def _build_evolution_morning_report() -> str:
    """K4.1: Build the evolution overnight report for the morning brief.

    Returns an empty string if the scheduler didn't run or the feature
    is disabled. Supports trilingual output (EN/NL/FR).
    """
    try:
        from anora import CFG as _evo_cfg
        if not _evo_cfg.get("evolution_morning_report_enabled", True):
            return ""
    except Exception:
        pass

    try:
        from anora_core.self_evolving.scheduler import EvolutionScheduler

        # Try to get the scheduler from the app
        scheduler = None
        try:
            import anora
            scheduler = getattr(anora, '_evolution_scheduler', None)
        except Exception:
            pass

        if scheduler is None:
            scheduler = EvolutionScheduler(config_path="data/anora_config.json")

        report = scheduler.get_last_report()
        if report is None:
            return ""

        # Only include if the report is from today or yesterday
        from datetime import date as _date
        today = _date.today().isoformat()
        yesterday = (_date.today() - __import__("datetime").timedelta(days=1)).isoformat()
        if report.date not in (today, yesterday):
            return ""

        # Determine language
        lang = "en"
        try:
            from anora import CFG as _lang_cfg
            lang_name = str(_lang_cfg.get("speech_language", "english")).lower()
            if "dutch" in lang_name or "nl" in lang_name:
                lang = "nl"
            elif "french" in lang_name or "fr" in lang_name:
                lang = "fr"
        except Exception:
            pass

        if report.issues_found == 0:
            if lang == "nl":
                return "Vannacht waren er geen problemen. Alles werkt goed. "
            elif lang == "fr":
                return "Cette nuit, aucun problème. Tout fonctionne bien. "
            return "Last night there were no problems. Everything is working well. "

        fixed = report.issues_fixed_by_anora + report.issues_fixed_by_claude
        unresolved = report.issues_unresolved

        if lang == "nl":
            text = f"Vannacht heb ik {report.issues_found} problemen gevonden. "
            if report.issues_fixed_by_anora > 0:
                text += f"{report.issues_fixed_by_anora} heb ik zelf opgelost. "
            if report.issues_fixed_by_claude > 0:
                text += f"{report.issues_fixed_by_claude} heb ik aan Claude gevraagd. "
            if unresolved > 0:
                text += f"Ik heb {unresolved} probleem niet kunnen oplossen. Wil je de details horen? "
            else:
                text += "Alle tests slagen. Niets te doen voor jou. "
        elif lang == "fr":
            text = f"Cette nuit, j'ai trouvé {report.issues_found} problèmes. "
            if report.issues_fixed_by_anora > 0:
                text += f"J'en ai résolu {report.issues_fixed_by_anora} moi-même. "
            if report.issues_fixed_by_claude > 0:
                text += f"J'ai demandé à Claude pour {report.issues_fixed_by_claude}. "
            if unresolved > 0:
                text += f"Je n'ai pas pu résoudre {unresolved} problème. Veux-tu les détails? "
            else:
                text += "Tous les tests passent. Rien à faire pour toi. "
        else:
            text = f"Last night I found {report.issues_found} issues. "
            if report.issues_fixed_by_anora > 0:
                text += f"I fixed {report.issues_fixed_by_anora} myself. "
            if report.issues_fixed_by_claude > 0:
                text += f"Claude helped fix {report.issues_fixed_by_claude}. "
            if unresolved > 0:
                text += f"I couldn't fix {unresolved} issue. Want to hear the details? "
            else:
                text += "All tests pass. Nothing for you to do. "

        return text

    except Exception:
        return ""


def build_brief_text() -> str:
    """Assemble the daily brief string from live data sources.

    Falls back gracefully if any data source is unavailable.
    Now supports trilingual output (EN/NL/FR) via the proactive module.
    """
    # -- K4.1: Evolution overnight report (at the START of the brief) -----
    evolution_report = _build_evolution_morning_report()

    # -- Task count (all undone tasks) ------------------------------------
    task_count = 0
    try:
        from anora_core.workflow.task_management import task_list
        task_count = len(task_list())
    except Exception:
        pass

    # -- Tasks due within 24 hours (C2) -----------------------------------
    due_soon_count = 0
    due_soon_texts: list = []
    try:
        from anora_core.workflow.task_management import tasks_due_within
        due_soon = tasks_due_within(hours=24.0)
        due_soon_count = len(due_soon)
        due_soon_texts = [t.get("text", "") for t in due_soon[:3]]  # cap at 3 for speech
    except Exception:
        pass

    # -- Active reminder count --------------------------------------------
    # Daily reminders are always active; once-off reminders count until fired.
    reminder_count = 0
    try:
        from anora_core.workflow.task_management import reminder_list
        reminders = reminder_list()
        reminder_count = sum(
            1 for r in reminders
            if r.get("type") == "daily" or
               (r.get("type") == "once" and not r.get("fired", False))
        )
    except Exception:
        pass

    # -- Last session summary from episodic memory ------------------------
    last_summary: Optional[str] = None
    try:
        from anora_core.memory.store import episodic_recent
        for ep in episodic_recent(limit=20):
            if ep.get("type") == "session_summary":
                raw = ep.get("summary", "").strip()
                if raw:
                    last_summary = raw
                break
    except Exception:
        pass

    # -- 4.2: Detect language for trilingual brief -------------------------
    lang = "en"
    try:
        from anora_core.runtime.proactive import detect_proactive_language
        lang = detect_proactive_language()
    except Exception:
        pass

    # -- Time-of-day greeting (trilingual) --------------------------------
    try:
        from anora_core.runtime.proactive import build_trilingual_greeting, get_template
        greeting = build_trilingual_greeting(lang)
    except Exception:
        hour = datetime.now().hour
        if hour < 12:
            greeting = "Good morning"
        elif hour < 18:
            greeting = "Good afternoon"
        else:
            greeting = "Good evening"

    # -- Assemble (trilingual) --------------------------------------------
    try:
        from anora_core.runtime.proactive import get_template as _gt
        task_label = _gt("task_singular" if task_count == 1 else "task_plural", lang)
        reminder_label = _gt("reminder_singular" if reminder_count == 1 else "reminder_plural", lang)
    except Exception:
        task_label = "task" if task_count == 1 else "tasks"
        reminder_label = "reminder" if reminder_count == 1 else "reminders"

    brief = ""
    # K4.1: Evolution report goes FIRST in the morning brief
    if evolution_report:
        brief += evolution_report

    try:
        from anora_core.runtime.proactive import get_template as _gt2
        brief += _gt2("brief_tasks_reminders", lang,
                       greeting=greeting, task_count=task_count,
                       task_label=task_label, reminder_count=reminder_count,
                       reminder_label=reminder_label)
    except Exception:
        brief += (
            f"{greeting}! You have {task_count} pending {task_label} "
            f"and {reminder_count} active {reminder_label}."
        )

    # Mention tasks with deadlines due within today (C2, trilingual)
    if due_soon_count > 0:
        try:
            from anora_core.runtime.proactive import get_template as _gt3
            due_label = _gt3("task_singular" if due_soon_count == 1 else "task_plural", lang)
            brief += " " + _gt3("brief_due_soon", lang,
                                count=due_soon_count, label=due_label)
        except Exception:
            due_label = "task" if due_soon_count == 1 else "tasks"
            brief += f" {due_soon_count} {due_label} due within the next 24 hours."
        for t in due_soon_texts:
            brief += f" Deadline: {t}."

    if last_summary:
        # Trim aggressively to keep the spoken brief short
        summary_snippet = last_summary[:200].rstrip()
        if len(last_summary) > 200:
            summary_snippet += "..."
        try:
            from anora_core.runtime.proactive import get_template as _gt4
            brief += " " + _gt4("brief_last_session", lang, summary=summary_snippet)
        except Exception:
            brief += f" Last session: {summary_snippet}"

    # -- C3: Upcoming Belgian key dates (trilingual) ----------------------
    try:
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        if upcoming:
            try:
                from anora_core.runtime.proactive import get_template as _gt5
                if len(upcoming) == 1:
                    brief += " " + _gt5("brief_upcoming_dates_single", lang,
                                        dates=upcoming[0])
                else:
                    joined = ", ".join(upcoming[:-1]) + f" and {upcoming[-1]}"
                    brief += " " + _gt5("brief_upcoming_dates_multi", lang,
                                        dates=joined)
            except Exception:
                if len(upcoming) == 1:
                    brief += f" Heads up: {upcoming[0]} is coming up this week."
                else:
                    joined = ", ".join(upcoming[:-1]) + f" and {upcoming[-1]}"
                    brief += f" Heads up: {joined} are coming up this week."
    except Exception:
        pass

    # -- C4: Top topics from usage patterns (trilingual) ------------------
    try:
        top = get_top_topics(min_interactions=20, top_n=3)
        if top:
            labels = [name for name, _count in top]
            try:
                from anora_core.runtime.proactive import get_template as _gt6
                brief += " " + _gt6("brief_top_topics", lang,
                                    topics=", ".join(labels))
            except Exception:
                brief += f" Your most frequent topics lately: {', '.join(labels)}."
    except Exception:
        pass

    # -- E1.1: Garbage collection reminders for tomorrow ------------------
    try:
        from skills.belgian_life import get_garbage_reminders
        garbage = get_garbage_reminders()
        for reminder in garbage:
            brief += f" {reminder}"
    except Exception:
        pass

    # -- E5.8: Answer quality summary (optional, config flag) -------------
    try:
        from anora import CFG as _brief_cfg
        if _brief_cfg.get("answer_quality_in_daily_brief", False):
            from anora_core.knowledge.answer_quality import get_answer_quality_summary
            aq = get_answer_quality_summary(days=7)
            if aq["total_queries"] > 0:
                brief += (
                    f" Last 7 days: {aq['total_queries']} queries"
                    f" ({aq['pct_from_web']}% web, {aq['pct_from_faiss']}% memory,"
                    f" {aq['pct_from_kb']}% knowledge base,"
                    f" {aq['pct_no_answer']}% unanswered)."
                )
    except Exception:
        pass

    return brief


def maybe_deliver_brief(speaker) -> None:
    """Speak and mark the daily brief if it has not yet been shown today.

    Designed to be called once from startup, after the initial online greeting.
    All errors are swallowed so a data problem never blocks startup.

    Now integrates the proactive gate (4.2): checks user mode, deduplication,
    and quiet hours before delivering.
    """
    try:
        if not should_show_brief():
            return

        # -- 4.2: Proactive gate check ------------------------------------
        try:
            from anora_core.runtime.proactive import should_deliver_alert, record_alert_sent
            from anora import CFG as _brief_cfg
            user_mode = _brief_cfg.get("proactive_user_mode", "full")
            gate = should_deliver_alert("daily_brief", user_mode=user_mode)
            if not gate["deliver"]:
                try:
                    from anora import audit
                    audit({"type": "daily_brief_suppressed",
                           "reason": gate["reason"],
                           "date": date.today().isoformat()})
                except Exception:
                    pass
                return
        except Exception:
            pass  # If proactive module unavailable, deliver anyway

        text = build_brief_text()
        speaker.speak(text)
        # Show a toast notification with a compact summary
        try:
            from anora_core.runtime.notifications import toast
            # Keep the toast body short — first 200 chars of the brief
            toast_body = text[:200].rstrip()
            if len(text) > 200:
                toast_body += "\u2026"
            toast("Anora \u2014 Daily Brief", toast_body, timeout=15)
        except Exception:
            pass
        mark_brief_shown()

        # -- 4.2: Record deduplication state ------------------------------
        try:
            from anora_core.runtime.proactive import record_alert_sent
            record_alert_sent("daily_brief")
        except Exception:
            pass

        try:
            from anora import audit
            audit({"type": "daily_brief_delivered", "date": date.today().isoformat()})
        except Exception:
            pass
    except Exception as exc:
        try:
            from anora import audit
            audit({"type": "daily_brief_error", "error": str(exc)})
        except Exception:
            pass
