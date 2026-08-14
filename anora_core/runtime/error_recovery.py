"""Error recovery — clarification handling for unclear intents."""

from __future__ import annotations

from typing import Dict, List, Optional


class ErrorRecovery:
    """Handle unclear intents with clarification questions"""

    CLARIFICATION_TEMPLATES = {
        "en": {
            "low_confidence": "I'm not entirely sure. Are you asking about {topic}?",
            "multiple_topics": "I found multiple matches. Are you interested in: {topics}?",
            "fallback_help": "I didn't understand that. Can you ask about: doctor, tax, municipality, transport, or housing?",
            "rephrase": "Could you rephrase that? For example: 'How do I register my address?' or 'I need tax help.'",
        },
        "nl": {
            "low_confidence": "Ik ben niet helemaal zeker. Vraag je naar {topic}?",
            "multiple_topics": "Ik vond meerdere overeenkomsten. Ben je geïnteresseerd in: {topics}?",
            "fallback_help": "Ik begrijp dat niet. Stel een vraag over: dokter, belasting, gemeente, vervoer of huizen?",
            "rephrase": "Kunt u het anders formuleren? Bijvoorbeeld: 'Hoe registreer ik mijn adres?' of 'Ik heb hulp nodig bij belasting.'",
        },
        "fr": {
            "low_confidence": "Je ne suis pas tout à fait sûr. Demandez-vous à propos de {topic}?",
            "multiple_topics": "J'ai trouvé plusieurs correspondances. Êtes-vous intéressé par: {topics}?",
            "fallback_help": "Je n'ai pas compris. Posez une question sur: médecin, impôts, commune, transport ou logement?",
            "rephrase": "Pourriez-vous reformuler? Par exemple: 'Comment m'enregistrer?' ou 'J'ai besoin d'aide fiscale.'",
        },
    }

    @staticmethod
    def clarify_intent(detected_intent: str, confidence: float, language: str,
                       alternatives: Optional[List[str]] = None) -> str:
        """Generate clarification question based on confidence"""

        templates = ErrorRecovery.CLARIFICATION_TEMPLATES.get(language, ErrorRecovery.CLARIFICATION_TEMPLATES["en"])

        if confidence < 0.3:
            if alternatives:
                topics = ", ".join(alternatives[:3])
                return templates["multiple_topics"].format(topics=topics)
            return templates["rephrase"]
        elif confidence < 0.6:
            return templates["low_confidence"].format(topic=detected_intent)
        else:
            return templates["fallback_help"]

    @staticmethod
    def suggest_correction(user_text: str, detected_intent: str, language: str) -> str:
        """Suggest correction for recognized patterns"""
        corrections = {
            "en": f"Did you mean to ask about {detected_intent}?",
            "nl": f"Bedoelde je een vraag over {detected_intent}?",
            "fr": f"Vouliez-vous demander à propos de {detected_intent}?",
        }
        return corrections.get(language, corrections["en"])
