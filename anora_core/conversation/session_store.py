"""Session memory persistence.

Holds SessionMemory (multi-turn conversation context tracker) and
SessionMemoryStore (disk-backed session persistence).
Moved from anora_extensions.py in Phase 0B.2.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime

from anora_core.conversation.history import ConversationTurn


# ---------------------------------------------------------------------------
# Topic keyword map — maps canonical topic names to detection keywords.
# Keywords are matched against the lowercased user text.
# ---------------------------------------------------------------------------

TOPIC_KEYWORDS: Dict[str, List[str]] = {
    "taxes": [
        "tax", "taxes", "belasting", "belastingen", "impot", "impôt",
        "fiscal", "fiscaal", "tax-on-web", "myminfin", "aangifte",
        "declaration", "filing", "income tax", "btw", "vat", "tva",
    ],
    "weather": [
        "weather", "weer", "météo", "meteo", "forecast", "temperature",
        "rain", "regen", "pluie", "wind", "sunny", "cloudy",
    ],
    "transport": [
        "transport", "vervoer", "train", "trein", "bus", "tram", "metro",
        "nmbs", "sncb", "de lijn", "tec", "stib", "mivb", "villo",
    ],
    "healthcare": [
        "doctor", "dokter", "médecin", "medecin", "health", "gezondheid",
        "santé", "sante", "hospital", "ziekenhuis", "hôpital", "hopital",
        "mutuality", "mutualiteit", "mutualité", "pharmacy", "apotheek",
        "pharmacie",
    ],
    "municipality": [
        "municipality", "gemeente", "commune", "registration", "inschrijving",
        "address", "adres", "adresse", "id card", "identiteitskaart",
        "birth certificate", "marriage",
    ],
    "holidays": [
        "holiday", "holidays", "feestdag", "feestdagen", "vacances",
        "congé", "conge", "vacation", "school holiday", "public holiday",
    ],
    "ebox": [
        "ebox", "e-box", "myebox", "digital mailbox", "brievenbus",
    ],
    "housing": [
        "housing", "house", "apartment", "rent", "huur", "wonen",
        "logement", "loyer", "immobilier", "property",
    ],
    "employment": [
        "job", "work", "employment", "werk", "baan", "travail", "emploi",
        "vdab", "actiris", "forem", "unemployment", "werkloosheid",
    ],
    "immigration": [
        "immigration", "visa", "residence permit", "verblijfsvergunning",
        "séjour", "sejour", "dofi", "alien",
    ],
    "cybersecurity": [
        "phishing", "scam", "hack", "malware", "cyber", "safeonweb",
        "virus", "ransomware", "fraud", "fraude",
    ],
}


def detect_topic(text: str) -> Optional[str]:
    """Detect a topic from *text* using keyword matching.

    Returns the canonical topic name or ``None`` when no topic is
    confidently detected.  Keywords are matched on word boundaries so
    that e.g. "rain" does not fire inside "train".
    """
    lowered = (text or "").strip().lower()
    if not lowered:
        return None

    best_topic: Optional[str] = None
    best_hits = 0

    for topic, keywords in TOPIC_KEYWORDS.items():
        hits = sum(
            1 for kw in keywords
            if re.search(r'\b' + re.escape(kw) + r'\b', lowered)
        )
        if hits > best_hits:
            best_hits = hits
            best_topic = topic

    return best_topic


class SessionMemory:
    """Track multi-turn conversation context"""

    def __init__(self, user_id: str, max_turns: int = 10):
        self.user_id = user_id
        self.max_turns = max_turns
        self.turns: List[ConversationTurn] = []
        self.current_topic: Optional[str] = None
        self.context_stack: List[Dict] = []  # Stack of conversation contexts

    def add_turn(self, user_text: str, bot_response: str, intent: str,
                 language: str, topics: Optional[List[str]] = None) -> None:
        """Record a conversation turn with automatic topic tracking.

        When the user text contains clear topic keywords the topic is
        updated.  Otherwise the previous topic is inherited so that
        follow-up questions like "what's the deadline?" keep the topic
        established by the prior turn.
        """
        detected = detect_topic(user_text)
        if detected is not None:
            self.current_topic = detected
        # else: keep self.current_topic from the previous turn (inherit)

        turn = ConversationTurn(
            timestamp=datetime.now().isoformat(),
            user_text=user_text,
            bot_response=bot_response,
            intent=intent,
            language=language,
            topic_interests=topics or []
        )

        self.turns.append(turn)
        if len(self.turns) > self.max_turns:
            self.turns.pop(0)

    def get_context(self) -> Dict:
        """Get current conversation context"""
        if not self.turns:
            return {}

        recent = self.turns[-3:] if len(self.turns) >= 3 else self.turns
        intents = [t.intent for t in recent]

        return {
            "last_intent": self.turns[-1].intent if self.turns else None,
            "recent_topics": intents,
            "current_topic": self.current_topic,
            "last_language": self.turns[-1].language if self.turns else "en",
            "turn_count": len(self.turns),
        }

    def is_continuation(self, new_intent: str) -> bool:
        """Check if new intent is continuation of current topic"""
        if not self.current_topic:
            return False

        # Same topic or related topics (e.g., "tax" and "tax_company")
        return (new_intent == self.current_topic or
                self.current_topic in new_intent or
                new_intent in self.current_topic)

    def push_context(self, context: Dict) -> None:
        """Push context for sub-conversations (e.g., drill-down on tax details)"""
        self.context_stack.append(context)

    def pop_context(self) -> Optional[Dict]:
        """Pop context to return to previous conversation level"""
        return self.context_stack.pop() if self.context_stack else None

    def clear(self) -> None:
        """Clear session memory"""
        self.turns.clear()
        self.context_stack.clear()
        self.current_topic = None

    def export_history(self) -> Dict:
        """Export conversation history as JSON-serializable dict"""
        return {
            "user_id": self.user_id,
            "turns": [asdict(t) for t in self.turns],
            "current_topic": self.current_topic,
        }


class SessionMemoryStore:
    """Persist session memories to disk"""

    def __init__(self, base_path: str = "session_memories"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(exist_ok=True)
        self._sessions: Dict[str, SessionMemory] = {}

    def get_or_create(self, user_id: str, max_turns: int = 10) -> SessionMemory:
        """Get or create a session for user"""
        if user_id not in self._sessions:
            self._sessions[user_id] = SessionMemory(user_id, max_turns)
            self.load(user_id)
        return self._sessions[user_id]

    def save(self, user_id: str) -> None:
        """Persist session to disk"""
        if user_id not in self._sessions:
            return

        session_file = self.base_path / f"{user_id}.json"
        history = self._sessions[user_id].export_history()
        session_file.write_text(
            json.dumps(history, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

    def load(self, user_id: str) -> None:
        """Load session from disk"""
        session_file = self.base_path / f"{user_id}.json"

        if not session_file.exists():
            return

        try:
            data = json.loads(session_file.read_text(encoding="utf-8"))
            session = SessionMemory(user_id)

            for turn_data in data.get("turns", []):
                turn = ConversationTurn(
                    timestamp=turn_data["timestamp"],
                    user_text=turn_data["user_text"],
                    bot_response=turn_data["bot_response"],
                    intent=turn_data["intent"],
                    language=turn_data["language"],
                    topic_interests=turn_data.get("topic_interests", [])
                )
                session.turns.append(turn)

            session.current_topic = data.get("current_topic")
            self._sessions[user_id] = session
        except Exception as e:
            print(f"Error loading session for {user_id}: {e}")

    def clear_session(self, user_id: str) -> None:
        """Clear session from memory and disk"""
        if user_id in self._sessions:
            self._sessions[user_id].clear()

        session_file = self.base_path / f"{user_id}.json"
        if session_file.exists():
            session_file.unlink()
