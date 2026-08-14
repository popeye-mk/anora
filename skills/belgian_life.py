"""Belgian life skills: belgium, belgiumlink, garbage collection,
pharmacy on-call, tax & admin deadlines.

Consolidated from skills/belgium.py (E0.1b) — single file for all
Belgian-domain skills.  Future Belgian life skills (school holidays,
energy contracts) are added here in Stage E1.
"""

import json
import os
import re
import webbrowser
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _handle_belgium_query_with_extensions(user_id: str, query: str) -> Optional[str]:
    """Try to handle Belgium query with extensions (if available)."""
    rt = _rt()
    if not rt.EXTENSIONS_AVAILABLE or not getattr(rt, '_session_store', None):
        return None

    try:
        session = rt._session_store.get_or_create(user_id)
        from anora_core.anora_extensions import SimpleNLU, BelgiumKBService

        nlu = SimpleNLU()
        parsed = nlu.parse(query)

        belgium_topics = {
            "appointment_doctor", "tax", "municipality", "transport",
            "housing", "pharmacy_duty", "holidays", "ebox",
            "social_benefits", "banking", "employment_agencies", "education", "work",
        }

        if parsed["intent"] in belgium_topics:
            response = rt.ResponseTemplate.get_response(
                parsed["intent"],
                parsed["language"],
                {"mutuality": "your local mutuality"},
            )

            links = rt.IntegrationService.find_relevant_links(query)
            if links:
                response += "\n\nRelevant resources:"
                for link, url in links[:2]:
                    response += f"\n\u2022 {link.description}: {url}"

            session.add_turn(query, response, parsed["intent"], parsed["language"])
            rt._session_store.save(user_id)

            return response
    except Exception as e:
        print(f"[DEBUG] Extensions handler error: {e}")

    return None


def skill_belgiumlink(args, speaker):
    rt = _rt()
    query = (args or "").strip()
    if not query:
        known = ", ".join(
            sorted(str(item.get("label", "")) for item in rt.BELGIUM_OFFICIAL_LINKS.values())
        )
        return rt.CommandResult(False, f"Use: belgiumlink <topic>. Known links: {known}")

    link = rt.best_belgium_official_link(query)
    if not link:
        return rt.CommandResult(False, "No official Belgium link matched that query.")

    # SECURITY GATE: Before opening any external URL, the domain is checked
    # against the 5.9M-entry blocklist database (malware, phishing, adult,
    # crypto-scam).  If the link passes, require_approval asks the user for
    # explicit voice consent — critical for blind-accessible safety.
    if not rt.require_approval("open", f"official site {link['label']}", speaker):
        return rt.CommandResult(False, "Cancelled.")

    try:
        webbrowser.open(link["url"])
        rt.audit({
            "type": "belgium_official_link_opened",
            "query": query,
            "link_key": link["key"],
            "url": link["url"],
        })
        return rt.CommandResult(True, f"Opening {link['label']}: {link['url']}")
    except Exception as exc:
        return rt.CommandResult(False, f"Could not open link: {exc}")


def skill_belgium(args, speaker):
    del speaker
    rt = _rt()
    query = (args or "").strip()
    if query:
        # The skill alias "belgium" is consumed by REG.resolve, so re-add it
        # to preserve the context token for topic scoring.
        if "belgium" not in query.lower() and "belgian" not in query.lower():
            query = f"belgium {query}"
        user_id = "local-user"
        enhanced_answer = _handle_belgium_query_with_extensions(user_id, query)
        if enhanced_answer:
            return rt.CommandResult(True, enhanced_answer)
        answer = rt.belgium_quick_answer(query)
        if answer:
            link = rt.best_belgium_official_link(query)
            hint = ""
            if link:
                hint = f"\nTip: say 'Anora belgiumlink {query}' to open {link['label']}."
            return rt.CommandResult(True, answer + hint)
        online_ans = rt.online_quick_answer(f"Belgium {query}")
        if online_ans:
            return rt.CommandResult(True, online_ans)
        return rt.CommandResult(False, "")
    topics = (
        "municipality, address registration, eid, healthcare, mutuality, pharmacy, "
        "taxes, tax on web, bank account, housing, utilities, employment, transport, "
        "emergency, education, immigration, just moved, new in belgium, new job, "
        "need a doctor, child benefit, work permit, immigration office, "
        "public services portal, residence permit, rental contract, tenant rights, "
        "vdab, actiris, forem, driving license, social security, pension, "
        "waste recycling, insurance, marriage, childcare, voting, public holidays, "
        "self employed, consumer rights, digital services"
    )
    return rt.CommandResult(True, f"I can help with Belgian administration. Topics: {topics}")


