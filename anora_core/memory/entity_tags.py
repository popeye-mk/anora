"""
Entity Tagging for Memory Facts
================================

Extracts entity tags (person, place, organization, work, etc.) from memory
keys and values, and persists them in a separate tag index alongside the
main memory store.

Tag index format (memory_tags.json):
    {
        "boss_name": ["person", "work"],
        "city": ["place"],
        "employer": ["organization", "work"]
    }

Public API:
    extract_tags(key, value)         -> list[str]
    save_tags(key, tags)             -> None
    get_tags(key)                    -> list[str]
    find_by_tag(tag)                 -> list[str]   (keys that have this tag)
    all_tags()                       -> dict[str, list[str]]
"""

import os
import re
from typing import Any, Dict, List

try:
    from anora_core.utils import load_json, save_json, data_path
except ImportError:
    load_json = None
    save_json = None
    data_path = None

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TAGS_FILE = "data/memory/memory_tags.json"

# Key-family → tags mapping.  If a memory key contains or equals one of
# these stems, the corresponding tags are applied automatically.
_KEY_TAG_RULES: List[tuple] = [
    # Person
    (re.compile(r"(?:^|_)(?:name|firstname|lastname|boss|partner|girlfriend|boyfriend|spouse|sibling|parent|mother|father|child)(?:_|$)", re.I),
     ["person"]),
    # Place
    (re.compile(r"(?:^|_)(?:city|town|country|location|region|municipality|gemeente|commune|address|street)(?:_|$)", re.I),
     ["place"]),
    # Organization
    (re.compile(r"(?:^|_)(?:employer|company|school|university|college|mutuality|mutuelle|ziekenfonds|organization|organisation)(?:_|$)", re.I),
     ["organization"]),
    # Work
    (re.compile(r"(?:^|_)(?:job|employer|company|boss|role|position|profession|work|career)(?:_|$)", re.I),
     ["work"]),
    # Education
    (re.compile(r"(?:^|_)(?:school|university|college|major|degree|field_of_study|student)(?:_|$)", re.I),
     ["education"]),
    # Interest / hobby
    (re.compile(r"(?:^|_)(?:hobby|hobbies|interest|interests|preference|favourite|favorite|dislike)(?:_|$)", re.I),
     ["interest"]),
    # Pet
    (re.compile(r"(?:^|_)(?:pet|dog|cat)(?:_|$)", re.I),
     ["pet"]),
    # Date
    (re.compile(r"(?:^|_)(?:birthday|anniversary|birth_year)(?:_|$)", re.I),
     ["date"]),
    # Contact
    (re.compile(r"(?:^|_)(?:email|phone|mobile|cell|github|twitter|instagram|linkedin)(?:_|$)", re.I),
     ["contact"]),
    # Language
    (re.compile(r"(?:^|_)(?:language|languages|native_language|programming_languages)(?:_|$)", re.I),
     ["language"]),
    # Vehicle / possession
    (re.compile(r"(?:^|_)(?:car|bike|vehicle|possession)(?:_|$)", re.I),
     ["possession"]),
    # Belgian-specific
    (re.compile(r"(?:^|_)(?:national_register|rijksregisternummer|mutuality|mutuelle|ziekenfonds|gemeente|municipality|commune|region)(?:_|$)", re.I),
     ["belgium"]),
    # Family
    (re.compile(r"(?:^|_)(?:family|sibling|siblings|parent|mother|father|child|children|relationship|partner|girlfriend|boyfriend|spouse)(?:_|$)", re.I),
     ["family"]),
    # Nationality
    (re.compile(r"(?:^|_)(?:nationality|citizen)(?:_|$)", re.I),
     ["nationality"]),
]

# Well-known Belgian cities for value-based place detection.
_BELGIAN_CITIES = frozenset({
    "brussels", "bruxelles", "brussel", "antwerp", "antwerpen", "anvers",
    "ghent", "gent", "gand", "bruges", "brugge", "liege", "liège", "luik",
    "namur", "namen", "charleroi", "leuven", "louvain", "mechelen", "malines",
    "hasselt", "mons", "bergen", "kortrijk", "courtrai", "aalst", "alost",
    "sint-niklaas", "tournai", "doornik", "genk", "ostend", "oostende",
    "roeselare", "waregem", "knokke", "spa", "dinant", "arlon", "aarlen",
    "waterloo", "nivelles", "nijvel", "halle", "vilvoorde",
})

