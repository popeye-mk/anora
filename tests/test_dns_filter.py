"""Tests for anora_core.network.dns_filter — DNS filter engine (pure logic)."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime

import pytest

from anora_core.network.dns_filter import (
    DNSFilter,
    DNSFilterProfile,
    DNSProfileManager,
    TimeRule,
)


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture()
def ads_set() -> set[str]:
    return {"ads.example.com", "tracker.example.com", "banner.ad.net"}


@pytest.fixture()
def malware_set() -> set[str]:
    return {"malware.evil.org", "phish.bad.com", "evil.example.com"}


@pytest.fixture()
def blocklists(ads_set, malware_set) -> dict[str, set[str]]:
    return {"ads": ads_set, "malware": malware_set}


@pytest.fixture()
def dns_filter(blocklists) -> DNSFilter:
    return DNSFilter(blocklists)


# ── Constructor ──────────────────────────────────────────────────────


class TestConstruction:
    """DNSFilter construction and defaults."""

    def test_empty_filter(self):
        f = DNSFilter()
        assert f.total_blocked_domains() == 0
        assert f.allowlist == set()
        assert f.categories == []

    def test_from_blocklists(self, blocklists):
        f = DNSFilter(blocklists)
        assert f.total_blocked_domains() == 6
        assert sorted(f.categories) == ["ads", "malware"]

    def test_initial_allowlist(self, blocklists):
        f = DNSFilter(blocklists, allowlist=["safe.example.com"])
        assert "safe.example.com" in f.allowlist

    def test_allowlist_normalised(self):
        f = DNSFilter(allowlist=["  SAFE.Example.COM.  "])
        assert "safe.example.com" in f.allowlist

    def test_none_blocklists_ok(self):
        f = DNSFilter(None)
        assert f.total_blocked_domains() == 0


# ── should_block — basic ─────────────────────────────────────────────


class TestShouldBlockBasic:
    """Basic should_block behaviour."""

    def test_blocked_domain(self, dns_filter):
        assert dns_filter.should_block("ads.example.com") is True

    def test_unblocked_domain(self, dns_filter):
        assert dns_filter.should_block("safe.example.com") is False

    def test_empty_domain(self, dns_filter):
        assert dns_filter.should_block("") is False

    def test_case_insensitive(self, dns_filter):
        assert dns_filter.should_block("ADS.EXAMPLE.COM") is True

    def test_trailing_dot_stripped(self, dns_filter):
        assert dns_filter.should_block("ads.example.com.") is True

    def test_whitespace_stripped(self, dns_filter):
        assert dns_filter.should_block("  ads.example.com  ") is True

    def test_different_category(self, dns_filter):
        assert dns_filter.should_block("malware.evil.org") is True

    def test_unknown_domain(self, dns_filter):
        assert dns_filter.should_block("google.com") is False


# ── should_block — subdomain matching ────────────────────────────────


class TestSubdomainMatching:
    """Subdomain matching: blocking a parent blocks children."""

    def test_subdomain_of_blocked(self, dns_filter):
        # evil.example.com is blocked → sub.evil.example.com also blocked
        assert dns_filter.should_block("sub.evil.example.com") is True

    def test_deep_subdomain(self, dns_filter):
        assert dns_filter.should_block("a.b.c.ads.example.com") is True

    def test_partial_match_not_blocked(self, dns_filter):
        # "example.com" is NOT in the blocklist, only subdomains are
        assert dns_filter.should_block("example.com") is False

    def test_sibling_not_blocked(self, dns_filter):
        # ads.example.com blocked, but other.example.com is not
        assert dns_filter.should_block("other.example.com") is False


# ── should_block — allowlist precedence ──────────────────────────────


class TestAllowlistPrecedence:
    """Allowlist always wins over blocklists."""

    def test_allowlisted_domain_not_blocked(self, blocklists):
        f = DNSFilter(blocklists, allowlist=["ads.example.com"])
        assert f.should_block("ads.example.com") is False

    def test_allowlisted_parent_allows_subdomain(self, blocklists):
        f = DNSFilter(blocklists, allowlist=["evil.example.com"])
        assert f.should_block("sub.evil.example.com") is False

    def test_allowlist_does_not_affect_other_domains(self, blocklists):
        f = DNSFilter(blocklists, allowlist=["ads.example.com"])
        # Other blocked domains still blocked
        assert f.should_block("malware.evil.org") is True

    def test_allowlist_subdomain_specific(self, blocklists):
        # Allowlisting sub.ads.example.com does NOT allowlist ads.example.com
        f = DNSFilter(blocklists, allowlist=["sub.ads.example.com"])
        assert f.should_block("ads.example.com") is True
        assert f.should_block("sub.ads.example.com") is False


# ── add_to_allowlist / remove_from_allowlist ─────────────────────────


class TestAllowlistManagement:
    """Runtime allowlist add/remove."""

    def test_add_to_allowlist(self, dns_filter):
        dns_filter.add_to_allowlist("ads.example.com")
        assert dns_filter.should_block("ads.example.com") is False

    def test_remove_from_allowlist(self, dns_filter):
        dns_filter.add_to_allowlist("ads.example.com")
        dns_filter.remove_from_allowlist("ads.example.com")
        assert dns_filter.should_block("ads.example.com") is True

    def test_remove_nonexistent_ok(self, dns_filter):
        dns_filter.remove_from_allowlist("never.added.com")  # no error

    def test_add_normalises_domain(self, dns_filter):
        dns_filter.add_to_allowlist("  ADS.EXAMPLE.COM.  ")
        assert "ads.example.com" in dns_filter.allowlist

    def test_add_empty_domain_ignored(self, dns_filter):
        before = len(dns_filter.allowlist)
        dns_filter.add_to_allowlist("")
        assert len(dns_filter.allowlist) == before


# ── add_to_blocklist / remove_from_blocklist ─────────────────────────


class TestBlocklistManagement:
    """Runtime blocklist add/remove."""

    def test_add_to_blocklist_default_category(self, dns_filter):
        dns_filter.add_to_blocklist("new.bad.com")
        assert dns_filter.should_block("new.bad.com") is True
        assert "custom" in dns_filter.categories

    def test_add_to_blocklist_named_category(self, dns_filter):
        dns_filter.add_to_blocklist("scam.site.com", category="phishing")
        assert dns_filter.should_block("scam.site.com") is True
        assert "phishing" in dns_filter.categories

    def test_remove_from_blocklist_specific_category(self, dns_filter):
        dns_filter.remove_from_blocklist("ads.example.com", category="ads")
        assert dns_filter.should_block("ads.example.com") is False

    def test_remove_from_blocklist_all_categories(self, dns_filter):
        # Add to two categories
        dns_filter.add_to_blocklist("cross.domain.com", category="ads")
        dns_filter.add_to_blocklist("cross.domain.com", category="malware")
        dns_filter.remove_from_blocklist("cross.domain.com")
        assert dns_filter.should_block("cross.domain.com") is False

    def test_remove_nonexistent_ok(self, dns_filter):
        dns_filter.remove_from_blocklist("never.blocked.com")  # no error

    def test_add_normalises_domain(self, dns_filter):
        dns_filter.add_to_blocklist("  BAD.SITE.COM.  ")
        assert dns_filter.should_block("bad.site.com") is True

    def test_add_empty_domain_ignored(self, dns_filter):
        before = dns_filter.total_blocked_domains()
        dns_filter.add_to_blocklist("")
        assert dns_filter.total_blocked_domains() == before


# ── Properties ───────────────────────────────────────────────────────


class TestProperties:
    """Properties return copies (not mutable references)."""

    def test_allowlist_returns_copy(self, dns_filter):
        dns_filter.add_to_allowlist("safe.com")
        al = dns_filter.allowlist
        al.add("hack.com")
        assert "hack.com" not in dns_filter.allowlist

    def test_blocklists_returns_copy(self, dns_filter):
        bl = dns_filter.blocklists
        bl["ads"].add("injected.com")
        assert "injected.com" not in dns_filter.blocklists["ads"]

    def test_categories_sorted(self, dns_filter):
        assert dns_filter.categories == ["ads", "malware"]

    def test_total_blocked_domains(self, blocklists):
        f = DNSFilter(blocklists)
        assert f.total_blocked_domains() == 6

    def test_total_with_overlap(self):
        f = DNSFilter({
            "a": {"dup.com", "unique-a.com"},
            "b": {"dup.com", "unique-b.com"},
        })
        # dup.com counted once
        assert f.total_blocked_domains() == 3


# ── Persistence ──────────────────────────────────────────────────────


class TestPersistence:
    """Save and reload allowlist / custom blocklist."""

    def test_save_and_load_allowlist(self, tmp_path):
        al_path = str(tmp_path / "allowlist.txt")
        f = DNSFilter(allowlist_path=al_path)
        f.add_to_allowlist("safe.example.com")
        f.add_to_allowlist("also.safe.org")
        f.save_allowlist()

        # Reload
        f2 = DNSFilter(allowlist_path=al_path)
        assert f2.allowlist == {"safe.example.com", "also.safe.org"}

    def test_save_allowlist_explicit_path(self, tmp_path):
        path = str(tmp_path / "al.txt")
        f = DNSFilter()
        f.add_to_allowlist("one.com")
        f.save_allowlist(path)
        assert os.path.isfile(path)

    def test_save_allowlist_no_path_raises(self):
        f = DNSFilter()
        with pytest.raises(ValueError, match="No allowlist path"):
            f.save_allowlist()

    def test_save_and_load_custom_blocklist(self, tmp_path):
        cb_path = str(tmp_path / "custom.txt")
        f = DNSFilter(custom_blocklist_path=cb_path)
        f.add_to_blocklist("bad1.com")
        f.add_to_blocklist("bad2.com")
        f.save_custom_blocklist()

        f2 = DNSFilter(custom_blocklist_path=cb_path)
        assert f2.should_block("bad1.com") is True
        assert f2.should_block("bad2.com") is True

    def test_save_custom_blocklist_no_path_raises(self):
        f = DNSFilter()
        with pytest.raises(ValueError, match="No custom blocklist path"):
            f.save_custom_blocklist()

    def test_missing_files_ignored_on_load(self, tmp_path):
        # Nonexistent paths → no error, empty state
        f = DNSFilter(
            allowlist_path=str(tmp_path / "nope_al.txt"),
            custom_blocklist_path=str(tmp_path / "nope_cb.txt"),
        )
        assert f.allowlist == set()
        assert f.total_blocked_domains() == 0

    def test_atomic_write(self, tmp_path):
        al_path = str(tmp_path / "allowlist.txt")
        f = DNSFilter(allowlist_path=al_path)
        f.add_to_allowlist("one.com")
        f.save_allowlist()
        # No .tmp file left behind
        assert not os.path.exists(al_path + ".tmp")


# ── from_directory ───────────────────────────────────────────────────


class TestFromDirectory:
    """Load blocklists from a directory of .txt files."""

    def _write_blocklist(self, tmp_path, name: str, domains: list[str]):
        path = tmp_path / f"{name}.txt"
        path.write_text("\n".join(domains) + "\n", encoding="utf-8")

    def test_load_all_categories(self, tmp_path):
        self._write_blocklist(tmp_path, "ads", ["ad1.com", "ad2.com"])
        self._write_blocklist(tmp_path, "malware", ["mal.com"])
        f = DNSFilter.from_directory(str(tmp_path))
        assert sorted(f.categories) == ["ads", "malware"]
        assert f.total_blocked_domains() == 3

    def test_filter_categories(self, tmp_path):
        self._write_blocklist(tmp_path, "ads", ["ad1.com"])
        self._write_blocklist(tmp_path, "malware", ["mal.com"])
        self._write_blocklist(tmp_path, "adult", ["adult.com"])
        f = DNSFilter.from_directory(str(tmp_path), categories=["ads", "malware"])
        assert sorted(f.categories) == ["ads", "malware"]
        assert f.should_block("adult.com") is False

    def test_nonexistent_directory(self, tmp_path):
        f = DNSFilter.from_directory(str(tmp_path / "nope"))
        assert f.total_blocked_domains() == 0

    def test_non_txt_files_ignored(self, tmp_path):
        self._write_blocklist(tmp_path, "ads", ["ad.com"])
        (tmp_path / "readme.md").write_text("ignore me", encoding="utf-8")
        f = DNSFilter.from_directory(str(tmp_path))
        assert f.categories == ["ads"]

    def test_with_allowlist_path(self, tmp_path):
        self._write_blocklist(tmp_path, "ads", ["ad.com"])
        al_path = str(tmp_path / "allowlist.txt")
        f = DNSFilter.from_directory(str(tmp_path), allowlist_path=al_path)
        f.add_to_allowlist("ad.com")
        f.save_allowlist()

        f2 = DNSFilter.from_directory(str(tmp_path), allowlist_path=al_path)
        assert f2.should_block("ad.com") is False

    def test_with_custom_blocklist_path(self, tmp_path):
        cb_path = str(tmp_path / "custom.txt")
        f = DNSFilter.from_directory(str(tmp_path), custom_blocklist_path=cb_path)
        f.add_to_blocklist("runtime.bad.com")
        f.save_custom_blocklist()

        f2 = DNSFilter.from_directory(str(tmp_path), custom_blocklist_path=cb_path)
        assert f2.should_block("runtime.bad.com") is True


# ── Edge cases ───────────────────────────────────────────────────────


class TestEdgeCases:
    """Edge-case and boundary tests."""

    def test_single_label_domain_not_blocked(self):
        f = DNSFilter({"a": {"com"}})
        # "com" alone is a TLD — should still match if explicitly listed
        assert f.should_block("com") is True

    def test_block_tld_blocks_everything_under_it(self):
        f = DNSFilter({"a": {"com"}})
        assert f.should_block("example.com") is True
        assert f.should_block("sub.example.com") is True

    def test_allow_tld_overrides_block_tld(self):
        f = DNSFilter({"a": {"com"}}, allowlist=["com"])
        assert f.should_block("example.com") is False

    def test_very_long_domain(self):
        long_domain = "a." * 100 + "example.com"
        f = DNSFilter({"a": {"example.com"}})
        assert f.should_block(long_domain) is True

    def test_domain_with_only_dots(self):
        f = DNSFilter()
        assert f.should_block("...") is False

    def test_numeric_domain(self):
        f = DNSFilter({"a": {"192.168.1.1"}})
        assert f.should_block("192.168.1.1") is True


# ══════════════════════════════════════════════════════════════════════
# Profile / parental controls tests
# ══════════════════════════════════════════════════════════════════════


# ── TimeRule ─────────────────────────────────────────────────────────


class TestTimeRule:
    """TimeRule activation logic."""

    def test_always_active_defaults(self):
        rule = TimeRule()
        assert rule.is_active() is True

    def test_active_within_window(self):
        rule = TimeRule(start_time="08:00", end_time="22:00")
        noon = datetime(2026, 4, 6, 12, 0)  # Monday
        assert rule.is_active(noon) is True

    def test_inactive_outside_window(self):
        rule = TimeRule(start_time="08:00", end_time="22:00")
        late = datetime(2026, 4, 6, 23, 30)
        assert rule.is_active(late) is False

    def test_midnight_wrap(self):
        rule = TimeRule(start_time="22:00", end_time="06:00")
        midnight = datetime(2026, 4, 6, 0, 30)
        assert rule.is_active(midnight) is True
        evening = datetime(2026, 4, 6, 23, 0)
        assert rule.is_active(evening) is True
        afternoon = datetime(2026, 4, 6, 14, 0)
        assert rule.is_active(afternoon) is False

    def test_weekday_filter_active(self):
        rule = TimeRule(days=[0, 1, 2, 3, 4])  # Mon-Fri
        monday = datetime(2026, 4, 6, 12, 0)  # Monday
        assert rule.is_active(monday) is True

    def test_weekday_filter_inactive(self):
        rule = TimeRule(days=[0, 1, 2, 3, 4])  # Mon-Fri
        saturday = datetime(2026, 4, 11, 12, 0)  # Saturday
        assert rule.is_active(saturday) is False

    def test_combined_day_and_time(self):
        rule = TimeRule(days=[0, 1, 2, 3, 4], start_time="21:00", end_time="23:59")
        mon_evening = datetime(2026, 4, 6, 21, 30)  # Monday evening
        assert rule.is_active(mon_evening) is True
        mon_morning = datetime(2026, 4, 6, 8, 0)  # Monday morning
        assert rule.is_active(mon_morning) is False

    def test_malformed_time_defaults_active(self):
        rule = TimeRule(start_time="bad", end_time="data")
        assert rule.is_active() is True

    def test_edge_exact_start(self):
        rule = TimeRule(start_time="10:00", end_time="12:00")
        exact = datetime(2026, 4, 6, 10, 0)
        assert rule.is_active(exact) is True

    def test_edge_exact_end(self):
        rule = TimeRule(start_time="10:00", end_time="12:00")
        exact = datetime(2026, 4, 6, 12, 0)
        assert rule.is_active(exact) is True

    def test_serialisation_roundtrip(self):
        rule = TimeRule(categories=["adult"], days=[5, 6], start_time="09:00", end_time="21:00")
        d = rule.to_dict()
        restored = TimeRule.from_dict(d)
        assert restored.categories == ["adult"]
        assert restored.days == [5, 6]
        assert restored.start_time == "09:00"
        assert restored.end_time == "21:00"

    def test_from_dict_defaults(self):
        rule = TimeRule.from_dict({})
        assert rule.categories == []
        assert rule.days == []
        assert rule.start_time == "00:00"
        assert rule.end_time == "23:59"


# ── DNSFilterProfile ─────────────────────────────────────────────────


class TestDNSFilterProfile:
    """DNSFilterProfile data class."""

    def test_create_profile(self):
        p = DNSFilterProfile(name="child", blocklist_categories=["adult", "malware"])
        assert p.name == "child"
        assert p.blocklist_categories == ["adult", "malware"]
        assert p.time_rules == []

    def test_profile_with_time_rules(self):
        rule = TimeRule(categories=["ads"], days=[0, 1, 2, 3, 4], start_time="21:00", end_time="23:59")
        p = DNSFilterProfile(name="teen", blocklist_categories=["malware"], time_rules=[rule])
        assert len(p.time_rules) == 1

    def test_serialisation_roundtrip(self):
        rule = TimeRule(categories=["ads"], days=[5], start_time="10:00", end_time="18:00")
        p = DNSFilterProfile(name="kid", blocklist_categories=["adult", "malware"], time_rules=[rule])
        d = p.to_dict()
        restored = DNSFilterProfile.from_dict(d)
        assert restored.name == "kid"
        assert restored.blocklist_categories == ["adult", "malware"]
        assert len(restored.time_rules) == 1
        assert restored.time_rules[0].days == [5]

    def test_from_dict_defaults(self):
        p = DNSFilterProfile.from_dict({})
        assert p.name == ""
        assert p.blocklist_categories == []
        assert p.time_rules == []


# ── DNSProfileManager ───────────────────────────────────────────────


class TestDNSProfileManager:
    """Profile CRUD + persistence."""

    def test_add_and_get_profile(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        profile = DNSFilterProfile(name="child", blocklist_categories=["adult"])
        mgr.add_profile(profile)
        assert mgr.get_profile("child") is not None
        assert mgr.get_profile("child").blocklist_categories == ["adult"]

    def test_get_nonexistent(self, tmp_path):
        mgr = DNSProfileManager(str(tmp_path / "profiles.json"))
        assert mgr.get_profile("nope") is None

    def test_remove_profile(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        mgr.add_profile(DNSFilterProfile(name="child", blocklist_categories=["adult"]))
        assert mgr.remove_profile("child") is True
        assert mgr.get_profile("child") is None

    def test_remove_nonexistent(self, tmp_path):
        mgr = DNSProfileManager(str(tmp_path / "profiles.json"))
        assert mgr.remove_profile("nope") is False

    def test_list_profiles_sorted(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        mgr.add_profile(DNSFilterProfile(name="teen"))
        mgr.add_profile(DNSFilterProfile(name="child"))
        mgr.add_profile(DNSFilterProfile(name="adult"))
        names = [p.name for p in mgr.list_profiles()]
        assert names == ["adult", "child", "teen"]

    def test_replace_profile(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        mgr.add_profile(DNSFilterProfile(name="child", blocklist_categories=["adult"]))
        mgr.add_profile(DNSFilterProfile(name="child", blocklist_categories=["adult", "ads"]))
        assert mgr.get_profile("child").blocklist_categories == ["adult", "ads"]

    def test_persistence_roundtrip(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        rule = TimeRule(categories=["ads"], days=[0], start_time="21:00", end_time="23:59")
        mgr.add_profile(DNSFilterProfile(name="child", blocklist_categories=["adult", "malware"], time_rules=[rule]))
        mgr.add_profile(DNSFilterProfile(name="teen", blocklist_categories=["malware"]))

        # Reload from disk
        mgr2 = DNSProfileManager(path)
        assert len(mgr2.list_profiles()) == 2
        child = mgr2.get_profile("child")
        assert child.blocklist_categories == ["adult", "malware"]
        assert len(child.time_rules) == 1

    def test_missing_file_ok(self, tmp_path):
        mgr = DNSProfileManager(str(tmp_path / "nope.json"))
        assert mgr.list_profiles() == []

    def test_corrupt_file_handled(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        with open(path, "w") as fh:
            fh.write("{{{bad json")
        mgr = DNSProfileManager(path)
        assert mgr.list_profiles() == []

    def test_atomic_write_no_tmp_left(self, tmp_path):
        path = str(tmp_path / "profiles.json")
        mgr = DNSProfileManager(path)
        mgr.add_profile(DNSFilterProfile(name="x"))
        assert not os.path.exists(path + ".tmp")


# ── should_block with profiles ───────────────────────────────────────


class TestShouldBlockWithProfile:
    """Profile-aware blocking in DNSFilter."""

    @pytest.fixture()
    def multi_cat_filter(self) -> DNSFilter:
        return DNSFilter({
            "ads": {"ad.example.com", "banner.ads.net"},
            "adult": {"adult.site.com", "xxx.example.com"},
            "malware": {"malware.evil.org"},
            "gaming": {"games.example.com", "steam.example.com"},
        })

    def test_profile_blocks_only_selected_categories(self, multi_cat_filter):
        profile = DNSFilterProfile(name="child", blocklist_categories=["adult", "malware"])
        assert multi_cat_filter.should_block("adult.site.com", profile=profile) is True
        assert multi_cat_filter.should_block("malware.evil.org", profile=profile) is True
        # ads not in profile → allowed
        assert multi_cat_filter.should_block("ad.example.com", profile=profile) is False

    def test_profile_empty_categories_blocks_nothing(self, multi_cat_filter):
        profile = DNSFilterProfile(name="open", blocklist_categories=[])
        assert multi_cat_filter.should_block("adult.site.com", profile=profile) is False
        assert multi_cat_filter.should_block("malware.evil.org", profile=profile) is False

    def test_profile_nonexistent_category_ignored(self, multi_cat_filter):
        profile = DNSFilterProfile(name="test", blocklist_categories=["nonexistent"])
        assert multi_cat_filter.should_block("ad.example.com", profile=profile) is False

    def test_profile_allowlist_still_overrides(self, multi_cat_filter):
        multi_cat_filter.add_to_allowlist("adult.site.com")
        profile = DNSFilterProfile(name="child", blocklist_categories=["adult"])
        assert multi_cat_filter.should_block("adult.site.com", profile=profile) is False

    def test_profile_subdomain_matching(self, multi_cat_filter):
        profile = DNSFilterProfile(name="child", blocklist_categories=["gaming"])
        assert multi_cat_filter.should_block("sub.games.example.com", profile=profile) is True

    def test_no_profile_blocks_all_categories(self, multi_cat_filter):
        # Without a profile, all categories are checked (existing behaviour)
        assert multi_cat_filter.should_block("ad.example.com") is True
        assert multi_cat_filter.should_block("adult.site.com") is True

    def test_time_rule_adds_category_when_active(self, multi_cat_filter):
        # Profile baseline: only malware. Time rule adds gaming in evening.
        rule = TimeRule(categories=["gaming"], start_time="21:00", end_time="23:59")
        profile = DNSFilterProfile(name="teen", blocklist_categories=["malware"], time_rules=[rule])

        evening = datetime(2026, 4, 6, 22, 0)
        morning = datetime(2026, 4, 6, 8, 0)

        # Evening: gaming blocked via time rule
        assert multi_cat_filter.should_block("games.example.com", profile=profile, now=evening) is True
        # Morning: gaming NOT blocked
        assert multi_cat_filter.should_block("games.example.com", profile=profile, now=morning) is False
        # Malware always blocked (baseline category)
        assert multi_cat_filter.should_block("malware.evil.org", profile=profile, now=morning) is True

    def test_time_rule_empty_categories_uses_profile_cats(self, multi_cat_filter):
        # Time rule with empty categories → applies to all profile categories
        rule = TimeRule(categories=[], start_time="21:00", end_time="23:59")
        profile = DNSFilterProfile(name="child", blocklist_categories=["adult"], time_rules=[rule])

        evening = datetime(2026, 4, 6, 22, 0)
        assert multi_cat_filter.should_block("adult.site.com", profile=profile, now=evening) is True

    def test_time_rule_weekday_restriction(self, multi_cat_filter):
        # Block gaming on school nights (Mon-Fri) after 21:00
        rule = TimeRule(categories=["gaming"], days=[0, 1, 2, 3, 4], start_time="21:00", end_time="23:59")
        profile = DNSFilterProfile(name="teen", blocklist_categories=["malware"], time_rules=[rule])

        # Monday 22:00 → gaming blocked
        mon_eve = datetime(2026, 4, 6, 22, 0)
        assert multi_cat_filter.should_block("games.example.com", profile=profile, now=mon_eve) is True

        # Saturday 22:00 → gaming allowed
        sat_eve = datetime(2026, 4, 11, 22, 0)
        assert multi_cat_filter.should_block("games.example.com", profile=profile, now=sat_eve) is False

    def test_multiple_time_rules(self, multi_cat_filter):
        rules = [
            TimeRule(categories=["gaming"], days=[0, 1, 2, 3, 4], start_time="21:00", end_time="23:59"),
            TimeRule(categories=["ads"], start_time="00:00", end_time="23:59"),  # always
        ]
        profile = DNSFilterProfile(name="kid", blocklist_categories=["malware"], time_rules=rules)

        noon = datetime(2026, 4, 6, 12, 0)
        # Ads blocked (always-active rule), malware blocked (baseline)
        assert multi_cat_filter.should_block("ad.example.com", profile=profile, now=noon) is True
        assert multi_cat_filter.should_block("malware.evil.org", profile=profile, now=noon) is True
        # Gaming NOT blocked at noon on Monday (only after 21:00)
        assert multi_cat_filter.should_block("games.example.com", profile=profile, now=noon) is False
