"""Memory and learning skills: remember, learn, autolearn, correct, recall,
forget, memory, exportmemory, learned, whois, clearmemory, knowabout,
memory_rollback, memory_history."""

import re

from anora_core.memory import (
    clear_memory_store,
    episodic_all,
    episodic_recent,
    export_memory_text,
    find_by_tag,
    memory_all,
    memory_forget,
    memory_get,
    memory_query_all_stores,
    memory_semantic_search,
    memory_set,
    procedural_all,
    procedural_set,
    read_diff_log,
)
from anora_core.memory.entity_tags import all_tags
from anora_core.memory.learning import (
    add_pending_fact,
    clear_pending_facts,
    list_pending,
)
from anora_core.knowledge import best_belgium_topic_match, get_belgium_kb_content
from anora_core.workflow.approval import require_approval
from anora_core.utils import data_path, save_json
from anora_core.security import audit


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_remember(args, speaker):
    del speaker
    rt = _rt()
    payload = (args or "").strip()

    # Try natural-language parsing first: "remember my birthday is march 5"
    teach_result = _parse_teach_input(payload)
    if teach_result is not None:
        key, value = teach_result
        return _store_teach_fact(rt, key, value)

    if "=" not in payload:
        return rt.CommandResult(False, "Use: remember key=value  or  remember that <key> is <value>")
    key, value = payload.split("=", 1)
    key = key.strip()
    value = value.strip()
    if not key or not value:
        return rt.CommandResult(False, "Key and value must not be empty.")
    return _store_teach_fact(rt, key, value)


def skill_learn(args, speaker):
    """Explicit teach: 'learn name=Alice', 'learn favourite colour=blue',
    or natural language: 'learn that the capital of Belgium is Brussels'."""
    del speaker
    rt = _rt()
    payload = (args or "").strip()
    workflow_match = re.match(r"^workflow\s*:\s*([^=]+)=(.+)$", payload, flags=re.I)
    if workflow_match:
        name = workflow_match.group(1).strip()
        raw_steps = workflow_match.group(2).strip()
        steps = [step.strip() for step in re.split(r"\s*(?:->|\||;)\s*", raw_steps) if step.strip()]
        if not name or not steps:
            return rt.CommandResult(False, "Use: learn workflow: name=step 1 -> step 2 -> step 3")
        procedure = procedural_set(
            name,
            description=f"Learned workflow for {name}",
            steps=steps,
            source="explicit",
            triggered_by="skill_learn",
        )
        return rt.CommandResult(True, f"Saved workflow '{procedure['name']}' with {len(procedure['steps'])} steps.")

    # --- Natural-language "teach me" parsing (3C.3) -----------------------
    # Try structured natural language before falling back to key=value.
    teach_result = _parse_teach_input(payload)
    if teach_result is not None:
        key, value = teach_result
        return _store_teach_fact(rt, key, value)

    if "=" not in payload:
        return rt.CommandResult(False, "Use: learn key=value  or  learn that <key> is <value>")
    key, value = payload.split("=", 1)
    key = key.strip().lower().replace(" ", "_")
    value = value.strip()
    if not key or not value:
        return rt.CommandResult(False, "Key and value must not be empty.")
    return _store_teach_fact(rt, key, value)


# -- Teach-me helpers (3C.3) -----------------------------------------------

# Patterns: "that X is Y", "X is Y", "dat X is Y", "que X est Y", etc.
_TEACH_PATTERNS = [
    # EN: "that the capital of Belgium is Brussels"
    re.compile(r"^that\s+(?:the\s+)?(.+?)\s+is\s+(.+)$", re.I),
    # EN: "the capital of Belgium is Brussels" (no leading "that")
    re.compile(r"^(?:the\s+)?(.+?)\s+is\s+(.+)$", re.I),
    # NL: "dat de hoofdstad van België Brussel is"
    re.compile(r"^dat\s+(?:de\s+|het\s+)?(.+?)\s+is\s+(.+)$", re.I),
    # NL: "dat X Y is" (verb-final — greedy key, last-word value)
    re.compile(r"^dat\s+(?:de\s+|het\s+)?(.+)\s+(\S+)\s+is$", re.I),
    # FR: "que la capitale de la Belgique est Bruxelles"
    re.compile(r"^que?\s+(?:la\s+|le\s+|l['\u2019])?(.+?)\s+est\s+(.+)$", re.I),
]


