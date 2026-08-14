"""Static response localization tables and localize_response_message helper.

Extracted from anora.py to reduce its size.
"""
from __future__ import annotations
import re
from typing import Dict, List, Optional, Tuple


STATIC_RESPONSE_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "Say something.": {"dutch": "Zeg iets.", "french": "Dites quelque chose."},
    "Listening.": {"dutch": "Ik luister.", "french": "J'ecoute."},
    "Yes?": {"dutch": "Ja?", "french": "Oui ?"},
    "Cancelled.": {"dutch": "Geannuleerd.", "french": "Annule."},
    "Opened Wikipedia.": {"dutch": "Wikipedia geopend.", "french": "Wikipedia ouverte."},
    "Opening YouTube.": {"dutch": "YouTube openen.", "french": "Ouverture de YouTube."},
    "Opening Spotify.": {"dutch": "Spotify openen.", "french": "Ouverture de Spotify."},
    "Task added.": {"dutch": "Taak toegevoegd.", "french": "Tache ajoutee."},
    "Note saved.": {"dutch": "Notitie opgeslagen.", "french": "Note enregistree."},
    "Memory cleared.": {"dutch": "Geheugen gewist.", "french": "Memoire effacee."},
    "Volume increased.": {"dutch": "Volume verhoogd.", "french": "Volume augmente."},
    "Volume decreased.": {"dutch": "Volume verlaagd.", "french": "Volume baisse."},
    "System volume mute toggled.": {
        "dutch": "Systeemvolume dempen omgeschakeld.",
        "french": "Le mode muet du volume systeme a ete bascule.",
    },
    "Stopwatch started.": {"dutch": "Stopwatch gestart.", "french": "Chronometre demarre."},
    "Memory is empty.": {"dutch": "Het geheugen is leeg.", "french": "La memoire est vide."},
    "No pending items.": {"dutch": "Geen wachtende items.", "french": "Aucun element en attente."},
    "No notes.": {"dutch": "Geen notities.", "french": "Aucune note."},
    "No reminders.": {"dutch": "Geen herinneringen.", "french": "Aucun rappel."},
    "No conversation history yet.": {
        "dutch": "Nog geen gespreksgeschiedenis.",
        "french": "Pas encore d'historique de conversation.",
    },
    "I don't know that yet.": {"dutch": "Dat weet ik nog niet.", "french": "Je ne sais pas encore cela."},
    "Okay. (Try: Anora help)": {
        "dutch": "Oké. (Probeer: Anora help)",
        "french": "D'accord. (Essayez : Anora help)",
    },
    "Goodbye.": {"dutch": "Tot ziens.", "french": "Au revoir."},
    "Timer started.": {"dutch": "Timer gestart.", "french": "Minuterie démarrée."},
    "Timer stopped.": {"dutch": "Timer gestopt.", "french": "Minuterie arrêtée."},
    "Nothing to repeat yet.": {
        "dutch": "Nog niets om te herhalen.",
        "french": "Rien à répéter pour le moment.",
    },
    "No tasks.": {"dutch": "Geen taken.", "french": "Aucune tâche."},
    "No pending tasks.": {"dutch": "Geen openstaande taken.", "french": "Aucune tâche en attente."},
    "Voice output muted.": {"dutch": "Spraakuitvoer gedempt.", "french": "Sortie vocale désactivée."},
    "Voice output enabled.": {"dutch": "Spraakuitvoer ingeschakeld.", "french": "Sortie vocale activée."},
    "I'm not sure how to help with that.": {
        "dutch": "Ik weet niet goed hoe ik daarmee kan helpen.",
        "french": "Je ne suis pas sûr de pouvoir vous aider avec ça.",
    },
    "Sorry, I couldn't find an answer.": {
        "dutch": "Sorry, ik kon geen antwoord vinden.",
        "french": "Désolé, je n'ai pas trouvé de réponse.",
    },
    "Here you go.": {"dutch": "Alsjeblieft.", "french": "Voilà."},
    "Done.": {"dutch": "Klaar.", "french": "Terminé."},
    "Got it.": {"dutch": "Begrepen.", "french": "Compris."},
    "Saved.": {"dutch": "Opgeslagen.", "french": "Enregistré."},
    "Deleted.": {"dutch": "Verwijderd.", "french": "Supprimé."},
    "Reminder set.": {"dutch": "Herinnering ingesteld.", "french": "Rappel défini."},
    # Privacy / vault
    "Privacy audit complete. All checks passed.": {
        "dutch": "Privacy-audit voltooid. Alle controles geslaagd.",
        "french": "Audit de confidentialité terminé. Toutes les vérifications sont passées.",
    },
    "Your vault is empty. Use 'store my ...' to add documents.": {
        "dutch": "Je kluis is leeg. Gebruik 'bewaar mijn ...' om documenten toe te voegen.",
        "french": "Votre coffre est vide. Utilisez 'stocker mon ...' pour ajouter des documents.",
    },
    "Digital vault is not configured.": {
        "dutch": "De digitale kluis is niet geconfigureerd.",
        "french": "Le coffre-fort numérique n'est pas configuré.",
    },
    "Digital vault is not configured. Please set up encryption first.": {
        "dutch": "De digitale kluis is niet geconfigureerd. Stel eerst encryptie in.",
        "french": "Le coffre-fort numérique n'est pas configuré. Configurez d'abord le chiffrement.",
    },
}


