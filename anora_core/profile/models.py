"""User profile dataclasses and models.

Moved from anora_extensions.py in Phase 0B.3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class UserProfile:
    """Persistent user profile"""
    user_id: str
    preferred_language: str = "en"
    topic_interests: List[str] = field(default_factory=list)
    region: Optional[str] = None  # "flanders", "wallonia", "brussels"
    expertise_level: str = "intermediate"  # beginner / intermediate / expert
    tone_preference: str = "casual"  # formal / casual
    top_topics: List[str] = field(default_factory=list)
    language_usage_counts: Dict[str, int] = field(default_factory=dict)
