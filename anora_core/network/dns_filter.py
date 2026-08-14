"""DNS filter engine — block or allow domains based on blocklists and an allowlist.

Wraps :mod:`anora_core.network.blocklists` with an allowlist layer and
runtime add/remove operations.  Pure logic — no DNS server or sockets.

Supports per-user **filtering profiles** (parental controls) via
:class:`DNSFilterProfile`.  Each profile selects which blocklist
categories apply and optional time-based rules.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Pattern, Set

from anora_core.network.blocklists import (
    is_blocked_by_regex,
    is_regex_blocklist,
    load_blocklist,
    load_regex_blocklist,
)

logger = logging.getLogger(__name__)


# ── Profile data structures ──────────────────────────────────────────


@dataclass
class TimeRule:
    """A time-based blocking rule within a profile.

    Parameters
    ----------
    categories:
        Blocklist categories this rule applies to (e.g. ``["adult", "ads"]``).
        An empty list means *all* profile categories.
    days:
        Weekday numbers when the rule is active (0=Monday … 6=Sunday).
        An empty list means *every day*.
    start_time:
        Start of the blocking window as ``"HH:MM"`` (24-hour).
    end_time:
        End of the blocking window as ``"HH:MM"`` (24-hour).
    """

    categories: List[str] = field(default_factory=list)
    days: List[int] = field(default_factory=list)
    start_time: str = "00:00"
    end_time: str = "23:59"

    def is_active(self, now: datetime | None = None) -> bool:
        """Return ``True`` if this time rule is currently active."""
        now = now or datetime.now()
        if self.days and now.weekday() not in self.days:
            return False
        try:
            sh, sm = (int(x) for x in self.start_time.split(":"))
            eh, em = (int(x) for x in self.end_time.split(":"))
        except (ValueError, AttributeError):
            return True  # malformed → always active (safe default)
        start_min = sh * 60 + sm
        end_min = eh * 60 + em
        cur_min = now.hour * 60 + now.minute
        if start_min <= end_min:
            return start_min <= cur_min <= end_min
        # Wraps midnight, e.g. 22:00 → 06:00
        return cur_min >= start_min or cur_min <= end_min

    def to_dict(self) -> dict:
        return {
            "categories": self.categories,
            "days": self.days,
            "start_time": self.start_time,
            "end_time": self.end_time,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TimeRule":
        return cls(
            categories=data.get("categories", []),
            days=data.get("days", []),
            start_time=data.get("start_time", "00:00"),
            end_time=data.get("end_time", "23:59"),
        )


@dataclass
class DNSFilterProfile:
    """A per-user DNS filtering profile for parental controls.

    Parameters
    ----------
    name:
        Profile identifier (e.g. ``"child"``).
    blocklist_categories:
        Which blocklist categories this profile enforces
        (e.g. ``["adult", "ads", "malware"]``).
    time_rules:
        Optional time-based rules that restrict *when* certain categories
        are blocked (e.g. block gaming after 21:00 on school nights).
    """

    name: str
    blocklist_categories: List[str] = field(default_factory=list)
    time_rules: List[TimeRule] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "blocklist_categories": self.blocklist_categories,
            "time_rules": [r.to_dict() for r in self.time_rules],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "DNSFilterProfile":
        return cls(
            name=data.get("name", ""),
            blocklist_categories=data.get("blocklist_categories", []),
            time_rules=[
                TimeRule.from_dict(r)
                for r in data.get("time_rules", [])
            ],
        )


class DNSProfileManager:
    """Load, save, and manage :class:`DNSFilterProfile` objects.

    Profiles are persisted to a single JSON file.
    """

    def __init__(self, profiles_path: str) -> None:
        self._path = profiles_path
        self._profiles: Dict[str, DNSFilterProfile] = {}
        self._load()

    # ── CRUD ─────────────────────────────────────────────────────────

    def add_profile(self, profile: DNSFilterProfile) -> None:
        """Add or replace a profile."""
        self._profiles[profile.name] = profile
        self._save()

    def get_profile(self, name: str) -> DNSFilterProfile | None:
        """Return profile by *name*, or ``None``."""
        return self._profiles.get(name)

    def remove_profile(self, name: str) -> bool:
        """Remove a profile.  Returns ``True`` if it existed."""
        if name in self._profiles:
            del self._profiles[name]
            self._save()
            return True
        return False

    def list_profiles(self) -> List[DNSFilterProfile]:
        """Return all profiles sorted by name."""
        return sorted(self._profiles.values(), key=lambda p: p.name)

    # ── Persistence ──────────────────────────────────────────────────

    def _load(self) -> None:
        if not os.path.isfile(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            for entry in data.get("profiles", []):
                p = DNSFilterProfile.from_dict(entry)
                if p.name:
                    self._profiles[p.name] = p
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load profiles from %s: %s", self._path, exc)

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        tmp = self._path + ".tmp"
        payload = {
            "profiles": [p.to_dict() for p in self.list_profiles()]
        }
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self._path)


class DNSFilter:
    """Domain-level filter backed by category blocklists and an allowlist.

    Parameters
    ----------
    blocklists:
        Mapping of *category → set-of-domains* (e.g. loaded via
        :func:`~anora_core.network.blocklists.load_blocklist`).
    allowlist:
        Domains that must **never** be blocked, even if they appear in a
        blocklist.  Takes precedence over every blocklist.
    allowlist_path:
        Optional file path for persisting the allowlist.  When given,
        :meth:`save_allowlist` writes to this path and the constructor
        loads from it if the file exists.
    custom_blocklist_path:
        Optional file path for persisting runtime-added blocked domains.
        When given, :meth:`save_custom_blocklist` writes to this path
        and the constructor loads from it if the file exists.
    """

    def __init__(
        self,
        blocklists: Dict[str, Set[str]] | None = None,
        allowlist: Iterable[str] | None = None,
        *,
        regex_blocklists: Dict[str, List[Pattern[str]]] | None = None,
        allowlist_path: str | None = None,
        custom_blocklist_path: str | None = None,
    ) -> None:
        self._blocklists: Dict[str, Set[str]] = dict(blocklists or {})
        self._regex_blocklists: Dict[str, List[Pattern[str]]] = dict(regex_blocklists or {})
        self._allowlist: Set[str] = {d.lower().strip().rstrip(".") for d in (allowlist or [])}
        self._allowlist_path = allowlist_path
        self._custom_blocklist_path = custom_blocklist_path

        # Load persisted allowlist if available.
        if allowlist_path and os.path.isfile(allowlist_path):
            self._allowlist.update(self._load_domain_file(allowlist_path))

        # Load persisted custom blocklist if available.
        if custom_blocklist_path and os.path.isfile(custom_blocklist_path):
            custom = self._load_domain_file(custom_blocklist_path)
            if custom:
                self._blocklists.setdefault("custom", set()).update(custom)

    # ── Public query ─────────────────────────────────────────────────

    def should_block(self, domain: str, *, profile: DNSFilterProfile | None = None, now: datetime | None = None) -> bool:
        """Return ``True`` if *domain* should be blocked.

        Resolution order:

        1. If the domain (or any parent) is on the **allowlist** → allow.
        2. If a *profile* is given, only the profile's categories are
           checked (respecting any active time rules).
        3. If no profile, **all** blocklist categories are checked.
        4. Otherwise → allow.
        """
        domain = self._normalise(domain)
        if not domain:
            return False

        parts = domain.split(".")
        for i in range(len(parts)):
            candidate = ".".join(parts[i:])
            if candidate in self._allowlist:
                return False

        if profile is not None:
            return self._check_profile(domain, parts, profile, now)

        for i in range(len(parts)):
            candidate = ".".join(parts[i:])
            for bl in self._blocklists.values():
                if candidate in bl:
                    return True

        # Check regex blocklists.
        if self._regex_blocklists and is_blocked_by_regex(domain, self._regex_blocklists):
            return True

        return False

    def _check_profile(
        self,
        domain: str,
        parts: list[str],
        profile: DNSFilterProfile,
        now: datetime | None,
    ) -> bool:
        """Check *domain* against a filtering profile."""
        # Determine which categories are active right now.
        active_cats = set(profile.blocklist_categories)

        # Time rules can ADD categories that only apply during certain windows.
        for rule in profile.time_rules:
            if rule.is_active(now):
                rule_cats = rule.categories or list(profile.blocklist_categories)
                active_cats.update(rule_cats)

        for i in range(len(parts)):
            candidate = ".".join(parts[i:])
            for cat in active_cats:
                bl = self._blocklists.get(cat)
                if bl and candidate in bl:
                    return True

        # Check regex blocklists for active categories.
        for cat in active_cats:
            rbl = self._regex_blocklists.get(cat)
            if rbl and is_blocked_by_regex(domain, {cat: rbl}):
                return True
        return False

    # ── Allowlist management ─────────────────────────────────────────

    def add_to_allowlist(self, domain: str) -> None:
        """Add *domain* to the allowlist (takes precedence over blocklists)."""
        domain = self._normalise(domain)
        if domain:
            self._allowlist.add(domain)
            logger.info("Allowlisted domain: %s", domain)

    def remove_from_allowlist(self, domain: str) -> None:
        """Remove *domain* from the allowlist."""
        domain = self._normalise(domain)
        self._allowlist.discard(domain)

    @property
    def allowlist(self) -> Set[str]:
        """Return a copy of the current allowlist."""
        return set(self._allowlist)

    # ── Blocklist management ─────────────────────────────────────────

    def add_to_blocklist(self, domain: str, category: str = "custom") -> None:
        """Add *domain* to the blocklist under *category*."""
        domain = self._normalise(domain)
        if domain:
            self._blocklists.setdefault(category, set()).add(domain)
            logger.info("Blocked domain: %s (category=%s)", domain, category)

    def remove_from_blocklist(self, domain: str, category: str | None = None) -> None:
        """Remove *domain* from the specified category or all categories."""
        domain = self._normalise(domain)
        if category:
            bl = self._blocklists.get(category)
            if bl:
                bl.discard(domain)
        else:
            for bl in self._blocklists.values():
                bl.discard(domain)

    @property
    def blocklists(self) -> Dict[str, Set[str]]:
        """Return a shallow copy of the blocklist mapping."""
        return {k: set(v) for k, v in self._blocklists.items()}

    @property
    def regex_blocklists(self) -> Dict[str, List[Pattern[str]]]:
        """Return a shallow copy of the regex blocklist mapping."""
        return {k: list(v) for k, v in self._regex_blocklists.items()}

    @property
    def categories(self) -> list[str]:
        """Return the list of loaded blocklist category names."""
        return sorted(self._blocklists.keys())

    def total_blocked_domains(self) -> int:
        """Return the number of unique domains across all blocklists."""
        all_domains: Set[str] = set()
        for bl in self._blocklists.values():
            all_domains.update(bl)
        return len(all_domains)

    # ── Persistence ──────────────────────────────────────────────────

    def save_allowlist(self, path: str | None = None) -> None:
        """Persist the allowlist to *path* (or the configured path)."""
        path = path or self._allowlist_path
        if not path:
            raise ValueError("No allowlist path configured")
        self._save_domain_file(path, self._allowlist)

    def save_custom_blocklist(self, path: str | None = None) -> None:
        """Persist the custom blocklist to *path* (or the configured path)."""
        path = path or self._custom_blocklist_path
        if not path:
            raise ValueError("No custom blocklist path configured")
        custom = self._blocklists.get("custom", set())
        self._save_domain_file(path, custom)

    # ── Loading from directory ───────────────────────────────────────

    @classmethod
    def from_directory(
        cls,
        blocklist_dir: str,
        *,
        allowlist_path: str | None = None,
        custom_blocklist_path: str | None = None,
        categories: Iterable[str] | None = None,
    ) -> "DNSFilter":
        """Create a :class:`DNSFilter` by loading ``.txt`` files from a directory.

        Each ``.txt`` file becomes a category (filename without extension).
        If *categories* is given, only those categories are loaded.
        """
        loaded: Dict[str, Set[str]] = {}
        loaded_regex: Dict[str, List[Pattern[str]]] = {}
        if os.path.isdir(blocklist_dir):
            for fname in os.listdir(blocklist_dir):
                if not fname.endswith(".txt"):
                    continue
                cat = fname[:-4]
                if categories and cat not in categories:
                    continue
                fpath = os.path.join(blocklist_dir, fname)
                if is_regex_blocklist(fpath):
                    loaded_regex[cat] = load_regex_blocklist(fpath)
                else:
                    loaded[cat] = load_blocklist(fpath)
        return cls(
            loaded,
            regex_blocklists=loaded_regex,
            allowlist_path=allowlist_path,
            custom_blocklist_path=custom_blocklist_path,
        )

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _normalise(domain: str) -> str:
        return domain.lower().strip().rstrip(".")

    @staticmethod
    def _load_domain_file(path: str) -> Set[str]:
        domains: Set[str] = set()
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                d = line.strip()
                if d and not d.startswith("#"):
                    domains.add(d.lower())
        return domains

    @staticmethod
    def _save_domain_file(path: str, domains: Set[str]) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for d in sorted(domains):
                fh.write(d + "\n")
        os.replace(tmp, path)
