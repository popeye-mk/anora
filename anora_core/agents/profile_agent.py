"""
Profile domain agent — wraps ``anora_core.profile`` for the coordinator.

Responsibilities:
- Per-query tone detection and adaptation
- Per-query expertise override detection
- Language usage tracking and auto-switch
- Profile reads (get current preferences)
- Profile updates (set expertise, tone, language preference)

The agent does **not** own LLM prompt construction — it produces adaptation
metadata that downstream agents (knowledge, conversation) consume to adjust
their output.  All heavy lifting delegates to existing profile-domain
functions.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup cost low
# ---------------------------------------------------------------------------

_profile_loaded = False


def _ensure_profile():
    global _profile_loaded
    if _profile_loaded:
        return
    import anora_core.profile  # noqa: F401
    _profile_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_TONE_DETECT = "tone_detect"
_PLAN_TONE_OVERRIDE = "tone_override"
_PLAN_EXPERTISE_OVERRIDE = "expertise_override"
_PLAN_LANGUAGE_TRACK = "language_track"
_PLAN_PROFILE_READ = "profile_read"
_PLAN_PROFILE_UPDATE = "profile_update"
_PLAN_LANGUAGE_QUERY = "language_query"


# ---------------------------------------------------------------------------
# Keyword heuristics
# ---------------------------------------------------------------------------

# Queries that explicitly mention profile, preferences, or adaptation.
_PROFILE_KEYWORDS = (
    # Profile / preferences
    "my profile", "my preferences", "my settings",
    "show profile", "show preferences",
    "what do you know about me",
    # Tone
    "be formal", "be casual", "speak formally", "speak casually",
    "formal mode", "casual mode", "formal tone", "casual tone",
    "set my tone", "change my tone", "set tone",
    # Expertise
    "explain simply", "explain like", "eli5",
    "be technical", "expert mode", "give me details",
    "in simple terms", "in detail", "for a beginner",
    "set my expertise", "change my expertise", "set expertise",
    # Language preference (profile-level, not speech switch)
    "switch language", "change language", "speak english",
    "speak dutch", "speak french",
    "what language", "which language",
    "what language am i using",
    "change my language", "set my language",
    # NL — speech
    "spreek engels", "spreek nederlands", "spreek frans",
    "welke taal", "welke taal gebruik ik",
    # FR — speech
    "parle anglais", "parle néerlandais", "parle français",
    "quelle langue", "quelle langue j'utilise",
    # Dutch profile
    "mijn profiel", "mijn voorkeuren", "mijn instellingen",
    "wees formeel", "wees informeel",
    "stel mijn toon in", "verander mijn toon",
    "stel mijn expertise in", "verander mijn expertise",
    "leg eenvoudig uit", "voor een beginner",
    "geef details", "technisch uitleggen",
    # French profile
    "mon profil", "mes préférences", "mes paramètres",
    "sois formel", "sois décontracté",
    "règle mon ton", "change mon ton",
    "règle mon expertise", "change mon expertise",
    "change ma langue", "règle ma langue",
    "explique simplement", "pour un débutant",
    "donne des détails", "explication technique",
)

# Prefixes that belong to other domains.
_REJECT_PREFIXES = (
    "play ", "set timer", "set alarm",
    "open ", "launch ", "run ", "start ",
    "search the web", "google ",
    "turn on", "turn off",
    "navigate to",
)

# Regex for explicit profile update requests.
_SET_EXPERTISE_RE = re.compile(
    r"\b(?:set|change|switch)\s+(?:my\s+)?expertise\s+(?:level\s+)?(?:to\s+)?(beginner|intermediate|expert|advanced)\b"
    r"|\b(?:stel|verander|zet)\s+(?:mijn\s+)?expertise\s+(?:niveau\s+)?(?:op\s+)?(beginner|intermediate|expert|gevorderd)\b"
    r"|\b(?:met|change|r[eéè]gl)(?:s|e)?\s+(?:mon\s+)?expertise\s+(?:[àa]|sur)\s+(d[eéè]butant|interm[eéè]diaire|expert|avanc[eéè])\b",
    re.IGNORECASE,
)
_SET_TONE_RE = re.compile(
    r"\b(?:set|change|switch)\s+(?:my\s+)?tone\s+(?:to\s+)?(\w+)\b"
    r"|\b(?:stel|verander|zet)\s+(?:mijn\s+)?toon\s+(?:in\s+)?(?:op\s+)?(\w+)\b"
    r"|\b(?:met|change|r[eéè]gl)(?:s|e)?\s+(?:mon\s+)?ton\s+(?:[àa]|sur)\s+(\w+)\b",
    re.IGNORECASE,
)
_SET_LANGUAGE_RE = re.compile(
    r"\b(?:set|change|switch)\s+(?:my\s+)?(?:preferred\s+)?language\s+(?:to\s+)?"
    r"(english|dutch|french|nederlands|français|anglais|néerlandais)\b"
    r"|\b(?:stel|verander|zet)\s+(?:mijn\s+)?taal\s+(?:op\s+)?"
    r"(english|dutch|french|engels|nederlands|frans)\b"
    r"|\b(?:change|met|régl)(?:s|e)?\s+(?:ma\s+)?langue\s+(?:(?:en|à|sur)\s+)?"
    r"(anglais|néerlandais|français|english|dutch|french)\b"
    r"|\bchange\s+ma\s+langue\s+en\s+"
    r"(anglais|néerlandais|français|english|dutch|french)\b",
    re.IGNORECASE,
)


class ProfileAgent(AgentContract):
    """Domain agent wrapping the user profile and adaptation subsystem.

    Constructor parameters are callback / config objects injected once at
    registration time so individual ``run()`` calls stay dependency-free.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    profile_store : UserProfileStore | None
        Persistent user-profile store.  When ``None`` the agent still runs
        but profile-modifying operations are no-ops.
    user_id : str
        Profile key (default ``"default"``).
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        profile_store: Any = None,
        user_id: str = "default",
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._profile_store = profile_store
        self._user_id = user_id

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "profile"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("profile", "tone", "expertise", "language"),
            priority=5,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Accept queries about profile, preferences, tone, expertise, or
        language adaptation."""
        text = ctx.user_text.strip()
        if not text:
            return False

        lower = text.lower()

        # Fast reject: commands owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Positive match: profile-related keywords
        for kw in _PROFILE_KEYWORDS:
            if kw in lower:
                return True

        # Also accept when the coordinator explicitly requested profile via extra
        if ctx.extra.get("require_profile"):
            return True

        # Accept tone/expertise override signals in *any* query — the profile
        # agent enriches context like the conversation agent does.
        _ensure_profile()
        from anora_core.profile.adaptation import (
            detect_expertise_override,
            detect_tone_override,
        )
        if detect_tone_override(text):
            return True
        if detect_expertise_override(text):
            return True

        # Tone detection (implicit from message style, not explicit override)
        from anora_core.profile.adaptation import detect_tone
        if detect_tone(text):
            return True

        # Profile update patterns ("set my expertise to …" etc.)
        if (_SET_EXPERTISE_RE.search(text) or _SET_TONE_RE.search(text)
                or _SET_LANGUAGE_RE.search(text)):
            return True

        # Accept when stored profile has customised preferences (enrichment)
        if self._profile_store:
            try:
                profile = self._profile_store.get_or_create(self._user_id)
                if (profile.tone_preference != "casual"
                        or profile.expertise_level != "intermediate"
                        or profile.language_usage_counts):
                    return True
            except Exception:
                pass

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Determine which profile operations are needed."""
        _ensure_profile()
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        from anora_core.profile.adaptation import (
            detect_expertise_override,
            detect_tone,
            detect_tone_override,
        )

        # 1. Tone override (explicit request like "be formal")
        tone_override = detect_tone_override(text)
        if tone_override:
            plan[_PLAN_TONE_OVERRIDE] = tone_override
        else:
            # Tone detection (implicit from message style)
            tone_signal = detect_tone(text)
            if tone_signal:
                plan[_PLAN_TONE_DETECT] = tone_signal

        # 2. Expertise override (per-query "explain simply" etc.)
        expertise_override = detect_expertise_override(text)
        if expertise_override:
            plan[_PLAN_EXPERTISE_OVERRIDE] = expertise_override

        # 3. Language tracking (always, when a language is known)
        if ctx.language:
            plan[_PLAN_LANGUAGE_TRACK] = ctx.language

        # 4. Profile read request
        if any(kw in lower for kw in (
            "my profile", "my preferences", "my settings",
            "show profile", "show preferences",
            "what do you know about me",
            "mijn profiel", "mijn voorkeuren", "mijn instellingen",
            "mon profil", "mes préférences", "mes paramètres",
        )):
            plan[_PLAN_PROFILE_READ] = True

        # 5. Language query ("what language am I using?")
        if any(kw in lower for kw in (
            "what language am i", "which language am i",
            "what is my language", "my language setting",
            "welke taal gebruik ik", "wat is mijn taal",
            "quelle langue est", "quelle est ma langue",
        )):
            plan[_PLAN_LANGUAGE_QUERY] = True

        # 6. Explicit profile updates
        update_fields: Dict[str, str] = {}
        m = _SET_EXPERTISE_RE.search(text)
        if m:
            # Pick the first non-None group
            value = next((g for g in m.groups() if g), None)
            if value:
                update_fields["expertise_level"] = _normalize_expertise(value)
        m = _SET_TONE_RE.search(text)
        if m:
            value = next((g for g in m.groups() if g), None)
            if value:
                update_fields["tone_preference"] = _normalize_tone(value)
        m = _SET_LANGUAGE_RE.search(text)
        if m:
            value = next((g for g in m.groups() if g), None)
            if value:
                update_fields["preferred_language"] = _normalize_language(value)
        if update_fields:
            plan[_PLAN_PROFILE_UPDATE] = update_fields

        return plan

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Run profile adaptation and return enriched context.

        The result ``data`` dict carries structured fields:
        - ``effective_tone``: resolved tone for this query
        - ``effective_expertise``: resolved expertise for this query
        - ``language_switched``: new default language if auto-switch happened
        - ``profile_snapshot``: full profile data (on profile read)
        - ``profile_updated``: dict of fields that were updated
        """
        _ensure_profile()
        plan = plan or {}
        sources: List[str] = []
        data: Dict[str, Any] = {}
        body_parts: List[str] = []

        from anora_core.profile.adaptation import (
            record_language_usage,
            record_tone_signal,
        )

        profile_store = self._profile_store

        # -- Tone adaptation -----------------------------------------------
        tone_override = plan.get(_PLAN_TONE_OVERRIDE)
        tone_signal = plan.get(_PLAN_TONE_DETECT)

        if tone_override:
            data["effective_tone"] = tone_override
            sources.append("tone-override")
            body_parts.append(f"Your tone has been set to {tone_override}.")
            if profile_store:
                record_tone_signal(profile_store, self._user_id, tone_override)
        elif tone_signal:
            data["effective_tone"] = tone_signal
            sources.append("tone-detect")
            if profile_store:
                switched = record_tone_signal(
                    profile_store, self._user_id, tone_signal,
                )
                if switched:
                    body_parts.append(f"Your tone has been updated to {switched}.")
                    self._audit_fn({
                        "type": "tone_auto_switch",
                        "new_tone": switched,
                    })
        else:
            # Fall back to stored preference
            if profile_store:
                profile = profile_store.get_or_create(self._user_id)
                data["effective_tone"] = profile.tone_preference or None

        # -- Expertise adaptation ------------------------------------------
        expertise_override = plan.get(_PLAN_EXPERTISE_OVERRIDE)
        if expertise_override:
            data["effective_expertise"] = expertise_override
            sources.append("expertise-override")
            body_parts.append(f"Your expertise level has been set to {expertise_override}.")
        else:
            if profile_store:
                profile = profile_store.get_or_create(self._user_id)
                data["effective_expertise"] = (
                    profile.expertise_level or "intermediate"
                )
            else:
                data["effective_expertise"] = "intermediate"

        # -- Language tracking ---------------------------------------------
        tracked_lang = plan.get(_PLAN_LANGUAGE_TRACK)
        if tracked_lang and profile_store:
            try:
                switched = record_language_usage(
                    profile_store, self._user_id, tracked_lang,
                )
                if switched:
                    data["language_switched"] = switched
                    sources.append("language-switch")
                    body_parts.append(
                        f"Your preferred language has been switched to {switched}."
                    )
                    self._audit_fn({
                        "type": "language_auto_switch",
                        "new_default": switched,
                    })
            except Exception as exc:
                _log.warning("Language tracking failed: %s", exc)

        # -- Language query ------------------------------------------------
        if plan.get(_PLAN_LANGUAGE_QUERY) and profile_store:
            profile = profile_store.get_or_create(self._user_id)
            lang = (profile.preferred_language or "english").title()
            sources.append("language-query")
            body_parts.append(f"You are currently using {lang}.")

        # -- Profile read --------------------------------------------------
        if plan.get(_PLAN_PROFILE_READ) and profile_store:
            from dataclasses import asdict
            profile = profile_store.get_or_create(self._user_id)
            snapshot = asdict(profile)
            data["profile_snapshot"] = snapshot
            sources.append("profile-read")
            body_parts.append(self._format_profile_summary(snapshot))

        # -- Profile update -------------------------------------------------
        update_fields = plan.get(_PLAN_PROFILE_UPDATE)
        if update_fields and profile_store:
            profile = profile_store.get_or_create(self._user_id)
            updated: Dict[str, str] = {}
            for field_name, value in update_fields.items():
                if hasattr(profile, field_name):
                    old = getattr(profile, field_name)
                    setattr(profile, field_name, value)
                    updated[field_name] = value
                    body_parts.append(
                        _format_update_message(field_name, value)
                    )
            if updated:
                profile_store.save_profile(profile)
                data["profile_updated"] = updated
                sources.append("profile-update")
                self._audit_fn({
                    "type": "profile_update",
                    "fields": updated,
                    "user_id": self._user_id,
                })

        # -- Result --------------------------------------------------------
        if not body_parts:
            return AgentResult.success(
                "",
                confidence=0.5,
                sources=sources,
                data=data,
            )

        body = "\n".join(body_parts)
        confidence = min(0.95, 0.4 + 0.15 * len(sources))
        return AgentResult.success(
            body,
            confidence=confidence,
            sources=sources,
            data=data,
        )

    # ------------------------------------------------------------------
    # Lifecycle: run (override for default enrichment)
    # ------------------------------------------------------------------

    def run(self, ctx: AgentContext) -> AgentResult:
        """Full lifecycle with default enrichment on declined results."""
        result = super().run(ctx)
        # Always provide default expertise metadata so downstream agents
        # can adapt even when the profile agent declined the query.
        if "effective_expertise" not in result.data:
            if self._profile_store:
                try:
                    profile = self._profile_store.get_or_create(self._user_id)
                    result.data["effective_expertise"] = (
                        profile.expertise_level or "intermediate"
                    )
                except Exception:
                    result.data["effective_expertise"] = "intermediate"
            else:
                result.data["effective_expertise"] = "intermediate"
        return result

    # ------------------------------------------------------------------
    # Explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        if result.status == AgentStatus.DECLINED:
            return f"[{self.name}] declined"
        if result.status == AgentStatus.ERROR:
            return f"[{self.name}] error: {result.error_message}"
        parts = []
        if result.data.get("effective_tone"):
            parts.append(f"tone={result.data['effective_tone']}")
        if result.data.get("effective_expertise"):
            parts.append(f"expertise={result.data['effective_expertise']}")
        if result.data.get("language_switched"):
            parts.append(f"lang→{result.data['language_switched']}")
        if result.data.get("profile_updated"):
            fields = ", ".join(result.data["profile_updated"].keys())
            parts.append(f"updated: {fields}")
        if result.data.get("profile_snapshot"):
            parts.append("profile read")
        detail = ", ".join(parts) if parts else "no adaptation needed"
        return f"[{self.name}] {detail}"

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_profile_summary(snapshot: Dict[str, Any]) -> str:
        """Format a human-readable profile summary."""
        lines = ["Your profile:"]
        if snapshot.get("preferred_language"):
            lines.append(f"  Language: {snapshot['preferred_language']}")
        if snapshot.get("expertise_level"):
            lines.append(f"  Expertise: {snapshot['expertise_level']}")
        if snapshot.get("tone_preference"):
            lines.append(f"  Tone: {snapshot['tone_preference']}")
        if snapshot.get("region"):
            lines.append(f"  Region: {snapshot['region']}")
        if snapshot.get("top_topics"):
            lines.append(f"  Topics: {', '.join(snapshot['top_topics'])}")
        lang_counts = snapshot.get("language_usage_counts", {})
        if lang_counts:
            parts = [f"{k}: {v}" for k, v in sorted(
                lang_counts.items(), key=lambda x: -x[1],
            )]
            lines.append(f"  Language usage: {', '.join(parts)}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Response formatting helpers
# ---------------------------------------------------------------------------

def _format_update_message(field_name: str, value: str) -> str:
    """Return a user-friendly update confirmation message."""
    if field_name == "tone_preference":
        return f"Your tone has been set to {value}."
    if field_name == "expertise_level":
        return f"Your expertise level has been set to {value}."
    if field_name == "preferred_language":
        return f"Your preferred language has been set to {value.title()}."
    return f"Your {field_name.replace('_', ' ')} has been set to {value}."


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def _normalize_expertise(value: str) -> str:
    """Map multilingual expertise values to canonical English names."""
    mapping = {
        "beginner": "beginner", "débutant": "beginner",
        "intermediate": "intermediate", "intermédiaire": "intermediate",
        "expert": "expert", "advanced": "expert",
        "gevorderd": "expert", "avancé": "expert",
    }
    return mapping.get(value.lower(), "intermediate")


def _normalize_tone(value: str) -> str:
    """Map multilingual tone values to canonical English names.

    Supported tones: formal, casual, friendly, brief.
    """
    mapping = {
        "formal": "formal", "formeel": "formal", "formel": "formal",
        "casual": "casual", "informeel": "casual",
        "informel": "casual", "décontracté": "casual",
        "friendly": "friendly", "vriendelijk": "friendly",
        "brief": "brief", "beknopt": "brief", "kort": "brief",
        "concis": "brief", "bref": "brief",
    }
    return mapping.get(value.lower(), "casual")


def _normalize_language(value: str) -> str:
    """Map multilingual language names to canonical names."""
    mapping = {
        "english": "english", "anglais": "english", "engels": "english",
        "dutch": "dutch", "néerlandais": "dutch", "nederlands": "dutch",
        "french": "french", "français": "french", "frans": "french",
    }
    return mapping.get(value.lower(), value.lower())
