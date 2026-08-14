"""Skill registry with auto-discovery from the skills/ directory.

Provides the SkillRegistry class (moved from anora.py) plus auto-discovery
that imports skill modules from ``skills/`` at startup and registers their
skill definitions automatically.

Anti-collision rules
--------------------
The registry includes explicit disambiguation rules for domain pairs whose
trigger words overlap.  Each rule is a ``(context_regex, preferred_skill,
rejected_skill)`` triple evaluated during ``_resolve_inner()`` so that
ambiguous inputs are routed deterministically.

Collision pairs addressed:
  Safety  vs Care       — fall/help phrases → safety first
  Care    vs Health     — medication vs vitals context
  Knowledge vs Memory   — "what do you know" vs recall
  Network vs Safety     — "security scan" vs emergency
  SmartHome vs Workflow — "routine" ownership
"""

import importlib.util
import os
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


# Signature every skill function must follow.
SkillFn = Callable[[str, Any], Any]  # (args, speaker) -> CommandResult


# ---------------------------------------------------------------------------
# Anti-collision rules
# ---------------------------------------------------------------------------
# Each rule: (compiled_regex, preferred_skill, deprioritised_skill)
#
# When the fuzzy resolver produces *deprioritised_skill* but the user text
# matches *compiled_regex*, the resolver overrides to *preferred_skill*.
#
# When two skills tie in fuzzy scoring, the PRIORITY_ORDER dict decides
# which one wins (lower number = higher priority).

_ANTI_COLLISION_RULES: List[tuple] = [
    # ── Safety vs Care ────────────────────────────────────────────────
    # Fall/help phrases must route to safety (emergency), not care
    (re.compile(
        r"\b(i fell|i'?ve fallen|i have fallen|i can'?t get up|i cannot get up"
        r"|ik ben gevallen|ik kan niet opstaan|ik kan niet overeind"
        r"|je suis tomb[ée]e?|je ne peux pas me lever)\b", re.I),
     "help_request", None),  # help_request is in care.py but safety agent intercepts at agent level
    (re.compile(
        r"\b(i smell gas|gas leak|there is a fire|fire|intruder"
        r"|someone broke in|call an ambulance|medical emergency"
        r"|water leak|flood|water everywhere"
        r"|ik ruik gas|gaslek|er is brand|er is ingebroken"
        r"|je sens du gaz|fuite de gaz|il y a un incendie|au feu)\b", re.I),
     None, "medication_add"),  # never route emergency phrases to medication

    # ── Care vs Health ────────────────────────────────────────────────
    # "medication" + vitals context → health (e.g. "medication blood pressure effect")
    # but plain "medication" → care
    (re.compile(
        r"\b(blood pressure|heart rate|glucose|bloeddruk|hartslag"
        r"|tension art[ée]rielle|glyc[ée]mie|vital|vitals"
        r"|bloedsuiker|poids|gewicht|weight)\b", re.I),
     None, "medication_add"),  # don't route vitals queries to medication_add
    (re.compile(
        r"\b(took my pills|took my medication|medication taken|pills taken"
        r"|medicijnen genomen|pillen genomen|j'ai pris mes m[ée]dicaments"
        r"|medication status|medication compliance|medication list"
        r"|add medication|remove medication|medication reminder"
        r"|medicijn toevoegen|medicijn verwijderen)\b", re.I),
     None, "log_vital"),  # don't route medication phrases to vitals logging
    # "appointment" with doctor/dentist context → health, not care
    (re.compile(
        r"\b(doctor|dentist|specialist|médecin|dokter|tandarts"
        r"|doktersafspraak|rendez-vous m[ée]decin)\b", re.I),
     "add_appointment", "leave_message"),  # doctor appointment → health, not family message

    # ── Knowledge vs Memory ───────────────────────────────────────────
    # "what do you know about me" → memory (whois), not knowledge
    (re.compile(
        r"\b(what do you know about me|wat weet je over mij"
        r"|que sais-tu de moi|que sais-tu sur moi"
        r"|who am i|wie ben ik|qui suis-je)\b", re.I),
     "whois", "ask"),
    # "what do you know about <topic>" → memory (knowabout), not knowledge
    (re.compile(
        r"\b(what do you know about|wat weet je over|wat weet je van"
        r"|que sais-tu sur|que sais-tu de)\b", re.I),
     "knowabout", "ask"),
    # "do you remember" / "recall" → memory, not knowledge
    (re.compile(
        r"\b(do you remember|recall|what did i tell you|what have i told you"
        r"|herinner je|wat heb ik je verteld"
        r"|tu te souviens|qu'est-ce que je t'ai dit)\b", re.I),
     "recall", "ask"),
    # "remember that" / "learn that" → memory, not knowledge
    (re.compile(
        r"\b(remember that|learn that|onthoud dat|leer dat"
        r"|souviens-toi que|apprends que)\b", re.I),
     "remember", "ask"),

    # ── Network vs Safety ─────────────────────────────────────────────
    # "security scan" / "run security scan" → network (threat check), not safety
    (re.compile(
        r"\b(security scan|run security scan|threat scan|threat check"
        r"|check threats|suspicious connections"
        r"|controleer bedreigingen|verdachte verbindingen"
        r"|vérifier menaces|connexions suspectes)\b", re.I),
     "check_network_threats", "is_this_a_scam"),
    # "is this a scam" / "check this message" → safety (scam_check), not network
    (re.compile(
        r"\b(is this a scam|is this phishing|scam check|check for scam"
        r"|is dit oplichting|is dit phishing"
        r"|est-ce une arnaque|est-ce du phishing)\b", re.I),
     "is_this_a_scam", "check_network_threats"),

    # ── SmartHome vs Workflow ─────────────────────────────────────────
    # "routine" with smart-home context (lights, temperature, device) → smart_home
    (re.compile(
        r"\b(bedtime routine|morning routine|goodnight routine"
        r"|leaving home routine|arriving home routine"
        r"|slaaptijd routine|goedemorgen routine"
        r"|routine coucher|routine matin"
        r"|turn on|turn off|lights|thermostat|temperature|lock|unlock"
        r"|lichten|thermostaat|temperatuur|lumière|allume|éteins)\b", re.I),
     None, "taskadd"),  # don't route smart-home routines to task management
    # "routine" with workflow context (create rule, automation) → workflow/smart_home
    (re.compile(
        r"\b(add task|new task|create task|my tasks|todo|to-do"
        r"|voeg taak toe|nieuwe taak|ajouter.*tâche"
        r"|remind me|set reminder|herinner mij|rappelle-moi)\b", re.I),
     None, "routine_create"),  # don't route task/reminder phrases to routine creation
]