def _parse_teach_input(text: str):
    """Try to extract (key, value) from natural-language teaching input.

    Returns ``(key, value)`` on success, ``None`` if no pattern matched.
    Only fires when the text does NOT contain ``=`` (to avoid hijacking
    the existing key=value path) and looks like a natural teach phrase.
    """
    if not text or "=" in text:
        return None

    for pattern in _TEACH_PATTERNS:
        m = pattern.match(text)
        if m:
            raw_key = m.group(1).strip()
            raw_value = m.group(2).strip().rstrip(".!?")
            if not raw_key or not raw_value:
                continue
            # Guard: reject matches where the "key" is too short / generic.
            if len(raw_key) < 2:
                continue
            key = raw_key.lower().replace(" ", "_")
            return key, raw_value

    return None


def _store_teach_fact(rt, key: str, value: str):
    """Persist a taught fact directly (skip approval for explicit teaching)."""
    key = key.strip().lower().replace(" ", "_")
    value = value.strip()
    if not key or not value:
        return rt.CommandResult(False, "Key and value must not be empty.")

    # --- Write protection check (Step 3.3) ---
    try:
        from anora_core.memory.write_protection import (
            check_overwrite_conflict,
            get_confirmation_prompt,
        )
        memory = memory_all()
        conflict = check_overwrite_conflict(key, value, memory, rt.CFG)
        if conflict is not None:
            lang = rt.CFG.get("response_language", "english")
            lang_code = "nl" if "dutch" in lang or "nl" in lang else (
                "fr" if "french" in lang or "fr" in lang else "en"
            )
            prompt = get_confirmation_prompt(conflict, lang_code)
            return rt.CommandResult(
                False,
                f"{prompt}\nUse: correct {key}={value}",
            )
    except Exception:
        pass  # write protection must never block memory writes

    # Explicit teaching uses confidence=1.0 so it auto-approves.
    status = add_pending_fact(key, value, source="explicit", confidence=1.0)
    if status == "approved":
        display_key = key.replace("_", " ")
        return rt.CommandResult(True, f"Memory saved: {display_key} = {value}")
    if status == "already_saved":
        display_key = key.replace("_", " ")
        return rt.CommandResult(True, f"I already had that saved: {display_key} = {value}")
    if status == "conflict_with_memory":
        current = memory_get(key)
        return rt.CommandResult(
            False,
            f"I already know {key} as '{current}'. Use: correct {key}={value}",
        )
    return rt.CommandResult(True, "Noted. Say 'pending' to approve, or 'approve <id>'.")


def skill_autolearn(args, speaker):
    del speaker
    rt = _rt()
    command = (args or "").strip().lower()
    enabled = bool(rt.CFG.get("learn_auto_approve_enabled", False))

    if command in ("", "status", "show"):
        state = "on" if enabled else "off"
        return rt.CommandResult(
            True,
            "Auto-learning approval is "
            + state
            + ". Say 'autolearn on' to save new learnable facts directly, or 'autolearn off' to require approval again.",
        )

    if command in ("on", "enable", "enabled", "yes", "true"):
        ok, message = rt.save_config_to_file({"learn_auto_approve_enabled": True})
        if not ok:
            return rt.CommandResult(False, message)
        return rt.CommandResult(
            True,
            "Auto-learning approval is on. New learnable facts save directly to memory. "
            "Conflicts with existing memory are still not overwritten automatically. "
            "Say 'autolearn off' to require approval again.",
        )

    if command in ("off", "disable", "disabled", "no", "false"):
        ok, message = rt.save_config_to_file({"learn_auto_approve_enabled": False})
        if not ok:
            return rt.CommandResult(False, message)
        return rt.CommandResult(
            True,
            "Auto-learning approval is off. New learnable facts will go to pending review again. "
            "Say 'autolearn on' to enable direct saving.",
        )

    return rt.CommandResult(False, "Use: autolearn on, autolearn off, or autolearn status")


