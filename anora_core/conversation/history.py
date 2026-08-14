"""Conversation history primitives.

Holds ConversationTurn dataclass — the basic unit of a conversation exchange.
Moved from anora_extensions.py in Phase 0B.2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class ConversationTurn:
    """Single exchange in conversation"""
    timestamp: str
    user_text: str
    bot_response: str
    intent: str
    language: str
    topic_interests: List[str] = field(default_factory=list)