# Priority ordering between skills that share trigger words.
# Lower number = higher priority when fuzzy scores are tied.
SKILL_PRIORITY: Dict[str, int] = {
    # Safety domain — highest priority (emergencies)
    "emergency_gas": 1,
    "emergency_fire": 1,
    "emergency_intruder": 1,
    "emergency_medical": 1,
    "emergency_flood": 1,
    "help_request": 2,
    # Care domain
    "medication_add": 10,
    "medication_taken": 10,
    "medication_list": 10,
    "medication_status": 10,
    "medication_remove": 10,
    "leave_message": 12,
    "read_messages": 12,
    "shopping_list_add": 12,
    "shopping_list_show": 12,
    "shopping_list_clear": 12,
    "assign_chore": 12,
    "chore_done": 12,
    "family_today": 12,
    # Health domain
    "log_vital": 15,
    "vital_history": 15,
    "log_weight": 15,
    "add_appointment": 15,
    "upcoming_appointments": 15,
    "take_a_break": 16,
    # Memory domain
    "remember": 20,
    "learn": 20,
    "recall": 20,
    "knowabout": 20,
    "forget": 20,
    "memory": 20,
    "whois": 20,
    "clearmemory": 20,
    "memory_rollback": 20,
    "memory_history": 20,
    # Network domain
    "network_devices": 25,
    "identify_devices": 25,
    "check_network_threats": 25,
    "block_domain": 25,
    "unblock_domain": 25,
    "connectivity_status": 25,
    # Safety (scam — lower priority than emergency but higher than network)
    "is_this_a_scam": 8,
    "report_scam": 8,
    "safeonweb_alerts": 8,
    # SmartHome domain
    "lights_on": 30,
    "lights_off": 30,
    "set_temperature": 30,
    "device_status": 30,
    "wol": 30,
    "routine_create": 32,
    "routine_run": 32,
    "routine_list": 32,
    "routine_delete": 32,
    "routine_template": 32,
    # Workflow domain
    "taskadd": 35,
    "tasks": 35,
    "taskdone": 35,
    "remind": 35,
    "reminders": 35,
    # Knowledge domain — lowest priority (catch-all)
    "ask": 50,
    "define": 50,
    "news": 50,
}