def skill_correct(args, speaker):
    """Correct a stored memory entry: 'correct name=Bob'"""
    del speaker
    rt = _rt()
    payload = (args or "").strip()
    if "=" not in payload:
        return rt.CommandResult(False, "Use: correct key=new_value")
    key, value = payload.split("=", 1)
    key = key.strip().lower().replace(" ", "_")
    value = value.strip()
    if not key or not value:
        return rt.CommandResult(False, "Key and value must not be empty.")
    old = memory_get(key)
    memory_set(key, value, triggered_by="memory_corrected", user_confirmed=True)
    audit({"type": "memory_corrected", "key": key, "old": old, "new": value})
    return rt.CommandResult(True, f"Updated {key}: '{old}' \u2192 '{value}'")


def skill_recall(args, speaker):
    del speaker
    rt = _rt()
    key = (args or "").strip()
    if not key:
        return rt.CommandResult(False, "Use: recall <key>")

    normalized_key = key.lower().replace(" ", "_")

    # 1. Exact key lookup
    value = memory_get(normalized_key)
    if value is None and normalized_key != key:
        value = memory_get(key)
    if value is not None:
        return rt.CommandResult(True, f"{normalized_key} = {value}")

    # 1b. Multilingual canonical-key probe. Memory keys are typically stored
    # in English ("doctor", "city", "favorite_food"), but questions arrive in
    # NL/FR ("Wie is mijn huisarts?", "Waar woon ik?"). Short key-value pairs
    # embed poorly across languages, so semantic search often returns the
    # wrong personal fact — probe the canonical English keys directly first.
    _KEY_SYNONYMS = {
        # doctor
        "huisarts": "doctor", "dokter": "doctor",
        "medecin": "doctor", "docteur": "doctor",
        # home / city
        "woon": "city", "wonen": "city", "habite": "city",
        # work
        "werk": "work", "werkgever": "work", "travaille": "work",
        # favorite food
        "lievelingseten": "favorite_food", "plat": "favorite_food",
        # favorite color
        "lievelingskleur": "favorite_color", "couleur": "favorite_color",
        # spouse
        "echtgenote": "wife_name", "epouse": "wife_name",
    }
    _q_tokens = set(
        t for t in key.lower().replace("?", " ").replace("'", " ").split()
    )
    for _tok in _q_tokens:
        _canon = _KEY_SYNONYMS.get(_tok)
        if not _canon:
            continue
        _val = memory_get(_canon)
        if _val is not None:
            return rt.CommandResult(True, f"{_canon} = {_val}")

    # 2. Search across semantic, episodic, and procedural stores.
    multi = memory_query_all_stores(key, top_k=int(rt.CFG.get("semantic_memory_top_k", 3)))
    semantic_hits = multi.get("semantic") or []
    if semantic_hits:
        best = semantic_hits[0]
        display_key = best["key"]
        # Strip internal prefixes for cleaner display.
        for _pfx in ("eval_seed:", "kb:", "seed:"):
            if display_key.startswith(_pfx):
                display_key = display_key[len(_pfx):]
                break
        return rt.CommandResult(
            True,
            rt.localized_text("recall_semantic_result", mem_key=display_key, mem_value=best["value"]),
        )

    episodic_hits = multi.get("episodic") or []
    if episodic_hits:
        best = episodic_hits[0]
        return rt.CommandResult(True, f"From episodic memory: {best.get('summary', '')}")

    procedural_hits = multi.get("procedural") or []
    if procedural_hits:
        best = procedural_hits[0]
        steps = best.get("steps") or []
        body = [f"Procedure: {best.get('name', '')}"]
        if best.get("description"):
            body.append(best["description"])
        for idx, step in enumerate(steps[:8], start=1):
            body.append(f"{idx}. {step}")
        return rt.CommandResult(True, "\n".join(body))

    # 3. Internet fallback
    if rt.CFG.get("internet_fallback_enabled", True):
        answer = rt.online_quick_answer(key)
        if answer:
            return rt.CommandResult(True, rt.localized_text("recall_online_answer", answer=answer))

    return rt.CommandResult(True, rt.localized_text("recall_not_found", query=key))