# ---------------------------------------------------------------------------
# Garbage collection (E1.1)
# ---------------------------------------------------------------------------

_GARBAGE_SCHEDULE_PATH = os.path.join("data", "runtime", "garbage_schedule.json")

# Belgian collection types for reference / validation
BELGIAN_COLLECTION_TYPES = ("restafval", "PMD", "papier/karton", "GFT", "grofvuil")

_WEEKDAY_MAP = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def _resolve_path(path: str) -> str:
    """Resolve *path* relative to the project root."""
    if os.path.isabs(path):
        return path
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, path)


def _load_garbage_schedule(path: Optional[str] = None) -> Dict[str, Any]:
    """Load the garbage schedule config; return empty skeleton on error."""
    resolved = _resolve_path(path or _GARBAGE_SCHEDULE_PATH)
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            data.setdefault("gemeente", "")
            data.setdefault("schedules", [])
            return data
    except Exception:
        return {"gemeente": "", "schedules": []}


def _save_garbage_schedule(data: Dict[str, Any],
                           path: Optional[str] = None) -> None:
    """Persist garbage schedule atomically."""
    resolved = _resolve_path(path or _GARBAGE_SCHEDULE_PATH)
    os.makedirs(os.path.dirname(resolved), exist_ok=True)
    tmp = resolved + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, resolved)


def _next_collection_date(entry: Dict[str, Any],
                          ref_date: Optional[date] = None) -> Optional[date]:
    """Compute the next collection date for a schedule entry.

    Uses ``next_date`` if present and in the future, otherwise calculates
    from ``weekday`` + ``frequency``.
    """
    today = ref_date or date.today()

    # If an explicit next_date is stored and still in the future, use it.
    nd_str = entry.get("next_date", "")
    if nd_str:
        try:
            nd = date.fromisoformat(nd_str)
            if nd >= today:
                return nd
        except (ValueError, TypeError):
            pass

    weekday_str = entry.get("weekday", "").lower()
    target_wd = _WEEKDAY_MAP.get(weekday_str)
    if target_wd is None:
        return None

    # Find the next occurrence of the target weekday on or after today.
    days_ahead = (target_wd - today.weekday()) % 7
    if days_ahead == 0:
        # Today is collection day — still counts as "next".
        return today
    return today + timedelta(days=days_ahead)


def _advance_next_date(entry: Dict[str, Any]) -> None:
    """Advance ``next_date`` past today based on frequency."""
    today = date.today()
    nd = _next_collection_date(entry, today)
    if nd is None:
        return
    freq = entry.get("frequency", "weekly").lower()
    step = timedelta(weeks=2) if freq == "biweekly" else timedelta(weeks=1)
    while nd < today:
        nd += step
    entry["next_date"] = nd.isoformat()


def skill_garbage_schedule(args, speaker):
    """Report the next garbage collection date(s)."""
    del speaker
    rt = _rt()
    data = _load_garbage_schedule()

    if not data["gemeente"]:
        return rt.CommandResult(
            False,
            "No gemeente configured. Say 'I live in <gemeente>' to set it.",
        )

    schedules = data.get("schedules", [])
    if not schedules:
        return rt.CommandResult(
            False,
            f"No collection schedules configured for {data['gemeente']}.",
        )

    query = (args or "").strip().lower()

    # If user asks about a specific type, filter.
    filtered = schedules
    if query:
        filtered = [
            s for s in schedules
            if query in s.get("type", "").lower()
        ]
        if not filtered:
            types_available = ", ".join(s.get("type", "?") for s in schedules)
            return rt.CommandResult(
                False,
                f"No '{query}' schedule found. Available types: {types_available}",
            )

    today = date.today()
    lines: List[str] = [f"Garbage collection for {data['gemeente']}:"]
    for entry in sorted(filtered, key=lambda e: _next_collection_date(e, today) or today + timedelta(days=999)):
        nd = _next_collection_date(entry, today)
        ctype = entry.get("type", "unknown")
        if nd:
            lines.append(f"  {ctype}: {nd.strftime('%A %d %B %Y')}")
        else:
            lines.append(f"  {ctype}: date unknown")

    return rt.CommandResult(True, "\n".join(lines))