class SkillRegistry:
    """Maps skill names and aliases to skill functions.

    Includes anti-collision rules that prevent ambiguous inputs from
    being routed to the wrong domain when trigger words overlap between
    skill pairs (e.g. Safety vs Care, Knowledge vs Memory).
    """

    def __init__(self) -> None:
        self.skills: Dict[str, SkillFn] = {}
        self.aliases: Dict[str, str] = {}
        self._last_response: str = ""  # For simplified-mode repeat

    def set_last_response(self, text: str) -> None:
        """Store the last spoken response (used by simplified-mode repeat)."""
        self._last_response = text or ""

    def get_last_response(self) -> str:
        """Return the last spoken response."""
        return self._last_response

    def register(self, name: str, fn: SkillFn, aliases: Optional[List[str]] = None) -> None:
        normalized = name.strip().lower()
        self.skills[normalized] = fn
        if aliases:
            for alias in aliases:
                self.aliases[alias.strip().lower()] = normalized

    def resolve(self, raw: str, *, simplified_mode: bool = False) -> Tuple[Optional[str], str]:
        text = (raw or "").strip()
        lowered = text.lower()

        # ── Simplified-mode: detect repeat triggers ───────────────────
        if simplified_mode:
            from anora_core.voice.simplified_mode import is_repeat_request
            if is_repeat_request(text):
                return "__repeat__", self._last_response

        skill_name, args = self._resolve_inner(text, lowered)

        # ── Simplified-mode: enforce limited command set ──────────────
        if simplified_mode and skill_name is not None:
            from anora_core.voice.simplified_mode import is_skill_allowed
            if not is_skill_allowed(skill_name, simplified=True):
                return None, text

        return skill_name, args

    # ------------------------------------------------------------------
    # Anti-collision helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_anti_collision(
        text: str,
        candidate_skill: Optional[str],
    ) -> Optional[str]:
        """Check anti-collision rules and return an override skill or ``None``.

        If *candidate_skill* is the ``rejected_skill`` in a matching rule
        AND the rule's regex matches *text*, the candidate is vetoed and
        the ``preferred_skill`` is returned (or ``None`` to signal "skip
        this candidate and keep looking").

        If no rule fires, returns *candidate_skill* unchanged.
        """
        if candidate_skill is None:
            return None

        for pattern, preferred, rejected in _ANTI_COLLISION_RULES:
            if rejected is not None and candidate_skill == rejected:
                if pattern.search(text):
                    return preferred  # may be None → "skip this candidate"
            # Also: if a preferred skill is specified and the text matches,
            # boost the preferred skill when the candidate is something else
            # in the same collision pair.
            if preferred is not None and candidate_skill != preferred:
                if pattern.search(text):
                    # Only override if the rejected skill matches the candidate
                    if rejected is not None and candidate_skill == rejected:
                        return preferred

        return candidate_skill

    @staticmethod
    def _pick_by_priority(skill_a: str, skill_b: str) -> str:
        """Return the higher-priority skill when two candidates tie.

        Uses ``SKILL_PRIORITY`` — lower number wins.  Falls back to
        alphabetical order if neither skill is listed.
        """
        prio_a = SKILL_PRIORITY.get(skill_a, 40)
        prio_b = SKILL_PRIORITY.get(skill_b, 40)
        if prio_a <= prio_b:
            return skill_a
        return skill_b

    def _resolve_inner(self, text: str, lowered: str) -> Tuple[Optional[str], str]:
        """Core resolution logic (no simplified-mode filtering)."""

        def _norm(value: str) -> str:
            cleaned = re.sub(r"[^a-z0-9\s]", " ", (value or "").lower())
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            return cleaned

        if lowered in self.aliases:
            return self.aliases[lowered], ""

        normalized_text = _norm(text)
        if normalized_text in self.aliases:
            return self.aliases[normalized_text], ""

        # Tolerant keyword-based routing for common conversational variants.
        tokens = set(normalized_text.split())

        # ── Distress fast-paths (safety first — before every other rule) ──
        # Repeated "help" is a distress signal even when surrounded by
        # typos/STT junk ("hejp help help"). One clean "help me"/"i need
        # help" is handled by aliases; this catches the panicked repeats.
        _words = normalized_text.split()
        if _words.count("help") >= 2 and "emergency_medical" in self.skills:
            return "emergency_medical", ""
        # "i cant get up" (typed without apostrophe) — the aliased
        # "i can't get up" misses it.
        if ({"cant", "cannot"} & tokens) and {"get", "up"} <= tokens \
                and "help_request" in self.skills:
            return "help_request", text
        # A single "help ... with/about <topic>" is a QUESTION, not an
        # emergency — "can you help me with taxes" was fuzzy-matching the
        # emergency "help me" alias. Distress words above still win.
        if "help" in tokens and _words.count("help") == 1 \
                and ({"with", "about", "met", "avec", "pour"} & tokens) \
                and not ({"fell", "fall", "hurt", "pain", "emergency",
                          "gevallen", "pijn", "tombe", "blesse"} & tokens) \
                and not ({"shopping", "list", "boodschappen", "lijst",
                          "courses", "liste"} & tokens) \
                and "ask" in self.skills:
            return "ask", text
        # Conversation-history command ("show history", "my chat history")
        # — but NOT questions about history ("explain the history of
        # Belgium"): only fire when every other word is command filler.
        _HISTORY_FILLER = {
            "history", "show", "my", "me", "the", "conversation", "chat",
            "display", "recent", "our", "please",
            "toon", "mijn", "geschiedenis", "gesprek",
            "historique", "montre", "mon",
        }
        if "history" in tokens and "history" in self.skills and tokens <= _HISTORY_FILLER:
            return "history", ""
        if ({"funny", "joke", "laugh"} & tokens) and "joke" in self.skills:
            return "joke", ""
        if "story" in tokens and "story" in self.skills:
            return "story", text
        if normalized_text in {"tell me more", "what else", "more", "again"} and "repeat" in self.skills:
            return "repeat", ""
        if ("locate" in tokens or ({"where", "am"} <= tokens) or ({"where", "iam"} <= tokens)) and "whereami" in self.skills:
            return "whereami", ""
        if ({"weather", "forecast"} & tokens) and "weather" in self.skills:
            return "weather", ""
        if ({"change", "switch", "set", "verander", "changer"} & tokens) and (
            {"english", "dutch", "french", "nederlands", "engels", "frans", "en", "nl", "fr"} & tokens
        ) and "language" in self.skills:
            return "language", normalized_text
        # "What language am I using?" / "Welke taal..." → language info.
        if ({"language", "taal", "langue"} & tokens) and (
            {"what", "which", "wat", "welke", "quelle", "quel"} & tokens
        ) and "language" in self.skills:
            return "language", ""
        # Personal-fact questions → memory recall ("What is my favorite
        # color?", "Where does my son go to school?", "Waar woon ik?").
        # Guarded: never steals music ("play my favorite song"), IP/location
        # queries (matched earlier), or privacy-status questions.
        if "recall" in self.skills and not ({"play", "speel", "joue"} & tokens) \
                and not ({"ip", "privacy", "confidentialit", "confidentialite",
                          "priv", "prive"} & tokens) \
                and not ({"remember", "onthoud", "forget", "vergeet",
                          "souviens", "oublie", "save", "store", "learn"} & tokens):
            _personal = {"favorite", "favourite", "lievelingskleur",
                         "lievelingseten", "lievelingsfilm", "wife", "husband",
                         "vrouw", "man", "son", "daughter", "zoon", "dochter",
                         "femme", "mari", "fils", "fille"} & tokens
            _where_personal = (
                ({"where", "waar", "ou"} & tokens)
                and ({"woon", "live", "work", "werk", "school", "habite",
                      "travaille"} & tokens)
                and ({"i", "ik", "my", "mijn", "je", "mon", "ma"} & tokens)
            )
            _like_personal = (
                ({"like", "lust"} & tokens)
                and ({"i", "ik"} & tokens)
                and ({"food", "eten", "music", "muziek", "movies", "films",
                      "color", "kleur"} & tokens)
            )
            if _personal or _where_personal or _like_personal:
                return "recall", text
        # Privacy status questions ("Quel est mon statut de confidentialité?").
        # (accented words lose their accented chars in _norm: confidentialité
        # -> confidentialit, privé -> priv)
        if ({"statut", "status"} & tokens) and (
            {"confidentialit", "confidentialite", "privacy", "priv", "prive"} & tokens
        ) and "privacy_status" in self.skills:
            return "privacy_status", ""
        # Shopping list belongs to the family hub, not generic help
        # ("Help me with my shopping list" must beat the "help" head-word).
        if ({"shopping", "boodschappen", "courses"} & tokens) and (
            {"list", "lijst", "liste"} & tokens
        ) and "shopping_list_show" in self.skills:
            if {"add", "voeg", "ajoute", "put", "zet"} & tokens and "shopping_list_add" in self.skills:
                return "shopping_list_add", text
            return "shopping_list_show", ""
        # Medical appointments must beat system_diag's "doctor" head-word
        # match ("Doctor appointment on March 15" is health, not diagnostics).
        if ({"appointment", "afspraak", "rendez-vous", "rendezvous"} & tokens) and (
            "add_appointment" in self.skills
        ):
            if {"upcoming", "next", "volgende", "prochain", "prochains", "show", "list"} & tokens \
                    and "upcoming_appointments" in self.skills:
                return "upcoming_appointments", ""
            return "add_appointment", text
        # Personal documents live in the vault — "find MY ... document/insurance"
        # should search the vault, not the web.
        if ({"my", "mijn", "mon", "ma", "mes"} & tokens) and (
            {"document", "documents", "insurance", "contract", "certificate",
             "verzekering", "assurance"} & tokens
        ) and ({"find", "zoek", "search", "where", "waar", "trouve", "cherche"} & tokens) \
                and "vault_find" in self.skills:
            return "vault_find", text

        # Accept polite suffixes for multi-word aliases.
        for alias, target in self.aliases.items():
            norm_alias = _norm(alias)
            if normalized_text.startswith(norm_alias + " "):
                tail = normalized_text[len(norm_alias):].strip()
                if tail in ("please", "now", "again", "for me"):
                    return target, ""

        if " " in text:
            head, rest = text.split(" ", 1)
        else:
            head, rest = text, ""

        head = head.strip().lower()
        if head in self.aliases:
            return self.aliases[head], rest.strip()
        if head in self.skills:
            return head, rest.strip()

        # --- Fuzzy substring matching: catch near-miss paraphrases ---
        # Score aliases by how well they overlap with the user text.
        # Minimal function-word set — only truly contentless tokens.
        # Excludes "on"/"off" because they carry meaning in device control.
        _STOP_WORDS = frozenset({
            "a", "an", "the", "is", "am", "are", "was", "were",
            "my", "your", "i", "me", "you", "we", "he", "she", "it",
            "in", "at", "to", "of", "for", "do", "no", "not",
            "and", "or", "but", "so", "if", "be", "has", "have", "had",
            "this", "that", "what", "how", "can", "will",
            # Dutch function words
            "de", "het", "een", "wat", "hoe", "van", "ik", "je", "mijn",
            "dat", "dit", "er", "en", "of", "te", "op",
            # French function words
            "le", "la", "les", "un", "une", "est", "que", "quoi", "de",
            "du", "des", "mon", "ma", "je", "il", "elle", "ce", "et",
        })
        best_match: Optional[str] = None
        best_score: float = 0.0
        query_tokens = set(normalized_text.split())
        if len(query_tokens) >= 2:
            for alias, target in self.aliases.items():
                alias_tokens = set(_norm(alias).split())
                if not alias_tokens:
                    continue
                overlap_tokens = query_tokens & alias_tokens
                overlap = len(overlap_tokens)
                if overlap == 0:
                    continue
                # Reject matches where ALL overlapping tokens are stop words
                # AND the alias has content words that weren't matched.
                alias_has_content = bool(alias_tokens - _STOP_WORDS)
                if not alias_has_content:
                    # Alias consists purely of function words ("is de",
                    # "what is") — fuzzy-matching it against any sentence
                    # containing those words causes wild misroutes (e.g.
                    # "Wat is de hoofdstad..." -> device_status). Such
                    # aliases can still match EXACTLY, just never fuzzily.
                    continue
                if overlap_tokens <= _STOP_WORDS:
                    continue
                # Require at least 2 overlapping tokens or full alias coverage.
                coverage = overlap / len(alias_tokens)
                query_coverage = overlap / len(query_tokens)
                non_overlap_query = len(query_tokens) - overlap
                non_overlap_alias = len(alias_tokens) - overlap
                if (overlap >= 2 and coverage >= 0.6
                        and not (len(alias_tokens) >= 3
                                 and non_overlap_alias >= 1
                                 and non_overlap_query >= 1
                                 and coverage < 1.0
                                 and query_coverage > 0.5)):
                    score = coverage + (overlap * 0.1)
                    # ── Anti-collision: priority tie-breaking ──────────
                    if score == best_score and best_match is not None:
                        target = self._pick_by_priority(target, best_match)
                    if score > best_score or (score == best_score and target != best_match):
                        best_score = score
                        best_match = target
                elif len(alias_tokens) == 1 and overlap == 1 and len(query_tokens) <= 2:
                    score = 0.4
                    if score > best_score:
                        best_score = score
                        best_match = target
            if best_match and best_score >= 0.6:
                # ── Anti-collision: context-aware override ─────────────
                # Check if the fuzzy match should be overridden based on
                # the full user text and collision rules.
                override = self._apply_anti_collision(text, best_match)
                if override is not None and override in self.skills:
                    best_match = override
                elif override is None:
                    # Rule says "skip this candidate" — don't return it.
                    # Fall through to macro / None.
                    best_match = None

                if best_match is not None:
                    # Extract remaining tokens as args.
                    matched_alias_tokens = set()
                    for alias, target in self.aliases.items():
                        if target == best_match:
                            matched_alias_tokens |= set(_norm(alias).split())
                    remainder = " ".join(
                        t for t in normalized_text.split() if t not in matched_alias_tokens
                    )
                    return best_match, remainder.strip()

        # --- Macro fallback: check procedural memory for a stored macro ---
        try:
            from skills.macros import resolve_macro
            macro_hit = resolve_macro(text)
            if macro_hit:
                return "macro_run", macro_hit[0]
        except Exception:
            pass

        return None, text

    def resolve_top_candidates(self, raw: str, top_n: int = 2) -> List[Tuple[str, float]]:
        """Return the top-*n* fuzzy skill matches with their scores.

        Each element is ``(skill_name, score)`` sorted best-first.
        Only includes candidates with score >= 0.4 from the fuzzy
        substring matching logic.  Exact alias hits are returned as
        ``(skill_name, 1.0)`` (single element).
        """
        text = (raw or "").strip()
        lowered = text.lower()

        # Exact alias match → confidence 1.0, no ambiguity.
        def _norm(value: str) -> str:
            cleaned = re.sub(r"[^a-z0-9\s]", " ", (value or "").lower())
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            return cleaned

        if lowered in self.aliases:
            return [(self.aliases[lowered], 1.0)]
        normalized_text = _norm(text)
        if normalized_text in self.aliases:
            return [(self.aliases[normalized_text], 1.0)]

        # Fuzzy substring scoring (mirrors _resolve_inner logic).
        _STOP_WORDS: frozenset = frozenset({
            "a", "an", "the", "is", "am", "are", "was", "were",
            "my", "your", "i", "me", "you", "we", "he", "she", "it",
            "in", "at", "to", "of", "for", "do", "no", "not",
            "and", "or", "but", "so", "if", "be", "has", "have", "had",
            "this", "that", "what", "how", "can", "will",
        })

        candidates: Dict[str, float] = {}
        query_tokens = set(normalized_text.split())
        if len(query_tokens) < 2:
            return []

        for alias, target in self.aliases.items():
            alias_tokens = set(_norm(alias).split())
            if not alias_tokens:
                continue
            overlap_tokens = query_tokens & alias_tokens
            overlap = len(overlap_tokens)
            if overlap == 0:
                continue
            alias_has_content = bool(alias_tokens - _STOP_WORDS)
            if overlap_tokens <= _STOP_WORDS and alias_has_content:
                continue
            coverage = overlap / len(alias_tokens)
            query_coverage = overlap / len(query_tokens)
            non_overlap_query = len(query_tokens) - overlap
            non_overlap_alias = len(alias_tokens) - overlap
            if (overlap >= 2 and coverage >= 0.6
                    and not (len(alias_tokens) >= 3
                             and non_overlap_alias >= 1
                             and non_overlap_query >= 1
                             and coverage < 1.0
                             and query_coverage > 0.5)):
                score = coverage + (overlap * 0.1)
                if target not in candidates or score > candidates[target]:
                    candidates[target] = score
            elif len(alias_tokens) == 1 and overlap == 1 and len(query_tokens) <= 2:
                score = 0.4
                if target not in candidates or score > candidates[target]:
                    candidates[target] = score

        ranked = sorted(candidates.items(), key=lambda x: x[1], reverse=True)
        return ranked[:top_n]

    def get_skill_catalog(self) -> str:
        """Return a compact catalog of all registered skills and aliases.

        Used by the LLM intent classifier so it can suggest specific
        skill names when routing intent == COMMAND.
        """
        lines: list = []
        # Group aliases by target skill
        skill_aliases: Dict[str, list] = {}
        for alias, target in self.aliases.items():
            skill_aliases.setdefault(target, []).append(alias)
        for name in sorted(self.skills):
            aliases = skill_aliases.get(name, [])
            # Show up to 5 representative aliases to keep prompt compact.
            sample = aliases[:5]
            aliases_str = ", ".join(sample)
            if len(aliases) > 5:
                aliases_str += f", ... (+{len(aliases) - 5} more)"
            lines.append(f"- {name}: {aliases_str}")
        return "\n".join(lines)