def skill_forget(args, speaker):
    del speaker
    rt = _rt()
    key = (args or "").strip()
    if not key:
        return rt.CommandResult(False, rt.localized_text("forget_usage"))
    ok, message = memory_forget(key)
    return rt.CommandResult(ok, message)


def skill_memory(args, speaker):
    del speaker
    rt = _rt()
    mode = (args or "").strip().lower()
    semantic = memory_all()
    episodes = episodic_recent(10)
    procedures = procedural_all()

    if mode in ("semantic", "facts", "knowledge"):
        if not semantic:
            return rt.CommandResult(True, rt.localized_text("memory_empty"))
        lines = ["Semantic memory:"]
        for key, value in sorted(semantic.items()):
            lines.append(f"- {key}: {value}")
        return rt.CommandResult(True, "\n".join(lines))

    if mode in ("episodic", "episodes", "history"):
        if not episodes:
            return rt.CommandResult(True, "No episodic memory yet.")
        lines = ["Episodic memory:"]
        for episode in episodes:
            lines.append(f"- [{episode.get('timestamp', '?')}] {episode.get('summary', '')}")
        return rt.CommandResult(True, "\n".join(lines))

    if mode in ("procedural", "procedures", "workflows"):
        if not procedures:
            return rt.CommandResult(True, "No procedural memory yet.")
        lines = ["Procedural memory:"]
        for name, procedure in sorted(procedures.items()):
            lines.append(f"- {name}: {procedure.get('description', '')}")
        return rt.CommandResult(True, "\n".join(lines))

    if not semantic and not episodes and not procedures:
        return rt.CommandResult(True, rt.localized_text("memory_empty"))

    lines = ["Memory overview:"]
    lines.append(f"- Semantic facts: {len(semantic)}")
    lines.append(f"- Episodic entries: {len(episodic_all())}")
    lines.append(f"- Procedural workflows: {len(procedures)}")
    lines.append("Use: memory semantic, memory episodic, or memory procedural")
    return rt.CommandResult(True, "\n".join(lines))


def skill_exportmemory(args, speaker):
    del speaker
    rt = _rt()
    target = (args or "").strip()
    ok, message = export_memory_text(target)
    if ok:
        return rt.CommandResult(True, f"Exported all memories to file. {message}")
    return rt.CommandResult(ok, message)


def skill_learned(args, speaker):
    del args, speaker
    rt = _rt()
    mem = memory_all()
    pending = list_pending()
    lines = [
        "Learning status:",
        f"- approved memory: {len(mem)}",
        f"- pending facts: {len(pending)}",
        f"- auto-approve: {'on' if rt.CFG.get('learn_auto_approve_enabled', False) else 'off'}",
        f"- memory file: {data_path(rt.CFG['memory_file'])}",
        f"- pending file: {data_path(rt.CFG['pending_file'])}",
    ]
    if pending:
        lines.append("Recent pending:")
        for item in pending[-5:]:
            confidence = item.get("confidence")
            confidence_txt = f" conf={float(confidence):.2f}" if confidence is not None else ""
            conflict_txt = " conflict" if item.get("conflict_with_current") else ""
            lines.append(
                f"- id {item.get('id')}: {item.get('key')} = {item.get('value')}{confidence_txt}{conflict_txt}"
            )
    return rt.CommandResult(True, "\n".join(lines))