def skill_set_gemeente(args, speaker):
    """Set the user's gemeente for garbage collection schedules."""
    del speaker
    rt = _rt()
    raw = (args or "").strip()
    if not raw:
        return rt.CommandResult(False, "Please specify a gemeente name.")

    # Parse patterns like "I live in Beringen" / "mijn gemeente is Beringen"
    gemeente = raw
    for prefix in (
        "i live in ", "my gemeente is ", "my municipality is ",
        "mijn gemeente is ", "ik woon in ", "ik woon te ",
        "j'habite à ", "j'habite a ", "ma commune est ",
    ):
        if raw.lower().startswith(prefix):
            gemeente = raw[len(prefix):].strip()
            break

    if not gemeente:
        return rt.CommandResult(False, "Could not parse the gemeente name.")

    data = _load_garbage_schedule()
    data["gemeente"] = gemeente
    _save_garbage_schedule(data)

    return rt.CommandResult(
        True,
        f"Gemeente set to {gemeente}. "
        "You can now configure collection schedules.",
    )


def get_garbage_reminders(ref_date: Optional[date] = None) -> List[str]:
    """Return reminder strings for collections happening tomorrow.

    Designed for integration with the daily brief.
    """
    today = ref_date or date.today()
    tomorrow = today + timedelta(days=1)
    data = _load_garbage_schedule()

    if not data["gemeente"] or not data.get("schedules"):
        return []

    reminders: List[str] = []
    for entry in data["schedules"]:
        nd = _next_collection_date(entry, today)
        if nd == tomorrow:
            ctype = entry.get("type", "collection")
            reminders.append(
                f"Reminder: {ctype} collection tomorrow, "
                "put the bag out tonight."
            )
    return reminders


# ---------------------------------------------------------------------------
# Pharmacy on-call lookup (E1.2)
# ---------------------------------------------------------------------------

_PHARMACY_ONCALL_PATH = os.path.join("data", "runtime", "pharmacy_oncall.json")


def _load_pharmacy_oncall(path: Optional[str] = None) -> Dict[str, Any]:
    """Load the pharmacy on-call lookup table; return empty on error."""
    resolved = _resolve_path(path or _PHARMACY_ONCALL_PATH)
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            data.setdefault("pharmacies", {})
            return data
    except Exception:
        return {"pharmacies": {}}


def _get_user_postal_code() -> Optional[str]:
    """Read postal_code from the user's profile (if available)."""
    try:
        rt = _rt()
        profile = getattr(rt, "USER_PROFILE", None) or {}
        return profile.get("postal_code")
    except Exception:
        return None


def skill_pharmacy_oncall(args, speaker):
    """Look up the on-call pharmacy for a postal code."""
    del speaker
    rt = _rt()
    raw = (args or "").strip()

    # Try to extract a postal code from args, fall back to user profile.
    postal_code = None
    if raw:
        # Look for a 4-digit Belgian postal code in the input.
        import re
        match = re.search(r"\b(\d{4})\b", raw)
        if match:
            postal_code = match.group(1)
    if not postal_code:
        postal_code = _get_user_postal_code()
    if not postal_code:
        return rt.CommandResult(
            False,
            "No postal code provided. Say 'pharmacy on call 3500' or set "
            "your postal code in your profile.",
        )

    # On-call pharmacies rotate DAILY — a local table can never stay
    # correct. The official lookup is the only reliable source; the
    # local file is just an optional user-maintained override (e.g. for
    # your own regular pharmacy).
    _official = (
        f"Official on-call pharmacy lookup for {postal_code}:\n"
        "  • www.apotheek.be (Dutch) or www.pharmacie.be (French) — "
        "enter your postal code under 'wachtdienst' / 'pharmacie de garde'\n"
        "  • Phone: 0903 99 000 (pharmacy on-call line, paid number)\n"
        "This rotates daily, so always check the official source."
    )

    data = _load_pharmacy_oncall()
    pharmacies = data.get("pharmacies", {}).get(postal_code)
    if not pharmacies:
        return rt.CommandResult(True, _official)

    lines: List[str] = [f"Your saved pharmacy entries for {postal_code}:"]
    for ph in pharmacies:
        name = ph.get("name", "Unknown")
        address = ph.get("address", "")
        phone = ph.get("phone", "")
        parts = [name]
        if address:
            parts.append(address)
        if phone:
            parts.append(phone)
        lines.append("  " + " — ".join(parts))
    lines.append("")
    lines.append("Note: saved entries don't track the daily rotation. " + _official)

    return rt.CommandResult(True, "\n".join(lines))


# ---------------------------------------------------------------------------
# Belgian tax & admin deadlines (E1.3)
# ---------------------------------------------------------------------------

