"""Scam awareness tips — curated safety tips in EN/NL/FR.

Provides rotating tips for daily briefings and on-demand skill access.
Also includes the "second opinion" prompt system that encourages users
to consult their guardian before proceeding with risky actions.
"""

import logging
import random
from typing import Dict, List, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tip library — 20+ per language, Belgian focus
# ---------------------------------------------------------------------------

TIPS: Dict[str, List[str]] = {
    "en": [
        "A real bank will never ask for your PIN by phone or email.",
        "If someone says 'don't tell your family', that's a red flag.",
        "Gift cards are not a valid payment method for bills or fines.",
        "Check the URL carefully — kbc.be vs kbc-secure.xyz are very different.",
        "When in doubt, hang up and call the official number yourself.",
        "Legitimate companies never ask you to install remote access software.",
        "If an offer sounds too good to be true, it probably is.",
        "Never share your itsme PIN or confirmation code with anyone.",
        "The police will never call you to ask for money or bank details.",
        "Be suspicious of unexpected emails about packages you didn't order.",
        "Scammers create urgency — 'act now or lose your account' is a trick.",
        "Always verify the sender's email address, not just the display name.",
        "Your bank will never send you a link to 'verify' your account.",
        "If someone pressures you to keep a transaction secret, it's a scam.",
        "Report suspicious messages to verdacht@safeonweb.be.",
        "Two-factor authentication protects your accounts — enable it everywhere.",
        "Scammers can spoof phone numbers to look like your bank is calling.",
        "Never give remote access to your computer to someone who called you.",
        "Check safeonweb.be regularly for the latest scam warnings in Belgium.",
        "If you're unsure about a message, ask someone you trust before acting.",
        "Legitimate lottery winnings don't require upfront payment.",
        "Be careful with QR codes from unknown sources — they can lead to phishing sites.",
    ],
    "nl": [
        "Een echte bank vraagt nooit uw PIN via telefoon of e-mail.",
        "Als iemand zegt 'vertel het niet aan je familie', is dat een alarmsignaal.",
        "Cadeaubonnen zijn geen geldig betaalmiddel voor rekeningen of boetes.",
        "Controleer de URL goed — kbc.be vs kbc-secure.xyz zijn heel verschillend.",
        "Bij twijfel: hang op en bel zelf het officiële nummer.",
        "Legitieme bedrijven vragen nooit om software voor toegang op afstand te installeren.",
        "Als een aanbod te mooi klinkt om waar te zijn, is het dat waarschijnlijk ook.",
        "Deel nooit uw itsme-PIN of bevestigingscode met iemand.",
        "De politie belt u nooit om geld of bankgegevens te vragen.",
        "Wees achterdochtig bij onverwachte e-mails over pakjes die u niet besteld hebt.",
        "Oplichters creëren urgentie — 'handel nu of verlies uw account' is een truc.",
        "Controleer altijd het e-mailadres van de afzender, niet alleen de weergavenaam.",
        "Uw bank stuurt u nooit een link om uw account te 'verifiëren'.",
        "Als iemand u onder druk zet om een transactie geheim te houden, is het oplichting.",
        "Meld verdachte berichten aan verdacht@safeonweb.be.",
        "Tweefactorauthenticatie beschermt uw accounts — schakel het overal in.",
        "Oplichters kunnen telefoonnummers vervalsen zodat het lijkt alsof uw bank belt.",
        "Geef nooit toegang op afstand tot uw computer aan iemand die u belt.",
        "Bezoek regelmatig safeonweb.be voor de laatste waarschuwingen over oplichting.",
        "Als u twijfelt over een bericht, vraag iemand die u vertrouwt voordat u handelt.",
    ],
    "fr": [
        "Une vraie banque ne demandera jamais votre PIN par téléphone ou e-mail.",
        "Si quelqu'un dit 'ne le dites pas à votre famille', c'est un signal d'alarme.",
        "Les cartes cadeaux ne sont pas un moyen de paiement valide pour les factures.",
        "Vérifiez bien l'URL — kbc.be vs kbc-secure.xyz sont très différents.",
        "En cas de doute, raccrochez et appelez vous-même le numéro officiel.",
        "Les entreprises légitimes ne demandent jamais d'installer un logiciel d'accès à distance.",
        "Si une offre semble trop belle pour être vraie, c'est probablement le cas.",
        "Ne partagez jamais votre PIN itsme ou code de confirmation avec quiconque.",
        "La police ne vous appellera jamais pour demander de l'argent ou des coordonnées bancaires.",
        "Méfiez-vous des e-mails inattendus concernant des colis que vous n'avez pas commandés.",
        "Les escrocs créent l'urgence — 'agissez maintenant ou perdez votre compte' est un piège.",
        "Vérifiez toujours l'adresse e-mail de l'expéditeur, pas seulement le nom affiché.",
        "Votre banque ne vous enverra jamais un lien pour 'vérifier' votre compte.",
        "Si quelqu'un vous presse de garder une transaction secrète, c'est une arnaque.",
        "Signalez les messages suspects à suspect@safeonweb.be.",
        "L'authentification à deux facteurs protège vos comptes — activez-la partout.",
        "Les escrocs peuvent usurper des numéros de téléphone pour imiter votre banque.",
        "Ne donnez jamais l'accès à distance à votre ordinateur à quelqu'un qui vous appelle.",
        "Consultez régulièrement safeonweb.be pour les dernières alertes d'arnaque en Belgique.",
        "Si vous n'êtes pas sûr d'un message, demandez à quelqu'un de confiance avant d'agir.",
    ],
}