def skill_whois(args, speaker):
    del args, speaker
    rt = _rt()
    mem = memory_all()
    if not mem:
        return rt.CommandResult(
            True,
            "I don't know much about you yet. Tell me things like 'my name is ...' or 'I live in ...'",
        )
    parts = []
    for key in ("name", "age", "city", "job", "employer", "school", "email", "github", "birthday", "hobbies", "languages"):
        if key in mem:
            parts.append(f"{key.capitalize()}: {mem[key]}")
    for key, val in sorted(mem.items()):
        if key.startswith("favourite_"):
            parts.append(f"{key.replace('_', ' ').capitalize()}: {val}")
    if not parts:
        parts = [f"{k}: {v}" for k, v in sorted(mem.items())]
    return rt.CommandResult(True, "Here's what I know about you:\n" + "\n".join(parts))


def skill_clearmemory(args, speaker):
    rt = _rt()
    # ── RBAC: admin-only (7A.3) ───────────────────────────────────────
    try:
        from anora_core.users.access_guard import check_admin
        if not check_admin():
            return rt.CommandResult(False, "Admin access required to clear memory.")
    except ImportError:
        pass
    # ──────────────────────────────────────────────────────────────────
    confirm = (args or "").strip().lower()
    if confirm not in ("yes", "confirm"):
        return rt.CommandResult(False, "This will wipe all memory. Say: clearmemory yes")
    if not require_approval("clearmemory", "all memory", speaker):
        return rt.CommandResult(False, "Cancelled.")
    clear_memory_store(triggered_by="memory_cleared")
    save_json(rt.CFG.get("memory_episodic_file", "data/memory/memory_episodic.json"), [])
    save_json(rt.CFG.get("memory_procedural_file", "data/memory/memory_procedural.json"), {})
    clear_pending_facts(triggered_by="memory_cleared")
    audit({"type": "memory_cleared"})
    return rt.CommandResult(True, "Memory cleared across semantic, episodic, and procedural stores.")


def skill_memory_rollback(args, speaker):
    """Undo the last memory change by restoring the previous value.

    Reads the last entry from ``memory_diff_log.jsonl`` and restores the
    ``old_fact``, removing the ``new_fact``.  If the old fact was ``None``
    (i.e. the change was a brand-new fact), the key is deleted from memory.

    Triggers:
        EN: "undo last memory change"
        NL: "herstel laatste geheugen"
        FR: "annuler dernier souvenir"
    """
    del args, speaker
    rt = _rt()
    cfg = rt.CFG

    entries = read_diff_log(cfg, limit=1)
    if not entries:
        # No history available — graceful message
        lang = cfg.get("response_language", "english")
        if "dutch" in lang or "nl" in lang:
            return rt.CommandResult(False, "Er zijn geen geheugenwijzigingen om ongedaan te maken.")
        elif "french" in lang or "fr" in lang:
            return rt.CommandResult(False, "Il n'y a aucune modification de mémoire à annuler.")
        return rt.CommandResult(False, "There are no memory changes to undo.")

    # The last entry in the log
    last = entries[-1]
    key = last.get("key", "")
    old_fact = last.get("old_fact")  # None if it was a brand-new fact
    new_fact = last.get("new_fact", "")

    if not key:
        return rt.CommandResult(False, "Could not determine which memory key to roll back.")

    if old_fact is None:
        # The original change was adding a new fact — undo = delete it
        ok, msg = memory_forget(key)
        if ok:
            audit({"type": "memory_rollback", "key": key, "restored": None, "removed": new_fact})
            lang = cfg.get("response_language", "english")
            display_key = key.replace("_", " ")
            if "dutch" in lang or "nl" in lang:
                return rt.CommandResult(True, f"Ongedaan gemaakt: '{display_key}' is verwijderd uit het geheugen.")
            elif "french" in lang or "fr" in lang:
                return rt.CommandResult(True, f"Annulé : '{display_key}' a été supprimé de la mémoire.")
            return rt.CommandResult(True, f"Rolled back: removed '{display_key}' from memory.")
        return rt.CommandResult(False, f"Failed to roll back: {msg}")
    else:
        # Restore the old value
        memory_set(key, old_fact, triggered_by="memory_rollback", user_confirmed=True)
        audit({"type": "memory_rollback", "key": key, "restored": old_fact, "removed": new_fact})
        display_key = key.replace("_", " ")
        lang = cfg.get("response_language", "english")
        if "dutch" in lang or "nl" in lang:
            return rt.CommandResult(True, f"Hersteld: {display_key} = '{old_fact}'")
        elif "french" in lang or "fr" in lang:
            return rt.CommandResult(True, f"Restauré : {display_key} = '{old_fact}'")
        return rt.CommandResult(True, f"I've restored: {display_key} = '{old_fact}'")