_TAX_DEADLINES_PATH = os.path.join("data", "runtime", "tax_deadlines.json")

# Built-in Belgian fiscal calendar (update annually).
_BUILTIN_DEADLINES = [
    {"name": "Aanslagbiljet PB", "month": 6, "day": 30,
     "description": "Personal income tax filing deadline"},
    {"name": "Voorafbetaling Q1", "month": 4, "day": 10,
     "description": "Advance tax payment Q1"},
    {"name": "Voorafbetaling Q2", "month": 7, "day": 10,
     "description": "Advance tax payment Q2"},
    {"name": "Voorafbetaling Q3", "month": 10, "day": 10,
     "description": "Advance tax payment Q3"},
    {"name": "Voorafbetaling Q4", "month": 12, "day": 20,
     "description": "Advance tax payment Q4"},
]


def _load_tax_deadlines(path: Optional[str] = None) -> Dict[str, Any]:
    """Load custom tax deadlines; return empty skeleton on error."""
    resolved = _resolve_path(path or _TAX_DEADLINES_PATH)
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            data.setdefault("custom_deadlines", [])
            return data
    except Exception:
        return {"custom_deadlines": []}


def _save_tax_deadlines(data: Dict[str, Any],
                        path: Optional[str] = None) -> None:
    """Persist custom tax deadlines atomically."""
    resolved = _resolve_path(path or _TAX_DEADLINES_PATH)
    os.makedirs(os.path.dirname(resolved), exist_ok=True)
    tmp = resolved + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, resolved)


def _all_deadlines(custom_data: Dict[str, Any],
                   ref_date: Optional[date] = None,
                   ) -> List[Dict[str, Any]]:
    """Return all deadlines (built-in + custom) with next occurrence date."""
    today = ref_date or date.today()
    result: List[Dict[str, Any]] = []

    for d in _BUILTIN_DEADLINES:
        try:
            this_year = date(today.year, d["month"], d["day"])
        except ValueError:
            continue
        next_date = this_year if this_year >= today else date(today.year + 1, d["month"], d["day"])
        result.append({
            "name": d["name"],
            "description": d.get("description", ""),
            "next_date": next_date,
            "builtin": True,
        })

    for c in custom_data.get("custom_deadlines", []):
        m = c.get("month")
        dy = c.get("day")
        if not m or not dy:
            continue
        try:
            this_year = date(today.year, m, dy)
        except ValueError:
            continue
        next_date = this_year if this_year >= today else date(today.year + 1, m, dy)
        result.append({
            "name": c.get("name", "Custom deadline"),
            "description": c.get("description", ""),
            "next_date": next_date,
            "builtin": False,
        })

    result.sort(key=lambda e: e["next_date"])
    return result


def skill_tax_deadlines(args, speaker):
    """Report upcoming Belgian tax & admin deadlines."""
    del speaker
    rt = _rt()
    custom_data = _load_tax_deadlines()
    today = date.today()
    deadlines = _all_deadlines(custom_data, today)

    if not deadlines:
        return rt.CommandResult(False, "No tax deadlines configured.")

    lines: List[str] = ["Upcoming Belgian tax & admin deadlines:"]
    for d in deadlines:
        days_until = (d["next_date"] - today).days
        label = d["name"]
        dt_str = d["next_date"].strftime("%d %B %Y")
        if days_until == 0:
            lines.append(f"  {label}: TODAY ({dt_str})")
        elif days_until <= 14:
            lines.append(f"  {label}: {dt_str} ({days_until} days)")
        else:
            lines.append(f"  {label}: {dt_str}")

    return rt.CommandResult(True, "\n".join(lines))