STATIC_RESPONSE_PATTERNS: List[Tuple[re.Pattern, Dict[str, str]]] = [
    (re.compile(r"^Use: (.+)$"), {"dutch": "Gebruik: {0}", "french": "Utilisez : {0}"}),
    (re.compile(r"^Opening (.+)$"), {"dutch": "Openen: {0}", "french": "Ouverture : {0}"}),
    (
        re.compile(r"^Opened search for: (.+)$"),
        {"dutch": "Zoekopdracht geopend voor: {0}", "french": "Recherche ouverte pour : {0}"},
    ),
    (
        re.compile(r"^Searching YouTube for: (.+)$"),
        {"dutch": "YouTube doorzoeken naar: {0}", "french": "Recherche YouTube pour : {0}"},
    ),
    (
        re.compile(r"^Searching Spotify for: (.+)$"),
        {"dutch": "Spotify doorzoeken naar: {0}", "french": "Recherche Spotify pour : {0}"},
    ),
    (
        re.compile(r"^Current time: (.+)$"),
        {"dutch": "Huidige tijd: {0}", "french": "Heure actuelle : {0}"},
    ),
    (
        re.compile(r"^Today is (.+)$"),
        {"dutch": "Vandaag is het {0}", "french": "Nous sommes le {0}"},
    ),
    (
        re.compile(r"^No stopwatch running\. Say: (.+)$"),
        {"dutch": "Er loopt geen stopwatch. Zeg: {0}", "french": "Aucun chronometre en cours. Dites : {0}"},
    ),
    (
        re.compile(r"^Your public IP: (.+)$"),
        {"dutch": "Je publieke IP-adres: {0}", "french": "Votre adresse IP publique : {0}"},
    ),
    (
        re.compile(r"^Local IP: (.+)$"),
        {"dutch": "Lokaal IP-adres: {0}", "french": "Adresse IP locale : {0}"},
    ),
    (
        re.compile(r"^Stopwatch: (.+)$"),
        {"dutch": "Stopwatch: {0}", "french": "Chronomètre : {0}"},
    ),
    (
        re.compile(r"^Remembered: (.+)$"),
        {"dutch": "Onthouden: {0}", "french": "Mémorisé : {0}"},
    ),
    (
        re.compile(r"^Forgot: (.+)$"),
        {"dutch": "Vergeten: {0}", "french": "Oublié : {0}"},
    ),
    (
        re.compile(r"^Reminder set for (.+)$"),
        {"dutch": "Herinnering ingesteld voor {0}", "french": "Rappel défini pour {0}"},
    ),
    (
        re.compile(r"^Weather in (.+): (.+)$"),
        {"dutch": "Weer in {0}: {1}", "french": "Météo à {0} : {1}"},
    ),
    (
        re.compile(r"^Task done: (.+)$"),
        {"dutch": "Taak voltooid: {0}", "french": "Tâche terminée : {0}"},
    ),
    # Privacy / vault patterns
    (
        re.compile(r"^Fully local\. (\d+) bytes sent externally\. Blocklists (current|stale)\. Encryption: (on|off)\.$"),
        {"dutch": "Volledig lokaal. {0} bytes extern verzonden. Blokkeerlijsten {1}. Encryptie: {2}.", "french": "Entièrement local. {0} octets envoyés. Listes de blocage {1}. Chiffrement : {2}."},
    ),
    (
        re.compile(r"^No documents found matching '(.+)'\.$"),
        {"dutch": "Geen documenten gevonden voor '{0}'.", "french": "Aucun document trouvé pour '{0}'."},
    ),
    (
        re.compile(r"^No document matching '(.+)' found in your vault\.$"),
        {"dutch": "Geen document gevonden voor '{0}' in je kluis.", "french": "Aucun document correspondant à '{0}' dans votre coffre."},
    ),
    (
        re.compile(r"^Deleted '(.+)' from your vault\.$"),
        {"dutch": "'{0}' verwijderd uit je kluis.", "french": "'{0}' supprimé de votre coffre."},
    ),
    (
        re.compile(r"^Privacy audit complete\. (\d+) issue\(s\) found\.$"),
        {"dutch": "Privacy-audit voltooid. {0} probleem(en) gevonden.", "french": "Audit de confidentialité terminé. {0} problème(s) trouvé(s)."},
    ),
]


def localize_response_message(message: str, language_name: Optional[str]) -> str:
    """Translate a short templated response message to the target language."""
    # Lazy imports to avoid circular dependency.
    from languages.parser import (
        detect_language_by_markers as _detect,
    )
    from anora_core.knowledge.query import should_machine_translate_message, translate_text

    cleaned = (message or "").strip()

    # Use anora's wrapper which supplies SUPPORTED_SPEECH_LANGUAGES automatically.
    import anora as _anora
    response_language = _anora.resolve_language_name(language_name or "english") or "english"
    if not cleaned or response_language == "english":
        return message

    if _detect(cleaned) == response_language:
        return message

    exact = STATIC_RESPONSE_TRANSLATIONS.get(cleaned, {})
    if response_language in exact:
        return exact[response_language]

    for pattern, templates in STATIC_RESPONSE_PATTERNS:
        match = pattern.match(cleaned)
        if not match:
            continue
        template = templates.get(response_language)
        if template:
            return template.format(*match.groups())

    if should_machine_translate_message(cleaned):
        translated = translate_text(cleaned, response_language, source_language="english")
        if translated:
            return translated

    return message
