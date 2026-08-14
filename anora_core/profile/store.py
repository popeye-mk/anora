"""JSON-persisted user profile storage.

Moved from anora_extensions.py in Phase 0B.3.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Dict

from anora_core.profile.models import UserProfile


class UserProfileStore:
    """JSON-persisted user profile storage"""

    def __init__(self, path: str = "data/runtime/profiles.json"):
        self.path = Path(path)
        self._profiles: Dict[str, UserProfile] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            known = set(UserProfile.__dataclass_fields__)
            for uid, pdata in data.items():
                filtered = {k: v for k, v in pdata.items() if k in known}
                self._profiles[uid] = UserProfile(**filtered)
        except Exception:
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {uid: asdict(p) for uid, p in self._profiles.items()}
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def get_or_create(self, user_id: str) -> UserProfile:
        if user_id not in self._profiles:
            self._profiles[user_id] = UserProfile(user_id=user_id)
        return self._profiles[user_id]

    def save_profile(self, profile: UserProfile) -> None:
        self._profiles[profile.user_id] = profile
        self._save()