def skill_set_tax_deadline(args, speaker):
    """Set a custom tax/admin deadline (e.g. car insurance renewal)."""
    del speaker
    rt = _rt()
    raw = (args or "").strip()
    if not raw:
        return rt.CommandResult(
            False,
            "Please specify a deadline. Example: "
            "'my car insurance renews on november 15'",
        )

    # Parse month + day from natural language.
    _MONTH_MAP = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12,
        # Dutch
        "januari": 1, "februari": 2, "maart": 3, "mei": 5,
        "juni": 6, "juli": 7, "augustus": 8, "oktober": 10,
        # French
        "janvier": 1, "février": 2, "fevrier": 2, "mars": 3,
        "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
        "août": 8, "aout": 8, "septembre": 9, "octobre": 10,
        "novembre": 11, "décembre": 12, "decembre": 12,
    }

    raw_lower = raw.lower()
    month = None
    day = None

    # Try "<month> <day>" or "<day> <month>" patterns.
    for mname, mnum in _MONTH_MAP.items():
        if mname in raw_lower:
            month = mnum
            # Find a nearby number for the day.
            match = re.search(r"\b(\d{1,2})\b", raw_lower)
            if match:
                day = int(match.group(1))
            break

    if month is None or day is None or day < 1 or day > 31:
        return rt.CommandResult(
            False,
            "Could not parse a date. Example: 'november 15' or '15 november'.",
        )

    # Validate the date.
    try:
        date(2024, month, day)  # use leap year to allow feb 29
    except ValueError:
        return rt.CommandResult(False, f"Invalid date: month {month}, day {day}.")

    # Derive a name: take text before the date portion (month name or
    # "on <month>"), stripping known verb phrases.
    # Strategy: split on the first month-name occurrence to get the
    # subject, then fall back to prefix stripping.
    name_part = raw
    for mname in _MONTH_MAP:
        idx = raw_lower.find(mname)
        if idx > 0:
            name_part = raw[:idx].strip()
            break

    # Strip common verb / preposition tails.
    for tail in (
        " renews on", " renews", " on", " op", " le",
        " vernieuwt op", " vernieuwt", " renouvelle le", " renouvelle",
    ):
        if name_part.lower().endswith(tail):
            name_part = name_part[: -len(tail)].strip()

    # Strip known leading phrases.
    for prefix in (
        "my ", "set deadline ", "set tax deadline ", "deadline ",
        "add deadline ", "mijn ", "mon ",
    ):
        if name_part.lower().startswith(prefix):
            name_part = name_part[len(prefix):].strip()
            break

    # Remove any stray digits left over.
    name_part = re.sub(r"\b\d{1,2}\b", "", name_part).strip(" ,.-/")
    if not name_part:
        name_part = "Custom deadline"

    # Capitalise nicely.
    name = name_part.strip().capitalize() if name_part.strip() else "Custom deadline"

    data = _load_tax_deadlines()

    # Replace existing custom deadline with the same name (case-insensitive).
    data["custom_deadlines"] = [
        c for c in data["custom_deadlines"]
        if c.get("name", "").lower() != name.lower()
    ]
    data["custom_deadlines"].append({
        "name": name,
        "month": month,
        "day": day,
        "description": f"User-configured: {raw}",
    })

    _save_tax_deadlines(data)

    month_name = date(2024, month, day).strftime("%B")
    return rt.CommandResult(
        True,
        f"Custom deadline '{name}' set for {month_name} {day}. "
        "I'll remind you 14 days before.",
    )


def get_tax_reminders(ref_date: Optional[date] = None) -> List[str]:
    """Return reminder strings for deadlines within 14 days.

    Designed for integration with the daily brief / proactive reminders.
    """
    today = ref_date or date.today()
    custom_data = _load_tax_deadlines()
    deadlines = _all_deadlines(custom_data, today)

    reminders: List[str] = []
    for d in deadlines:
        days_until = (d["next_date"] - today).days
        if 0 <= days_until <= 14:
            dt_str = d["next_date"].strftime("%d %B %Y")
            if days_until == 0:
                reminders.append(
                    f"Tax deadline TODAY: {d['name']} ({dt_str})."
                )
            else:
                reminders.append(
                    f"Reminder: {d['name']} deadline in {days_until} days "
                    f"({dt_str})."
                )
    return reminders


# ---------------------------------------------------------------------------
# School holidays (E1.4)
# ---------------------------------------------------------------------------

# Hard-coded Belgian school holidays for 2025-2026 school year.
# Community-specific: Flanders, Wallonia, Brussels.
_SCHOOL_HOLIDAYS: Dict[str, List[Dict[str, Any]]] = {
    "flanders": [
        {"name": "Autumn break", "start": "2025-10-27", "end": "2025-11-02"},
        {"name": "Christmas break", "start": "2025-12-22", "end": "2026-01-04"},
        {"name": "Carnival break", "start": "2026-02-16", "end": "2026-02-22"},
        {"name": "Spring break", "start": "2026-04-06", "end": "2026-04-19"},
        {"name": "Summer break", "start": "2026-07-01", "end": "2026-08-31"},
    ],
    "wallonia": [
        {"name": "Autumn break (Toussaint)", "start": "2025-10-27", "end": "2025-11-02"},
        {"name": "Christmas break", "start": "2025-12-22", "end": "2026-01-04"},
        {"name": "Carnival break", "start": "2026-02-16", "end": "2026-02-22"},
        {"name": "Spring break", "start": "2026-04-06", "end": "2026-04-19"},
        {"name": "Summer break", "start": "2026-07-01", "end": "2026-08-31"},
    ],
    "brussels": [
        {"name": "Autumn break", "start": "2025-10-27", "end": "2025-11-02"},
        {"name": "Christmas break", "start": "2025-12-22", "end": "2026-01-04"},
        {"name": "Carnival break", "start": "2026-02-16", "end": "2026-02-22"},
        {"name": "Spring break", "start": "2026-04-06", "end": "2026-04-19"},
        {"name": "Summer break", "start": "2026-07-01", "end": "2026-08-31"},
    ],
}

