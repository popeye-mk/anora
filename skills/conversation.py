"""Conversation skills: history, repeat, language."""

from anora_core.workflow.approval import conversation_get
from anora_core.memory import memory_set_many
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_history(args, speaker):
    del args, speaker
    rt = _rt()
    history = conversation_get()
    if not history:
        return rt.CommandResult(True, rt.localized_text("no_conversation_history"))
    recent = history[-10:]
    lines = [f"Recent conversation ({len(recent)} of {len(history)} turns):"]
    for entry in recent:
        lines.append(f"[{entry['role']}] {entry['text']}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_repeat(args, speaker):
    del args, speaker
    rt = _rt()
    history = conversation_get()
    for entry in reversed(history):
        if entry.get("role") == "assistant":
            return rt.CommandResult(True, entry.get("text", rt.localized_text("nothing_to_repeat")))
    return rt.CommandResult(True, rt.localized_text("nothing_to_repeat"))


def skill_language(args, speaker):
    rt = _rt()
    requested = rt.resolve_language_name(args)
    if not (args or "").strip():
        if rt._active_ctx().typed_input:
            profile = rt.get_language_profile(str(rt.CFG.get("typed_language", "english")))
            return rt.CommandResult(True, rt.localized_text("current_language", label=profile["display"]))
        profile = rt.get_language_profile()
        return rt.CommandResult(True, rt.localized_text("current_language", label=profile["display"]))
    if not requested:
        supported = ", ".join(p["display"] for p in SUPPORTED_SPEECH_LANGUAGES.values())
        return rt.CommandResult(False, rt.localized_text("unsupported_language", supported=supported))
    if rt._active_ctx().typed_input:
        resolved = rt.resolve_language_name(str(SUPPORTED_SPEECH_LANGUAGES[requested]["display"])) or requested
        rt.CFG["typed_language"] = resolved
        profile = rt.get_language_profile(resolved)
        rt.audit({"type": "typed_language_changed", "language": resolved})
    else:
        profile = rt.set_speech_language(requested)
        if rt.CFG.get("sync_typed_language_with_speech", True):
            resolved = rt.resolve_language_name(str(profile["display"])) or requested
            rt.CFG["typed_language"] = resolved
            rt.audit({"type": "typed_language_synced", "language": resolved, "source": "speech_language"})
        new_language_name = rt.resolve_language_name(str(profile["display"])) or "english"
        feedback_messages = {
            "dutch": "Spraaktaal ingesteld op Nederlands.",
            "french": "Langue vocale réglee sur le français.",
            "english": "Speech language set to English.",
        }
        speaker.speak(feedback_messages.get(new_language_name, feedback_messages["english"]))
    memory_set_many(
        {
            "preferred_speech_language": rt.CFG["speech_language"],
            "preferred_typed_language": rt.CFG["typed_language"],
        },
        triggered_by="language_preference_updated",
        refresh_semantic_index=False,
    )
    return rt.CommandResult(True, rt.localized_text("language_changed", label=profile["display"]))


def skill_set_tone(args, speaker):
    """Set the user's preferred conversation tone (formal/casual/friendly)."""
    del speaker
    rt = _rt()
    tone = (args or "").strip().lower()
    if not tone:
        return rt.CommandResult(False, "Use: set tone <formal|casual|friendly>")
    # Normalize common tone values
    _TONE_MAP = {
        "formal": "formal", "formeel": "formal", "formel": "formal",
        "casual": "casual", "informeel": "casual", "décontracté": "casual",
        "decontracte": "casual",
        "friendly": "friendly", "vriendelijk": "friendly", "amical": "friendly",
        "professional": "professional", "professioneel": "professional",
        "professionnel": "professional",
    }
    normalized = _TONE_MAP.get(tone, tone)
    try:
        from anora_core.profile.store import UserProfileStore
        store = UserProfileStore()
        profile = store.get_or_create("default")
        profile.tone_preference = normalized
        store.save_profile(profile)
    except Exception:
        pass
    return rt.CommandResult(True, f"Your tone has been set to {normalized}.")


def skill_set_expertise(args, speaker):
    """Set the user's expertise level (beginner/intermediate/expert)."""
    del speaker
    rt = _rt()
    level = (args or "").strip().lower()
    if not level:
        return rt.CommandResult(False, "Use: set expertise <beginner|intermediate|expert>")
    _EXPERTISE_MAP = {
        "beginner": "beginner", "beginner": "beginner",
        "débutant": "beginner", "debutant": "beginner",
        "intermediate": "intermediate", "gemiddeld": "intermediate",
        "intermédiaire": "intermediate", "intermediaire": "intermediate",
        "expert": "expert", "gevorderd": "expert",
        "advanced": "expert", "avancé": "expert", "avance": "expert",
    }
    normalized = _EXPERTISE_MAP.get(level, level)
    try:
        from anora_core.profile.store import UserProfileStore
        store = UserProfileStore()
        profile = store.get_or_create("default")
        profile.expertise_level = normalized
        store.save_profile(profile)
    except Exception:
        pass
    return rt.CommandResult(True, f"Your expertise level has been set to {normalized}.")


SKILLS = [
    {
        "name": "history",
        "fn": skill_history,
        "aliases": [
            "conversation", "conversation history", "what did we talk about", "recent chat",
            "check history", "show history", "history",
            "show me our conversation history",
            # NL
            "gespreksgeschiedenis", "toon de gespreksgeschiedenis",
            "toon gespreksgeschiedenis", "wat hebben we besproken",
            "gesprek", "recente chat",
            # FR
            "historique de conversation", "historique conversation",
            "montre-moi l'historique de conversation",
            "montre-moi l'historique", "de quoi avons-nous parlé",
        ],
    },
    {
        "name": "repeat",
        "fn": skill_repeat,
        "aliases": [
            "say that again", "repeat that", "what did you say", "say the last thing again",
            "tell me more", "what else", "again",
            "can you repeat that",
            # NL
            "zeg dat nog eens", "herhaal dat", "herhaal",
            "kan je dat herhalen", "wat zei je",
            "zeg het nog eens", "nog eens",
            # FR
            "répète", "répète ça", "repete", "repete ca",
            "peux-tu répéter", "peux tu repeter",
            "qu'est-ce que tu as dit", "redis-moi",
        ],
    },
    {
        "name": "language",
        "fn": skill_language,
        "aliases": [
            "speech language", "set language", "change language", "current language",
            "switch language", "set speech language",
            # NL
            "taal", "spraaktaal", "verander taal", "huidige taal",
            "wissel van taal", "stel taal in",
            # FR
            "langue", "langue vocale", "change la langue", "langue actuelle",
            "changer de langue", "définir la langue",
        ],
    },
    {
        "name": "set_tone",
        "fn": skill_set_tone,
        "aliases": [
            "set my tone", "set tone", "change my tone", "change tone",
            "be formal", "be casual", "be friendly",
            "formal mode", "casual mode", "formal tone", "casual tone",
            "speak formally", "speak casually",
            # NL
            "stel mijn toon in", "verander mijn toon", "stel toon in",
            "wees formeel", "wees informeel", "wees vriendelijk",
            # FR
            "règle mon ton", "change mon ton", "régle mon ton",
            "sois formel", "sois décontracté", "sois amical",
        ],
    },
    {
        "name": "set_expertise",
        "fn": skill_set_expertise,
        "aliases": [
            "set my expertise", "set expertise", "change my expertise",
            "change expertise", "set my expertise level",
            "expert mode", "beginner mode", "eli5",
            # NOTE: phrase aliases like "in simple terms" / "explain simply"
            # were removed — they fuzzy-hijacked real questions such as
            # "Explain quantum entanglement in simple terms" into mode-setting.
            # NL
            "stel mijn expertise in", "verander mijn expertise",
            "voor een beginner",
            # FR
            "règle mon expertise", "change mon expertise",
            "pour un débutant",
            "explication technique", "donne des détails",
        ],
    },
]
