"""Family communication hub skills — messages, shopping lists, and chores.

Voice-driven family communication that wraps
:class:`anora_core.care.family_hub.FamilyHub`.

Skills
------
- **leave_message** — "tell mama I'll be late"
- **read_messages** — "read my messages"
- **shopping_list_add** — "add milk to the shopping list"
- **shopping_list_show** — "what's on the shopping list?"
- **shopping_list_clear** — "clear the shopping list"
- **assign_chore** — "remind Lucas to take out the trash every Thursday"
- **chore_done** — "I took out the trash"
- **family_today** — "who has something today?"
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Optional

from anora_core.care.family_hub import FamilyHub

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level FamilyHub (lazy-loaded)
# ---------------------------------------------------------------------------

_hub: Optional[FamilyHub] = None


def set_family_hub(hub: FamilyHub) -> None:
    """Accept a startup-initialized FamilyHub.

    Called from ``anora_core.runtime.startup`` so that family skills
    use a pre-configured instance.
    """
    global _hub
    _hub = hub


def _get_hub() -> FamilyHub:
    """Return the module-level FamilyHub, creating one if needed."""
    global _hub
    if _hub is None:
        logger.info("FamilyHub not startup-initialized — creating default instance")
        _hub = FamilyHub()
    return _hub


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Speaker / user helpers
# ---------------------------------------------------------------------------


def _get_speaker_user(speaker) -> str:
    """Extract user identifier from the speaker object."""
    if speaker is None:
        return "default"
    if hasattr(speaker, "user_id"):
        return speaker.user_id
    if hasattr(speaker, "name"):
        return speaker.name
    return "default"


# ---------------------------------------------------------------------------
# Natural-language parsing helpers
# ---------------------------------------------------------------------------

# Known household member names — extended at runtime from user config
_KNOWN_NAMES = {
    "mama", "papa", "oma", "opa", "lucas", "emma", "noah", "mila",
    "maman", "maman", "grand-mère", "grand-père",
}

# Pattern: "tell <person> <message>"
_TELL_RE = re.compile(
    r"\b(?:tell|say to|zeg (?:tegen|aan)|dis à|vertel)\s+"
    r"(\w+)\s+(.+)",
    re.IGNORECASE,
)

# Pattern: "remind <person> to <chore> every <schedule>"
_ASSIGN_CHORE_RE = re.compile(
    r"\b(?:remind|assign|herinner|rappelle?)\s+"
    r"(\w+)\s+(?:to|om|de|à)\s+"
    r"(.+?)\s+"
    r"(every\s+\w+|daily|dagelijks|tous\s+les\s+jours|"
    r"elke\s+\w+)\s*$",
    re.IGNORECASE,
)

# Pattern: "I <did> <chore>" or "<person> did <chore>"
_CHORE_DONE_RE = re.compile(
    r"\b(?:I|ik|je|j'ai)\s+(?:did|took out|cleaned|finished|done|"
    r"heb|gedaan|fait|sorti|nettoyé)\s+(.+)",
    re.IGNORECASE,
)

# Pattern: "<person> did his/her chore" / "<person> did the <chore>"
_CHORE_DONE_OTHER_RE = re.compile(
    r"\b(\w+)\s+(?:did|heeft|a fait)\s+(?:his|her|the|de|het|zijn|haar|le|la|sa|son)\s+"
    r"(?:chore|taak|corvée|klusje)?\s*(.+)?",
    re.IGNORECASE,
)

# Pattern: "add <item> to the <list> list"
_ADD_TO_LIST_RE = re.compile(
    r"\b(?:add|put|voeg|ajoute[rz]?|zet)\s+"
    r"(.+?)\s+"
    r"(?:to|on|op|aan|à|sur)\s+"
    r"(?:the\s+|de\s+|het\s+|la\s+|le\s+)?"
    r"(shopping|todo|groceries|boodschappen|boodschappenlijst|"
    r"courses|lijst)\s*(?:list|lijst|liste)?",
    re.IGNORECASE,
)

# List name normalization
_LIST_NAME_MAP = {
    "shopping": "shopping",
    "boodschappen": "shopping",
    "boodschappenlijst": "shopping",
    "courses": "shopping",
    "groceries": "groceries",
    "todo": "todo",
    "lijst": "shopping",  # default if just "lijst"
    "list": "shopping",
}


def _normalize_list_name(raw: str) -> str:
    """Normalize a list name to one of the built-in names."""
    return _LIST_NAME_MAP.get(raw.lower().strip(), raw.lower().strip())


# ---------------------------------------------------------------------------
# Skill functions — Messages (C4.4)
# ---------------------------------------------------------------------------


def skill_leave_message(args: str, speaker) -> object:
    """Leave a message for a family member.

    Examples::

        "tell mama I'll be late"
        "zeg tegen papa dat ik later kom"
        "dis à maman que je serai en retard"
    """
    rt = _rt()
    hub = _get_hub()
    from_user = _get_speaker_user(speaker)

    m = _TELL_RE.search(args)
    if not m:
        # Fallback: try to split on first word as recipient
        parts = args.strip().split(None, 1)
        if len(parts) >= 2:
            to_user = parts[0]
            text = parts[1]
        else:
            return rt.CommandResult(
                False,
                "I couldn't understand who to send the message to. "
                "Try: 'tell mama I'll be late'.",
            )
    else:
        to_user = m.group(1)
        text = m.group(2)

    hub.leave_message(from_user, to_user, text, datetime.now())

    return rt.CommandResult(
        True,
        f"Message for {to_user} saved: \"{text}\"",
    )


def skill_read_messages(args: str, speaker) -> object:
    """Read unread messages for the current user.

    Examples::

        "read my messages"
        "lees mijn berichten"
        "lis mes messages"
    """
    rt = _rt()
    hub = _get_hub()
    user = _get_speaker_user(speaker)

    messages = hub.get_messages(user)
    if not messages:
        return rt.CommandResult(True, "You have no new messages.")

    lines = []
    for msg in messages:
        lines.append(
            f"From {msg['from_user']}: \"{msg['text']}\" "
            f"({msg['timestamp'][:16]})"
        )
        hub.mark_read(msg["id"])

    count = len(messages)
    plural = "s" if count != 1 else ""
    header = f"You have {count} message{plural}:\n"
    return rt.CommandResult(True, header + "\n".join(lines))


# ---------------------------------------------------------------------------
# Skill functions — Shopping List (C4.4)
# ---------------------------------------------------------------------------


def skill_shopping_list_add(args: str, speaker) -> object:
    """Add an item to the shopping list.

    Examples::

        "add milk to the shopping list"
        "voeg melk toe aan de boodschappenlijst"
        "ajouter du lait à la liste de courses"
    """
    rt = _rt()
    hub = _get_hub()
    user = _get_speaker_user(speaker)

    m = _ADD_TO_LIST_RE.search(args)
    if m:
        item = m.group(1).strip()
        list_raw = m.group(2).strip()
        list_name = _normalize_list_name(list_raw)
    else:
        # Fallback: treat entire args as item, default to shopping
        item = args.strip()
        list_name = "shopping"
        # Try to strip common prefixes
        for prefix in ("add ", "put ", "voeg ", "ajoute ", "zet "):
            if item.lower().startswith(prefix):
                item = item[len(prefix):].strip()
                break
        # Strip trailing "to the shopping list" etc.
        item = re.sub(
            r"\s+(?:to|on|op|aan|à|sur)\s+(?:the\s+|de\s+|het\s+|la\s+|le\s+)?"
            r"(?:shopping|todo|groceries|boodschappen|courses)\s*"
            r"(?:list|lijst|liste)?$",
            "",
            item,
            flags=re.IGNORECASE,
        ).strip()

    if not item:
        return rt.CommandResult(
            False,
            "What would you like to add to the list?",
        )

    hub.add_to_list(list_name, item, user)
    return rt.CommandResult(
        True,
        f"Added \"{item}\" to the {list_name} list.",
    )


def skill_shopping_list_show(args: str, speaker) -> object:
    """Show the shopping list.

    Examples::

        "what's on the shopping list?"
        "show the shopping list"
        "toon de boodschappenlijst"
    """
    rt = _rt()
    hub = _get_hub()

    # Determine which list
    list_name = "shopping"
    for name in ("groceries", "todo"):
        if name in args.lower():
            list_name = name
            break

    items = hub.get_list(list_name)
    if not items:
        return rt.CommandResult(True, f"The {list_name} list is empty.")

    lines = []
    for entry in items:
        lines.append(f"  • {entry['item']} (added by {entry['added_by']})")

    header = f"{list_name.capitalize()} list ({len(items)} items):\n"
    return rt.CommandResult(True, header + "\n".join(lines))


def skill_shopping_list_clear(args: str, speaker) -> object:
    """Clear the shopping list.

    Examples::

        "clear the shopping list"
        "leeg de boodschappenlijst"
        "vider la liste de courses"
    """
    rt = _rt()
    hub = _get_hub()

    # Determine which list
    list_name = "shopping"
    for name in ("groceries", "todo"):
        if name in args.lower():
            list_name = name
            break

    hub.clear_list(list_name)
    return rt.CommandResult(True, f"The {list_name} list has been cleared.")


# ---------------------------------------------------------------------------
# Skill functions — Chores (C4.4b)
# ---------------------------------------------------------------------------


def skill_assign_chore(args: str, speaker) -> object:
    """Assign a chore to a family member.

    Examples::

        "remind Lucas to take out the trash every Thursday"
        "herinner Lucas eraan om het vuilnis buiten te zetten elke donderdag"
        "rappelle Lucas de sortir les poubelles tous les jeudis"
    """
    rt = _rt()
    hub = _get_hub()
    assigned_by = _get_speaker_user(speaker)

    m = _ASSIGN_CHORE_RE.search(args)
    if m:
        person = m.group(1)
        chore_name = m.group(2).strip()
        schedule_str = m.group(3).strip()
    else:
        # Fallback: try simpler parsing
        # "remind <person> to <chore> <schedule>"
        parts = args.strip().split()
        if len(parts) < 3:
            return rt.CommandResult(
                False,
                "I couldn't understand the chore assignment. "
                "Try: 'remind Lucas to take out the trash every Thursday'.",
            )
        # Find person (first capitalized word or known name)
        person = None
        chore_parts = []
        schedule_str = ""

        for i, word in enumerate(parts):
            if person is None and (
                word.lower() in _KNOWN_NAMES or word[0].isupper()
            ):
                person = word
                continue
            # Check if this starts a schedule phrase
            if word.lower() in ("every", "daily", "elke", "dagelijks", "tous"):
                schedule_str = " ".join(parts[i:])
                break
            # Skip filler words
            if word.lower() in (
                "to", "om", "de", "à", "remind", "assign",
                "herinner", "rappelle", "eraan",
            ):
                continue
            chore_parts.append(word)

        if not person:
            person = assigned_by
        chore_name = " ".join(chore_parts).strip()
        if not schedule_str:
            schedule_str = "daily"

    if not chore_name:
        return rt.CommandResult(
            False,
            "What chore should I assign? "
            "Try: 'remind Lucas to take out the trash every Thursday'.",
        )

    hub.assign_chore(chore_name, person, schedule_str, assigned_by)

    return rt.CommandResult(
        True,
        f"Chore '{chore_name}' assigned to {person} ({schedule_str}).",
    )


def skill_chore_done(args: str, speaker) -> object:
    """Mark a chore as completed.

    Examples::

        "I took out the trash"
        "Lucas did his chore"
        "ik heb het vuilnis buiten gezet"
    """
    rt = _rt()
    hub = _get_hub()
    user = _get_speaker_user(speaker)
    now = datetime.now()

    # Try "I did <chore>" pattern
    m = _CHORE_DONE_RE.search(args)
    if m:
        chore_desc = m.group(1).strip()
        # Try to match against assigned chores
        chores = hub.get_chores(user)
        matched = _match_chore(chore_desc, chores)
        if matched:
            hub.complete_chore(matched["chore_name"], user, now)
            return rt.CommandResult(
                True,
                f"Marked '{matched['chore_name']}' as done. Good job!",
            )
        # No exact match — use the description as chore name
        hub.complete_chore(chore_desc.lower(), user, now)
        return rt.CommandResult(
            True,
            f"Marked '{chore_desc}' as done. Good job!",
        )

    # Try "<person> did <chore>" pattern
    m = _CHORE_DONE_OTHER_RE.search(args)
    if m:
        person = m.group(1).strip()
        chore_desc = (m.group(2) or "").strip()
        if chore_desc:
            hub.complete_chore(chore_desc.lower(), person, now)
        else:
            # Mark all pending chores for that person
            pending = hub.get_pending_chores(person, now)
            if pending:
                for p in pending:
                    hub.complete_chore(p["chore_name"], person, now)
                chore_desc = ", ".join(p["chore_name"] for p in pending)
            else:
                return rt.CommandResult(
                    True,
                    f"No pending chores found for {person} today.",
                )
        return rt.CommandResult(
            True,
            f"Marked '{chore_desc}' as done for {person}.",
        )

    # Fallback: mark all pending chores for the speaker
    pending = hub.get_pending_chores(user, now)
    if pending:
        for p in pending:
            hub.complete_chore(p["chore_name"], user, now)
        names = ", ".join(p["chore_name"] for p in pending)
        return rt.CommandResult(True, f"Marked as done: {names}. Good job!")

    return rt.CommandResult(
        True,
        "No pending chores found for today. You're all caught up!",
    )


def _match_chore(
    description: str,
    chores: list,
) -> Optional[dict]:
    """Try to fuzzy-match a chore description against assigned chores."""
    desc_lower = description.lower()
    desc_tokens = set(desc_lower.split())

    best = None
    best_score = 0

    for chore in chores:
        name = chore.get("chore_name", "")
        name_tokens = set(name.split())
        overlap = len(desc_tokens & name_tokens)
        if overlap > best_score:
            best_score = overlap
            best = chore
        # Also check substring match
        if name in desc_lower or desc_lower in name:
            return chore

    if best and best_score >= 1:
        return best
    return None


def skill_family_today(args: str, speaker) -> object:
    """Show what everyone in the household has today.

    Aggregates pending chores, unread messages, and other reminders
    for all household members.

    Examples::

        "who has something today?"
        "family overview"
        "wat staat er vandaag op het programma?"
    """
    rt = _rt()
    hub = _get_hub()
    now = datetime.now()

    lines = []

    # Pending chores for everyone
    all_pending = hub.get_all_pending_today(now)
    if all_pending:
        lines.append("📋 Chores today:")
        for person, chores in sorted(all_pending.items()):
            chore_names = ", ".join(c["chore_name"] for c in chores)
            lines.append(f"  • {person}: {chore_names}")
    else:
        lines.append("📋 No chores due today.")

    # Check for unread messages (for all known users from chore assignments)
    with hub._lock:
        chores_data = hub._load_chores()
    persons = set()
    for a in chores_data.get("assignments", []):
        persons.add(a.get("person", ""))
        persons.add(a.get("assigned_by", ""))
    persons.discard("")

    msg_lines = []
    for person in sorted(persons):
        count = hub.get_unread_count(person)
        if count > 0:
            plural = "s" if count != 1 else ""
            msg_lines.append(f"  • {person}: {count} unread message{plural}")

    if msg_lines:
        lines.append("\n✉️ Messages:")
        lines.extend(msg_lines)

    if not lines or all(
        "No chores" in l or l.startswith("📋") for l in lines
    ):
        return rt.CommandResult(
            True,
            "Nothing scheduled for the family today. Enjoy your day!",
        )

    header = f"Family overview for {now.strftime('%A, %B %d')}:\n"
    return rt.CommandResult(True, header + "\n".join(lines))


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover_skills() picks this up automatically.
# ---------------------------------------------------------------------------

SKILLS = [
    # ── C4.4: Message skills ──
    {
        "name": "leave_message",
        "fn": skill_leave_message,
        "aliases": [
            # English
            "tell mama", "tell papa", "leave a message",
            "leave message", "send message", "message for",
            # Dutch
            "zeg tegen mama", "zeg tegen papa",
            "laat een bericht achter", "bericht voor",
            "stuur bericht",
            # French
            "dis à maman", "dis à papa",
            "laisser un message", "message pour",
            "envoyer message",
        ],
    },
    {
        "name": "read_messages",
        "fn": skill_read_messages,
        "aliases": [
            # English
            "read my messages", "read messages",
            "check messages", "any messages",
            "do I have messages",
            # Dutch
            "lees mijn berichten", "lees berichten",
            "berichten lezen", "heb ik berichten",
            "zijn er berichten",
            # French
            "lire mes messages", "lire messages",
            "lis mes messages", "lis messages",
            "vérifier messages", "ai-je des messages",
            "est-ce que j'ai des messages",
        ],
    },
    # ── C4.4: Shopping list skills ──
    {
        "name": "shopping_list_add",
        "fn": skill_shopping_list_add,
        "aliases": [
            # English
            "add to shopping list", "add to the shopping list",
            "put on shopping list", "shopping list add",
            # Dutch
            "voeg toe aan boodschappenlijst",
            "zet op de boodschappenlijst",
            "boodschappenlijst toevoegen",
            # French
            "ajouter à la liste de courses",
            "mettre sur la liste de courses",
            "liste de courses ajouter",
        ],
    },
    {
        "name": "shopping_list_show",
        "fn": skill_shopping_list_show,
        "aliases": [
            # English
            "what's on the shopping list", "show shopping list",
            "shopping list", "read shopping list",
            "help with shopping list", "help me with shopping list",
            # Dutch
            "wat staat er op de boodschappenlijst",
            "toon boodschappenlijst", "boodschappenlijst",
            "lees boodschappenlijst",
            # French
            "qu'est-ce qu'il y a sur la liste de courses",
            "afficher liste de courses", "liste de courses",
            "lire liste de courses",
        ],
    },
    {
        "name": "shopping_list_clear",
        "fn": skill_shopping_list_clear,
        "aliases": [
            # English
            "clear the shopping list", "clear shopping list",
            "empty shopping list", "delete shopping list",
            # Dutch
            "leeg de boodschappenlijst", "boodschappenlijst legen",
            "wis boodschappenlijst",
            # French
            "vider la liste de courses", "effacer liste de courses",
            "supprimer liste de courses",
        ],
    },
    # ── C4.4b: Chore skills ──
    {
        "name": "assign_chore",
        "fn": skill_assign_chore,
        "aliases": [
            # English
            "assign chore", "remind to do chore",
            "set chore", "new chore",
            # Dutch
            "klusje toewijzen", "herinner aan klusje",
            "nieuw klusje", "taak toewijzen",
            # French
            "assigner corvée", "rappeler corvée",
            "nouvelle corvée", "assigner tâche",
        ],
    },
    {
        "name": "chore_done",
        "fn": skill_chore_done,
        "aliases": [
            # English
            "chore done", "I did my chore",
            "finished chore", "completed chore",
            "took out the trash",
            # Dutch
            "klusje gedaan", "ik heb mijn klusje gedaan",
            "taak gedaan", "klaar met klusje",
            # French
            "corvée faite", "j'ai fait ma corvée",
            "tâche terminée", "corvée terminée",
        ],
    },
    # ── C4.4b: Family overview skill ──
    {
        "name": "family_today",
        "fn": skill_family_today,
        "aliases": [
            # English
            "who has something today", "family overview",
            "family today", "what's happening today",
            "household overview",
            "chores today", "who has chores today",
            # Dutch
            "wie heeft er iets vandaag", "familie overzicht",
            "wat staat er vandaag op het programma",
            "huishouden overzicht",
            # French
            "qui a quelque chose aujourd'hui",
            "aperçu famille", "famille aujourd'hui",
            "qu'est-ce qui se passe aujourd'hui",
        ],
    },
]