# Aliases for community names (normalise user input).
_COMMUNITY_ALIASES: Dict[str, str] = {
    "flanders": "flanders", "vlaanderen": "flanders", "flemish": "flanders",
    "wallonia": "wallonia", "wallonië": "wallonia", "wallonie": "wallonia",
    "wallon": "wallonia", "french community": "wallonia",
    "brussels": "brussels", "brussel": "brussels", "bruxelles": "brussels",
}


def _get_user_community() -> Optional[str]:
    """Read community from the user's profile (if available)."""
    try:
        rt = _rt()
        profile = getattr(rt, "USER_PROFILE", None) or {}
        raw = profile.get("community", "")
        return _COMMUNITY_ALIASES.get(raw.lower().strip()) if raw else None
    except Exception:
        return None


def _next_school_holiday(community: str,
                         ref_date: Optional[date] = None,
                         ) -> Optional[Dict[str, Any]]:
    """Return the next upcoming school holiday for *community*.

    Returns a dict with ``name``, ``start`` (date), ``end`` (date) and
    ``days_until`` (int), or *None* when no future holiday is found.
    """
    today = ref_date or date.today()
    holidays = _SCHOOL_HOLIDAYS.get(community, [])

    for h in holidays:
        try:
            end = date.fromisoformat(h["end"])
            start = date.fromisoformat(h["start"])
        except (ValueError, TypeError, KeyError):
            continue
        # Holiday still relevant if end date hasn't passed.
        if end >= today:
            days_until = max((start - today).days, 0)
            return {
                "name": h["name"],
                "start": start,
                "end": end,
                "days_until": days_until,
            }
    return None


def skill_school_holidays(args, speaker):
    """Report the next school holiday for the user's Belgian community."""
    del speaker
    rt = _rt()
    raw = (args or "").strip().lower()

    # Try to detect community from args first.
    community = None
    for alias, canonical in _COMMUNITY_ALIASES.items():
        if alias in raw:
            community = canonical
            break
    if not community:
        community = _get_user_community()
    if not community:
        return rt.CommandResult(
            False,
            "No community configured. Please set your community in your "
            "profile (Flanders, Wallonia, or Brussels) or say e.g. "
            "'school holidays Flanders'.",
        )

    info = _next_school_holiday(community)
    if not info:
        return rt.CommandResult(
            False,
            f"No upcoming school holidays found for {community.title()}.",
        )

    start_str = info["start"].strftime("%d %B %Y")
    end_str = info["end"].strftime("%d %B %Y")
    if info["days_until"] == 0:
        status = "currently ongoing"
    else:
        status = f"in {info['days_until']} day{'s' if info['days_until'] != 1 else ''}"

    return rt.CommandResult(
        True,
        f"Next school holiday for {community.title()}: "
        f"{info['name']} — {start_str} to {end_str} ({status}).",
    )


# ---------------------------------------------------------------------------
# Energy contract awareness (E1.5)
# ---------------------------------------------------------------------------

_ENERGY_CONTRACT_PATH = os.path.join("data", "runtime", "energy_contract.json")

# Hard-coded Belgian average electricity rate (EUR/kWh) for reference.
_BELGIAN_AVG_RATE_KWH = 0.35


def _load_energy_contract(path: Optional[str] = None) -> Dict[str, Any]:
    """Load energy contract config; return empty skeleton on error."""
    resolved = _resolve_path(path or _ENERGY_CONTRACT_PATH)
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            data.setdefault("provider", "")
            data.setdefault("rate_kwh", None)
            data.setdefault("contract_end", "")
            return data
    except Exception:
        return {"provider": "", "rate_kwh": None, "contract_end": ""}


def _save_energy_contract(data: Dict[str, Any],
                          path: Optional[str] = None) -> None:
    """Persist energy contract atomically."""
    resolved = _resolve_path(path or _ENERGY_CONTRACT_PATH)
    os.makedirs(os.path.dirname(resolved), exist_ok=True)
    tmp = resolved + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, resolved)