def skill_memory_history(args, speaker):
    """Show the last N memory changes from the diff log.

    Reads the memory diff log and displays the most recent changes in a
    human-readable format.

    Triggers:
        EN: "show memory history"
        NL: "toon geheugengeschiedenis"
        FR: "historique mémoire"
    """
    del speaker
    rt = _rt()
    cfg = rt.CFG

    # Parse optional count from args (default 5)
    count = 5
    if args:
        try:
            count = max(1, min(20, int(args.strip())))
        except (ValueError, TypeError):
            pass

    entries = read_diff_log(cfg, limit=count)
    if not entries:
        lang = cfg.get("response_language", "english")
        if "dutch" in lang or "nl" in lang:
            return rt.CommandResult(True, "Geen geheugenwijzigingen gevonden.")
        elif "french" in lang or "fr" in lang:
            return rt.CommandResult(True, "Aucune modification de mémoire trouvée.")
        return rt.CommandResult(True, "No memory changes found.")

    lang = cfg.get("response_language", "english")
    if "dutch" in lang or "nl" in lang:
        header = f"Laatste {len(entries)} geheugenwijziging(en):"
    elif "french" in lang or "fr" in lang:
        header = f"Les {len(entries)} dernière(s) modification(s) de mémoire :"
    else:
        header = f"Last {len(entries)} memory change(s):"

    lines = [header]
    for entry in reversed(entries):  # most recent first
        ts = entry.get("timestamp", "?")
        # Shorten ISO timestamp for display
        if "T" in ts:
            ts = ts.split("T")[0] + " " + ts.split("T")[1][:8]
        key = entry.get("key", "?").replace("_", " ")
        old = entry.get("old_fact")
        new = entry.get("new_fact", "?")
        if old is None:
            lines.append(f"  [{ts}] Added: {key} = '{new}'")
        else:
            lines.append(f"  [{ts}] Changed: {key}: '{old}' \u2192 '{new}'")

    return rt.CommandResult(True, "\n".join(lines))