# Belgian regions
_BELGIAN_REGIONS = frozenset({
    "flanders", "vlaanderen", "wallonia", "wallonie", "wallonië",
    "brussels", "bruxelles", "brussel",
})

# Pattern for values that look like person names (1-3 capitalized words).
_PERSON_NAME_RE = re.compile(
    r"^[A-Z][a-zà-ÿ]+(?:\s+[A-Z][a-zà-ÿ]+){0,2}$"
)


# ---------------------------------------------------------------------------
# Entity extraction
# ---------------------------------------------------------------------------

def extract_tags(key: str, value: Any) -> List[str]:
    """Extract entity tags from a memory key-value pair.

    Returns a deduplicated, sorted list of tag strings.
    """
    tags: set = set()
    key_lower = key.lower()
    val_str = str(value).strip() if value is not None else ""
    val_lower = val_str.lower()

    # --- Key-based rules ---
    for pattern, tag_list in _KEY_TAG_RULES:
        if pattern.search(key_lower):
            tags.update(tag_list)

    # --- Value-based heuristics ---

    # Detect person names in value (capitalized 1-3 words, no digits).
    # Exclude boolean-like values and location keys.
    _BOOL_LIKE = {"true", "false", "yes", "no", "on", "off"}
    if (
        _PERSON_NAME_RE.match(val_str)
        and val_lower not in _BOOL_LIKE
        and key_lower not in (
            "city", "town", "country", "location", "region",
            "municipality", "gemeente", "commune",
        )
    ):
        tags.add("person")

    # Detect Belgian cities in value text.
    val_tokens = set(re.findall(r"[a-zà-ÿ\-]+", val_lower))
    if val_tokens & _BELGIAN_CITIES:
        tags.add("place")
        tags.add("belgium")

    # Detect Belgian regions in value text.
    if val_tokens & _BELGIAN_REGIONS:
        tags.add("place")
        tags.add("belgium")

    return sorted(tags)


# ---------------------------------------------------------------------------
# Tag index persistence
# ---------------------------------------------------------------------------

def _tags_path() -> str:
    """Resolve the absolute path to the tags index file."""
    if data_path is not None:
        return data_path(TAGS_FILE)
    return TAGS_FILE


def _load_tag_index() -> Dict[str, List[str]]:
    if load_json is not None:
        return load_json(_tags_path(), {})
    # Fallback for early import / testing.
    path = _tags_path()
    if os.path.exists(path):
        import json
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    return {}


def _save_tag_index(index: Dict[str, List[str]]) -> None:
    if save_json is not None:
        save_json(_tags_path(), index)
        return
    # Fallback.
    import json
    path = _tags_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def save_tags(key: str, tags: List[str]) -> None:
    """Persist tags for a memory key in the tag index."""
    if not tags:
        return
    index = _load_tag_index()
    index[key] = sorted(set(tags))
    _save_tag_index(index)


def get_tags(key: str) -> List[str]:
    """Return the tags stored for a given memory key (empty list if none)."""
    return _load_tag_index().get(key, [])


def remove_tags(key: str) -> None:
    """Remove all tags for a memory key."""
    index = _load_tag_index()
    if key in index:
        del index[key]
        _save_tag_index(index)


def find_by_tag(tag: str) -> List[str]:
    """Return all memory keys that have the given tag."""
    tag_lower = tag.lower()
    index = _load_tag_index()
    return sorted(k for k, tags in index.items() if tag_lower in [t.lower() for t in tags])


def all_tags() -> Dict[str, List[str]]:
    """Return the full tag index."""
    return _load_tag_index()


def memory_related(key: str) -> Dict[str, Any]:
    """Find memories that share tags with the given key.

    Returns a dict of ``{related_key: value}`` for every other memory key
    that has at least one tag in common with *key*.  The queried key itself
    is excluded from the result.

    Example::

        >>> memory_related("boss_name")
        {"employer": "Acme Corp", "job_title": "Engineer"}
    """
    my_tags = get_tags(key)
    if not my_tags:
        return {}

    index = _load_tag_index()
    my_tags_set = {t.lower() for t in my_tags}
    related_keys: List[str] = sorted(
        k
        for k, tags in index.items()
        if k != key and my_tags_set & {t.lower() for t in tags}
    )

    if not related_keys:
        return {}

    # Lazy import to avoid circular dependency (store → entity_tags → store).
    from anora_core.memory.store import memory_all
    mem = memory_all()
    return {k: mem[k] for k in related_keys if k in mem}