def skill_energy_contract(args, speaker):
    """Report energy contract status and compare to Belgian average."""
    del speaker
    rt = _rt()
    data = _load_energy_contract()

    if not data["provider"]:
        return rt.CommandResult(
            False,
            "No energy contract configured. Use 'set energy contract' to "
            "store your provider, rate, and contract end date.",
        )

    lines: List[str] = [f"Energy contract with {data['provider']}:"]

    # Rate comparison.
    rate = data.get("rate_kwh")
    if rate is not None:
        diff = rate - _BELGIAN_AVG_RATE_KWH
        if diff > 0.02:
            verdict = f"above average ({_BELGIAN_AVG_RATE_KWH:.2f} EUR/kWh) — consider switching"
        elif diff < -0.02:
            verdict = f"below average ({_BELGIAN_AVG_RATE_KWH:.2f} EUR/kWh) — good deal"
        else:
            verdict = f"around average ({_BELGIAN_AVG_RATE_KWH:.2f} EUR/kWh)"
        lines.append(f"  Rate: {rate:.2f} EUR/kWh — {verdict}.")

    # Contract end date.
    end_str = data.get("contract_end", "")
    if end_str:
        try:
            end_date = date.fromisoformat(end_str)
            today = date.today()
            days_left = (end_date - today).days
            if days_left < 0:
                lines.append(f"  Contract ended {-days_left} day(s) ago — renew now!")
            elif days_left <= 30:
                lines.append(
                    f"  Contract ends {end_str} — {days_left} day(s) left. "
                    "Start comparing offers."
                )
            else:
                lines.append(f"  Contract ends {end_str} ({days_left} days left).")
        except (ValueError, TypeError):
            lines.append(f"  Contract end date: {end_str}")

    return rt.CommandResult(True, "\n".join(lines))


def skill_set_energy_contract(args, speaker):
    """Set energy contract details (provider, rate, end date)."""
    del speaker
    rt = _rt()
    raw = (args or "").strip()
    if not raw:
        return rt.CommandResult(
            False,
            "Please provide contract details. Example: "
            "'set energy contract Engie 0.28 EUR/kWh ends 2027-03-15'",
        )

    data = _load_energy_contract()

    # Parse provider name — first word(s) before a number or 'ends' / 'tot'.
    parts = raw.split()
    provider_parts: List[str] = []
    rest_parts: List[str] = []
    found_non_provider = False
    for p in parts:
        if found_non_provider:
            rest_parts.append(p)
        elif re.match(r"\d", p):
            found_non_provider = True
            rest_parts.append(p)
        elif p.lower() in ("ends", "tot", "expire", "fin"):
            found_non_provider = True
            rest_parts.append(p)
        else:
            provider_parts.append(p)

    if provider_parts:
        data["provider"] = " ".join(provider_parts)

    rest = " ".join(rest_parts)

    # Parse rate (a decimal number, optionally followed by EUR/kWh).
    rate_match = re.search(r"(\d+[.,]\d+)", rest)
    if rate_match:
        data["rate_kwh"] = float(rate_match.group(1).replace(",", "."))

    # Parse end date (ISO format YYYY-MM-DD).
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", rest)
    if date_match:
        data["contract_end"] = date_match.group(1)

    _save_energy_contract(data)

    parts_msg: List[str] = []
    if data["provider"]:
        parts_msg.append(f"provider: {data['provider']}")
    if data.get("rate_kwh") is not None:
        parts_msg.append(f"rate: {data['rate_kwh']:.2f} EUR/kWh")
    if data.get("contract_end"):
        parts_msg.append(f"ends: {data['contract_end']}")

    return rt.CommandResult(
        True,
        f"Energy contract saved — {', '.join(parts_msg)}.",
    )


def get_energy_contract_reminders(ref_date: Optional[date] = None) -> List[str]:
    """Return reminder strings when contract end is within 30 days.

    Designed for integration with the daily brief / proactive reminders.
    """
    today = ref_date or date.today()
    data = _load_energy_contract()

    end_str = data.get("contract_end", "")
    if not end_str:
        return []

    try:
        end_date = date.fromisoformat(end_str)
    except (ValueError, TypeError):
        return []

    days_left = (end_date - today).days
    if days_left < 0:
        return [
            f"Your energy contract with {data['provider']} has expired. "
            "Renew or switch provider."
        ]
    if days_left <= 30:
        return [
            f"Energy contract with {data['provider']} ends in {days_left} "
            f"day{'s' if days_left != 1 else ''}. Start comparing offers."
        ]
    return []