def skill_know_about(args, speaker):
    """Combined entity search: tag index + semantic memory + Belgium KB.

    "what do you know about Brussels?" → searches memory by entity tag,
    runs semantic search, checks Belgium KB, and merges all results.
    """
    del speaker
    rt = _rt()
    subject = (args or "").strip()
    if not subject:
        return rt.CommandResult(False, rt.localized_text("knowabout_usage"))

    subject_lower = subject.lower()
    sections: list = []
    seen_keys: set = set()

    # ── 1. Tag-based search ──────────────────────────────────────────────
    # Search the tag index for keys tagged with this subject (e.g. "place",
    # "person") AND for keys whose tag list literally contains the subject.
    tag_index = all_tags()
    tag_keys: list = []
    for key, tags in tag_index.items():
        tags_lower = [t.lower() for t in tags]
        if subject_lower in tags_lower:
            tag_keys.append(key)

    # Also check if the subject appears as a substring of any memory key or
    # value — cheap keyword scan.
    mem = memory_all()
    for key, value in mem.items():
        if subject_lower in key.lower() or subject_lower in str(value).lower():
            if key not in tag_keys:
                tag_keys.append(key)

    if tag_keys:
        lines = []
        for key in sorted(set(tag_keys)):
            val = mem.get(key)
            if val is not None:
                lines.append(f"  • {key}: {val}")
                seen_keys.add(key)
        if lines:
            sections.append(rt.localized_text("knowabout_from_memory") + "\n" + "\n".join(lines))

    # ── 2. Semantic search ───────────────────────────────────────────────
    top_k = int(rt.CFG.get("semantic_memory_top_k", 3))
    semantic_hits = memory_semantic_search(subject, top_k=top_k)
    novel_hits = [h for h in semantic_hits if h["key"] not in seen_keys]
    if novel_hits:
        lines = []
        for hit in novel_hits:
            display_key = hit["key"]
            for _pfx in ("eval_seed:", "kb:", "seed:"):
                if display_key.startswith(_pfx):
                    display_key = display_key[len(_pfx):]
                    break
            lines.append(f"  \u2022 {display_key}: {hit['value']}")
            seen_keys.add(hit["key"])
        sections.append(rt.localized_text("knowabout_from_semantic") + "\n" + "\n".join(lines))

    # ── 3. Belgium KB match ──────────────────────────────────────────────
    topic, score = best_belgium_topic_match(subject)
    if topic and score >= 7:
        lang = rt.CFG.get("response_language", "english")
        kb_text = get_belgium_kb_content(topic, lang)
        if kb_text:
            # Truncate long KB entries for readability.
            preview = kb_text if len(kb_text) <= 300 else kb_text[:297] + "..."
            sections.append(rt.localized_text("knowabout_from_belgium_kb", topic=topic) + "\n  " + preview)

    # ── Combine ──────────────────────────────────────────────────────────
    if not sections:
        return rt.CommandResult(True, rt.localized_text("knowabout_nothing_found", subject=subject))

    header = rt.localized_text("knowabout_header", subject=subject)
    return rt.CommandResult(True, header + "\n\n" + "\n\n".join(sections))