def tag_memory_fact(key: str, value: Any) -> List[str]:
    """Extract tags for a key-value pair and persist them.

    This is the main entry point called from memory_set / learning.
    Returns the extracted tags.
    """
    tags = extract_tags(key, value)
    if tags:
        save_tags(key, tags)
    return tags


# ---------------------------------------------------------------------------
# Episodic ↔ Semantic cross-referencing  (E4)
# ---------------------------------------------------------------------------

EPISODIC_LINKS_FILE = "data/memory/episodic_links.json"


def _links_path() -> str:
    """Resolve the absolute path to the episodic links index."""
    if data_path is not None:
        return data_path(EPISODIC_LINKS_FILE)
    return EPISODIC_LINKS_FILE


def _load_link_index() -> Dict[str, List[str]]:
    """Load the reverse index: semantic key → list of episode IDs."""
    if load_json is not None:
        data = load_json(_links_path(), {})
    else:
        path = _links_path()
        if os.path.exists(path):
            import json
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            data = {}
    return data if isinstance(data, dict) else {}


def _save_link_index(index: Dict[str, List[str]]) -> None:
    if save_json is not None:
        save_json(_links_path(), index)
        return
    import json
    path = _links_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2, ensure_ascii=False)


def link_episode_to_semantic(summary: str, episode_tags: List[str] | None = None) -> List[Dict[str, Any]]:
    """Find semantic memory facts mentioned in an episodic summary.

    Scans the summary text against all semantic memory keys and values.
    Returns a list of ``{"key": ..., "value": ..., "tags": [...]}`` dicts
    for each matching semantic fact.

    Matching rules (case-insensitive):
    - A semantic memory *value* (or any word ≥3 chars from it) appears in the summary.
    - A semantic memory *key* (after ``_`` → space normalisation) appears in the summary.
    - An episode tag matches a tag on a semantic fact.
    """
    from anora_core.memory.store import memory_all

    summary_lower = summary.lower()
    summary_tokens = set(re.findall(r"[a-zà-ÿ\-]{3,}", summary_lower))

    mem = memory_all()
    if not mem:
        return []

    tag_index = _load_tag_index()
    ep_tag_set = {t.lower() for t in (episode_tags or [])}

    linked: Dict[str, Dict[str, Any]] = {}  # key → result dict (dedup)

    for key, value in mem.items():
        val_str = str(value).strip() if value is not None else ""
        val_lower = val_str.lower()

        matched = False

        # Rule 1: value substring match (full value ≥ 3 chars)
        if len(val_lower) >= 3 and val_lower in summary_lower:
            matched = True

        # Rule 2: value word-token overlap (each token ≥ 3 chars)
        if not matched and val_lower:
            val_tokens = set(re.findall(r"[a-zà-ÿ\-]{3,}", val_lower))
            # Require at least one non-trivial token to match
            if val_tokens and val_tokens & summary_tokens:
                matched = True

        # Rule 3: key name match (normalise underscores → spaces)
        if not matched:
            key_norm = key.replace("_", " ").lower()
            if len(key_norm) >= 3 and key_norm in summary_lower:
                matched = True

        # Rule 4: shared tags between episode tags and this fact's tags
        if not matched and ep_tag_set:
            fact_tags = {t.lower() for t in tag_index.get(key, [])}
            if ep_tag_set & fact_tags:
                matched = True

        if matched:
            linked[key] = {
                "key": key,
                "value": val_str,
                "tags": tag_index.get(key, []),
            }

    return sorted(linked.values(), key=lambda d: d["key"])


def save_episodic_links(episode_id: str, linked_keys: List[str]) -> None:
    """Persist cross-references in the reverse index (semantic key → episode IDs)."""
    if not linked_keys:
        return
    index = _load_link_index()
    for key in linked_keys:
        ids = index.get(key, [])
        if episode_id not in ids:
            ids.append(episode_id)
        index[key] = ids
    _save_link_index(index)


def get_episodic_links(episode_id: str) -> List[str]:
    """Return semantic memory keys linked to a given episode ID."""
    index = _load_link_index()
    result: List[str] = []
    for key, ids in index.items():
        if episode_id in ids:
            result.append(key)
    return sorted(result)


def episodic_linked_to(memory_key: str) -> List[str]:
    """Return episode IDs that reference a given semantic memory key."""
    return _load_link_index().get(memory_key, [])