def auto_discover_skills(registry: SkillRegistry, skills_dir: str) -> int:
    """Import all skill modules from *skills_dir* and register their skills.

    Each module must expose a ``SKILLS`` list of dicts::

        SKILLS = [
            {
                "name": "joke",
                "fn": skill_joke,
                "aliases": ["tell me a joke", ...],
            },
            ...
        ]

    Returns the number of skills registered.
    """
    if not os.path.isdir(skills_dir):
        return 0

    count = 0
    for filename in sorted(os.listdir(skills_dir)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        module_name = f"skills.{filename[:-3]}"
        filepath = os.path.join(skills_dir, filename)
        try:
            # Reuse already-imported module to avoid overwriting it
            if module_name in sys.modules:
                module = sys.modules[module_name]
            else:
                spec = importlib.util.spec_from_file_location(module_name, filepath)
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)
                # importlib.util doesn't set the attr on the parent package;
                # do it manually so 'skills.network_admin' is resolvable
                # via getattr(skills, 'network_admin').
                _short = filename[:-3]
                _parent = sys.modules.get("skills")
                if _parent is not None:
                    setattr(_parent, _short, module)
            skills_list = getattr(module, "SKILLS", None)
            if not skills_list:
                continue
            for entry in skills_list:
                name = entry.get("name")
                fn = entry.get("fn")
                if not name or not fn:
                    continue
                registry.register(name, fn, entry.get("aliases"))
                count += 1
        except Exception as exc:
            sys.modules.pop(module_name, None)
            print(f"[WARNING] Failed to load skill module {filename}: {exc}")
    return count