SKILLS = [
    {
        "name": "belgium",
        "fn": skill_belgium,
        "aliases": [
            "belgian", "belgium info", "belgium admin", "belgium help",
            "gemeente", "commune", "municipality",
            "belgique", "belgie", "belgisch",
            "new in belgium", "just moved", "moving to belgium",
            "tax on web", "taxonweb", "myminfin",
            "vdab", "actiris", "forem",
            "ziekenfonds", "mutualite", "mutuality belgium",
            "sncb", "nmbs", "de lijn",
            "tell me about belgium", "about belgium",
        ],
    },
    {
        "name": "belgiumlink",
        "fn": skill_belgiumlink,
        "aliases": [
            "open belgium website",
            "open tax website", "open train website", "open itsme",
            "official belgium link",
            "open the tax website",
        ],
    },
    {
        "name": "garbage_schedule",
        "fn": skill_garbage_schedule,
        "aliases": [
            "garbage collection", "garbage schedule",
            "when is garbage collection", "when is garbage day",
            # NL
            "vuilnisophaling", "vuilnis", "huisvuil",
            "wanneer is de vuilnisophaling",
            "wanneer is de vuilnis", "wanneer vuilnisophaling",
            # FR
            "collecte poubelles", "ramassage poubelles",
            "quand est la collecte des poubelles",
            "quand est le ramassage",
            # Specific waste types
            "when is PMD", "wanneer PMD", "quand PMD",
            "when is restafval", "wanneer restafval",
            "when is GFT", "wanneer GFT",
            "when is papier", "wanneer papier",
            "when is grofvuil", "wanneer grofvuil",
        ],
    },
    {
        "name": "set_gemeente",
        "fn": skill_set_gemeente,
        "aliases": [
            "set gemeente", "set municipality", "set commune",
            "i live in", "ik woon in", "j'habite",
            "mijn gemeente is", "my municipality is",
            "ma commune est",
        ],
    },
    {
        "name": "pharmacy_oncall",
        "fn": skill_pharmacy_oncall,
        "aliases": [
            "pharmacy on call", "pharmacy on-call", "pharmacy tonight",
            "which pharmacy is open", "which pharmacy is open tonight",
            "on-call pharmacy", "duty pharmacy",
            "apotheek van wacht", "welke apotheek is open",
            "apotheek vannacht", "wachtapotheek",
            "pharmacie de garde", "quelle pharmacie est ouverte",
            "pharmacie de nuit",
        ],
    },
    {
        "name": "tax_deadlines",
        "fn": skill_tax_deadlines,
        "aliases": [
            "tax deadline", "tax deadlines", "when is my tax deadline",
            "when is tax deadline", "tax calendar",
            "belasting deadline", "belasting deadlines",
            "wanneer is mijn belasting deadline",
            "voorafbetaling", "aanslagbiljet",
            "date limite impôts", "échéance fiscale",
            "deadline fiscale", "quand est ma déclaration",
        ],
    },
    {
        "name": "set_tax_deadline",
        "fn": skill_set_tax_deadline,
        "aliases": [
            "set tax deadline", "set deadline",
            "my car insurance renews", "car insurance renews",
            "autoverzekering vernieuwt", "mijn autoverzekering",
            "set custom deadline", "add deadline",
            "mon assurance auto renouvelle",
        ],
    },
    {
        "name": "school_holidays",
        "fn": skill_school_holidays,
        "aliases": [
            "school holidays", "school holiday",
            "when is the next school holiday",
            "next school holiday", "school break",
            "schoolvakantie", "wanneer is schoolvakantie",
            "volgende schoolvakantie",
            "vacances scolaires", "prochaines vacances scolaires",
            "quand sont les vacances scolaires",
        ],
    },
    {
        "name": "energy_contract",
        "fn": skill_energy_contract,
        "aliases": [
            "energy contract", "energy deal",
            "is my energy deal still good",
            "is my energy contract good",
            "check energy contract", "energy rate",
            "energiecontract", "is mijn energiecontract goed",
            "energietarief",
            "contrat énergie", "contrat energie",
            "mon contrat énergie est-il bon",
            "energy bill", "my energy bill",
        ],
    },
    {
        "name": "set_energy_contract",
        "fn": skill_set_energy_contract,
        "aliases": [
            "set energy contract", "set energy deal",
            "my energy provider is", "my energy rate is",
            "energiecontract instellen", "mijn energieleverancier is",
            "définir contrat énergie",
        ],
    },
]