SKILLS = [
    {
        "name": "remember",
        "fn": skill_remember,
        "aliases": [
            "save", "store", "memorize", "remember this",
            "remember that",
            # NL
            "onthoud dit", "onthoud", "onthoud dat",
            "sla op", "bewaar",
            # FR
            "souviens-toi", "retiens", "souviens-toi que",
            "mémorise", "enregistre",
        ],
    },
    {
        "name": "learn",
        "fn": skill_learn,
        "aliases": [
            "teach", "teach me", "i want to teach you", "you should know",
            # NL
            "leer", "leer me", "ik wil je leren",
            # FR
            "apprends", "apprends-moi", "je veux t'apprendre",
        ],
    },
    {
        "name": "autolearn",
        "fn": skill_autolearn,
        "aliases": ["auto learn", "auto learning", "learning approval", "auto approve learning"],
    },
    {
        "name": "correct",
        "fn": skill_correct,
        "aliases": [
            "fix", "that was wrong", "correct that", "update",
            # NL
            "corrigeer", "dat was fout", "verbeter",
            # FR
            "corrige", "c'était faux", "mets à jour",
        ],
    },
    {
        "name": "recall",
        "fn": skill_recall,
        "aliases": [
            "do you know", "do you remember", "what do you remember",
            "what is my", "who is my",
            # NL
            "weet je", "herinner je", "wat is mijn",
            "wie is mijn", "wat weet je nog",
            # FR
            "tu sais", "tu te souviens", "quel est mon",
            "qui est mon", "qu'est-ce que tu te souviens",
        ],
    },
    {
        "name": "knowabout",
        "fn": skill_know_about,
        "aliases": [
            "what do you know about", "what do i know about",
            "what is known about", "knowledge about",
            # NL
            "wat weet je over", "wat weet ik over",
            "wat weet je van",
            # FR
            "que sais-tu sur", "que sais-tu de",
            "qu'est-ce que tu sais sur",
            # NOTE: "que sais-tu de moi" removed (kept in whois to resolve collision)
        ],
    },
    {
        "name": "forget",
        "fn": skill_forget,
        "aliases": [
            "delete from memory", "remove from memory", "erase",
            # NL
            "vergeet", "verwijder uit geheugen", "wis uit geheugen",
            # FR
            "oublie", "supprime de la mémoire", "efface de la mémoire",
        ],
    },
    {
        "name": "memory",
        "fn": skill_memory,
        "aliases": [
            "what do you know", "my memory", "show memory",
            "what have i told you", "recall everything",
            # NL
            "mijn geheugen", "toon geheugen", "wat weet je",
            "wat heb ik je verteld",
            # FR
            "qu'est-ce que tu sais", "ma mémoire",
            "affiche la mémoire", "qu'est-ce que je t'ai dit",
        ],
    },
    {
        "name": "exportmemory",
        "fn": skill_exportmemory,
        "aliases": [
            "export memory", "save memory", "backup memory", "export memories",
            # NL
            "exporteer geheugen", "geheugen opslaan",
            # FR
            "exporter mémoire", "sauvegarder mémoire",
        ],
    },
    {
        "name": "learned",
        "fn": skill_learned,
        "aliases": [
            "learning status", "what did you learn", "learn status", "learning info",
            "what have you learned",
            # NL
            "wat heb je geleerd", "leerstatus", "wat heb je vandaag geleerd",
            # FR
            "qu'as-tu appris", "statut d'apprentissage",
            "qu'est-ce que tu as appris aujourd'hui",
        ],
    },
    {
        "name": "whois",
        "fn": skill_whois,
        "aliases": [
            "who am i", "tell me about myself", "what do you know about me",
            "describe me", "my profile",
            # NL
            "wat weet je over mij", "wie ben ik",
            "vertel me over mezelf", "beschrijf mij",
            # FR
            "qui suis-je", "parle-moi de moi",
            "que sais-tu de moi", "que sais-tu sur moi",
            "décris-moi",
        ],
    },
    {
        "name": "clearmemory",
        "fn": skill_clearmemory,
        "aliases": [
            "clear memory", "forget everything", "reset memory",
            "wipe memory", "delete everything",
            # NL
            "wis geheugen", "vergeet alles", "reset geheugen",
            # FR
            "effacer mémoire", "oublie tout", "réinitialiser mémoire",
        ],
    },
    {
        "name": "memory_rollback",
        "fn": skill_memory_rollback,
        "aliases": [
            "undo last memory change", "undo memory", "rollback memory",
            "undo last change", "revert memory", "undo memory change",
            # NL
            "herstel laatste geheugen", "geheugen ongedaan maken",
            "ongedaan maken geheugen", "herstel geheugen",
            # FR
            "annuler dernier souvenir", "annuler mémoire",
            "annuler dernière modification mémoire", "restaurer mémoire",
        ],
    },
    {
        "name": "memory_history",
        "fn": skill_memory_history,
        "aliases": [
            "show memory history", "memory history", "memory changes",
            "memory log", "show memory log", "memory changelog",
            # NL
            "toon geheugengeschiedenis", "geheugengeschiedenis",
            "geheugen wijzigingen", "geheugen log",
            # FR
            "historique mémoire", "historique de la mémoire",
            "modifications mémoire", "journal mémoire",
        ],
    },
]