# Track last tip index per language to avoid immediate repeats
_last_tip_index: Dict[str, int] = {}


def get_scam_tip(language: str = "en") -> str:
    """Return a scam awareness tip, rotating to avoid immediate repeats.

    Parameters
    ----------
    language : str
        Language code: ``"en"``, ``"nl"``, or ``"fr"``.

    Returns
    -------
    str
        A safety tip in the requested language.
    """
    lang = language.lower()[:2]
    if lang not in TIPS:
        lang = "en"

    tips = TIPS[lang]
    last = _last_tip_index.get(lang, -1)

    # Pick a random tip that's not the same as last time
    available = list(range(len(tips)))
    if last in available and len(available) > 1:
        available.remove(last)

    idx = random.choice(available)
    _last_tip_index[lang] = idx

    return tips[idx]


def get_all_tips(language: str = "en") -> List[str]:
    """Return all tips for a language."""
    lang = language.lower()[:2]
    return list(TIPS.get(lang, TIPS["en"]))


# ---------------------------------------------------------------------------
# E++4.3 — "Second opinion" prompt system
# ---------------------------------------------------------------------------

def get_second_opinion_prompt(
    language: str = "en",
    guardian_name: Optional[str] = None,
) -> str:
    """Generate a 'second opinion' prompt after a scam warning.

    Parameters
    ----------
    language : str
        Language code.
    guardian_name : str, optional
        Name of the guardian. If provided, offers to contact them.

    Returns
    -------
    str
        The prompt text.
    """
    lang = language.lower()[:2]

    if guardian_name:
        prompts = {
            "en": (
                f"Would you like me to ask {guardian_name} for a second opinion "
                f"before you proceed?"
            ),
            "nl": (
                f"Wilt u dat ik {guardian_name} om een tweede mening vraag "
                f"voordat u verdergaat?"
            ),
            "fr": (
                f"Voulez-vous que je demande l'avis de {guardian_name} "
                f"avant de continuer?"
            ),
        }
    else:
        prompts = {
            "en": (
                "Would you like to call someone you trust to discuss "
                "this first? Taking a moment to think is always smart."
            ),
            "nl": (
                "Wilt u eerst iemand bellen die u vertrouwt om dit te bespreken? "
                "Even nadenken is altijd slim."
            ),
            "fr": (
                "Voulez-vous d'abord appeler quelqu'un en qui vous avez confiance "
                "pour en discuter? Prendre un moment pour réfléchir est toujours sage."
            ),
        }

    return prompts.get(lang, prompts["en"])
