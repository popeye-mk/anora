"""Tests for anora_core.network.blocklists — load, download, parse and query."""

from __future__ import annotations

import io
import os
import tarfile
import tempfile
from typing import Dict, Set
from unittest.mock import MagicMock, patch

import pytest

from anora_core.network.blocklists import (
    _parse_line,
    download_blocklist,
    is_blocked,
    is_blocked_by_regex,
    is_regex_blocklist,
    load_blocklist,
    load_regex_blocklist,
)


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture()
def tmp_dir(tmp_path):
    """Provide a temporary directory path."""
    return tmp_path


# ── _parse_line tests ────────────────────────────────────────────────


class TestParseLine:
    """Unit tests for the internal _parse_line helper."""

    def test_blank_line(self):
        assert _parse_line("") is None

    def test_comment_line(self):
        assert _parse_line("# this is a comment") is None

    def test_hosts_format_zeros(self):
        assert _parse_line("0.0.0.0 ads.example.com") == "ads.example.com"

    def test_hosts_format_loopback(self):
        assert _parse_line("127.0.0.1 tracker.evil.com") == "tracker.evil.com"

    def test_hosts_localhost_skipped(self):
        assert _parse_line("127.0.0.1 localhost") is None

    def test_hosts_localhost_localdomain_skipped(self):
        assert _parse_line("127.0.0.1 localhost.localdomain") is None

    def test_plain_domain(self):
        assert _parse_line("ads.example.com") == "ads.example.com"

    def test_plain_domain_with_inline_comment(self):
        assert _parse_line("ads.example.com # ad server") == "ads.example.com"

    def test_domain_case_normalised(self):
        assert _parse_line("ADS.EXAMPLE.COM") == "ads.example.com"

    def test_whitespace_stripped(self):
        assert _parse_line("  ads.example.com  ") == "ads.example.com"

    def test_invalid_line(self):
        assert _parse_line("not a valid domain or entry!") is None

    def test_hosts_with_tab(self):
        assert _parse_line("0.0.0.0\tads.example.com") == "ads.example.com"


# ── load_blocklist tests ─────────────────────────────────────────────


class TestLoadBlocklist:
    """Tests for load_blocklist()."""

    def test_load_hosts_file(self, tmp_dir):
        blist = tmp_dir / "hosts.txt"
        blist.write_text(
            "# Ad servers\n"
            "0.0.0.0 ads.example.com\n"
            "0.0.0.0 tracker.example.com\n"
            "127.0.0.1 malware.bad.org\n"
            "\n"
            "# end\n",
            encoding="utf-8",
        )
        result = load_blocklist(str(blist))
        assert result == {"ads.example.com", "tracker.example.com", "malware.bad.org"}

    def test_load_domain_list(self, tmp_dir):
        blist = tmp_dir / "domains.txt"
        blist.write_text(
            "ads.example.com\n"
            "tracker.example.com\n"
            "# comment\n"
            "\n"
            "malware.bad.org\n",
            encoding="utf-8",
        )
        result = load_blocklist(str(blist))
        assert result == {"ads.example.com", "tracker.example.com", "malware.bad.org"}

    def test_load_mixed_format(self, tmp_dir):
        blist = tmp_dir / "mixed.txt"
        blist.write_text(
            "0.0.0.0 ads.example.com\n"
            "tracker.example.com\n",
            encoding="utf-8",
        )
        result = load_blocklist(str(blist))
        assert result == {"ads.example.com", "tracker.example.com"}

    def test_load_empty_file(self, tmp_dir):
        blist = tmp_dir / "empty.txt"
        blist.write_text("", encoding="utf-8")
        result = load_blocklist(str(blist))
        assert result == set()

    def test_load_comments_only(self, tmp_dir):
        blist = tmp_dir / "comments.txt"
        blist.write_text("# just comments\n# nothing else\n", encoding="utf-8")
        result = load_blocklist(str(blist))
        assert result == set()

    def test_load_deduplicates(self, tmp_dir):
        blist = tmp_dir / "dupes.txt"
        blist.write_text(
            "ads.example.com\n"
            "ads.example.com\n"
            "0.0.0.0 ads.example.com\n",
            encoding="utf-8",
        )
        result = load_blocklist(str(blist))
        assert result == {"ads.example.com"}
        assert len(result) == 1

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_blocklist("/nonexistent/path/blocklist.txt")

    def test_load_large_blocklist(self, tmp_dir):
        blist = tmp_dir / "large.txt"
        domains = [f"domain{i}.example.com" for i in range(1000)]
        blist.write_text("\n".join(domains), encoding="utf-8")
        result = load_blocklist(str(blist))
        assert len(result) == 1000


# ── is_blocked tests ─────────────────────────────────────────────────


class TestIsBlocked:
    """Tests for is_blocked()."""

    @pytest.fixture()
    def sample_blocklists(self) -> Dict[str, Set[str]]:
        return {
            "ads": {"ads.example.com", "tracker.evil.com"},
            "malware": {"malware.bad.org", "evil.net"},
        }

    def test_exact_match(self, sample_blocklists):
        assert is_blocked("ads.example.com", sample_blocklists) is True

    def test_exact_match_different_list(self, sample_blocklists):
        assert is_blocked("malware.bad.org", sample_blocklists) is True

    def test_not_blocked(self, sample_blocklists):
        assert is_blocked("safe.example.com", sample_blocklists) is False

    def test_subdomain_blocked(self, sample_blocklists):
        """Sub-domain of a blocked domain should also be blocked."""
        assert is_blocked("cdn.ads.example.com", sample_blocklists) is True

    def test_parent_not_blocked(self, sample_blocklists):
        """Blocking ads.example.com should NOT block example.com itself."""
        assert is_blocked("example.com", sample_blocklists) is False

    def test_case_insensitive(self, sample_blocklists):
        assert is_blocked("ADS.EXAMPLE.COM", sample_blocklists) is True

    def test_trailing_dot_stripped(self, sample_blocklists):
        assert is_blocked("ads.example.com.", sample_blocklists) is True

    def test_empty_domain(self, sample_blocklists):
        assert is_blocked("", sample_blocklists) is False

    def test_empty_blocklists(self):
        assert is_blocked("ads.example.com", {}) is False

    def test_whitespace_domain(self, sample_blocklists):
        assert is_blocked("  ads.example.com  ", sample_blocklists) is True

    def test_deep_subdomain(self, sample_blocklists):
        assert is_blocked("a.b.c.evil.net", sample_blocklists) is True

    def test_partial_name_not_blocked(self, sample_blocklists):
        """evil.net blocked should NOT block notevil.net."""
        assert is_blocked("notevil.net", sample_blocklists) is False


# ── download_blocklist tests ─────────────────────────────────────────


class TestDownloadBlocklist:
    """Tests for download_blocklist() — mocked network calls."""

    def test_download_plain_text(self, tmp_dir):
        content = (
            "# comment\n"
            "0.0.0.0 ads.example.com\n"
            "tracker.evil.com\n"
        )
        mock_response = MagicMock()
        mock_response.read.return_value = content.encode("utf-8")

        dest = str(tmp_dir / "ads.txt")
        with patch("anora_core.network.blocklists.urlopen", return_value=mock_response):
            result = download_blocklist("https://example.com/list.txt", dest)

        assert result == dest
        assert os.path.isfile(dest)

        downloaded = load_blocklist(dest)
        assert "ads.example.com" in downloaded
        assert "tracker.evil.com" in downloaded

    def test_download_creates_parent_dir(self, tmp_dir):
        content = "ads.example.com\n"
        mock_response = MagicMock()
        mock_response.read.return_value = content.encode("utf-8")

        dest = str(tmp_dir / "subdir" / "list.txt")
        with patch("anora_core.network.blocklists.urlopen", return_value=mock_response):
            download_blocklist("https://example.com/list.txt", dest)

        assert os.path.isfile(dest)

    def test_download_tar_gz(self, tmp_dir):
        """Simulate downloading a tar.gz archive with domains files."""
        # Build a tar.gz in memory with a 'domains' file.
        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz") as tf:
            # Create a domains file inside the archive.
            domains_content = b"ads.example.com\ntracker.evil.com\n"
            info = tarfile.TarInfo(name="blacklists/ads/domains")
            info.size = len(domains_content)
            tf.addfile(info, io.BytesIO(domains_content))

            # A second category.
            domains2 = b"malware.bad.org\n"
            info2 = tarfile.TarInfo(name="blacklists/malware/domains")
            info2.size = len(domains2)
            tf.addfile(info2, io.BytesIO(domains2))

        tar_bytes = tar_buffer.getvalue()

        mock_response = MagicMock()
        mock_response.read.return_value = tar_bytes

        dest = str(tmp_dir / "combined.txt")
        with patch("anora_core.network.blocklists.urlopen", return_value=mock_response):
            download_blocklist(
                "ftp://ftp.ut-capitole.fr/pub/reseau/cache/squidguard_contrib/blacklists.tar.gz",
                dest,
            )

        assert os.path.isfile(dest)
        downloaded = load_blocklist(dest)
        assert "ads.example.com" in downloaded
        assert "tracker.evil.com" in downloaded
        assert "malware.bad.org" in downloaded

    def test_download_tar_gz_ignores_non_domains_files(self, tmp_dir):
        """Non-'domains' files in the archive should be ignored."""
        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz") as tf:
            domains_content = b"ads.example.com\n"
            info = tarfile.TarInfo(name="blacklists/ads/domains")
            info.size = len(domains_content)
            tf.addfile(info, io.BytesIO(domains_content))

            # A urls file (not domains) — should be ignored.
            urls_content = b"http://evil.com/path\n"
            info2 = tarfile.TarInfo(name="blacklists/ads/urls")
            info2.size = len(urls_content)
            tf.addfile(info2, io.BytesIO(urls_content))

        mock_response = MagicMock()
        mock_response.read.return_value = tar_buffer.getvalue()

        dest = str(tmp_dir / "ads_only.txt")
        with patch("anora_core.network.blocklists.urlopen", return_value=mock_response):
            download_blocklist(
                "https://example.com/blacklists.tar.gz",
                dest,
            )

        downloaded = load_blocklist(dest)
        assert "ads.example.com" in downloaded
        # The urls file content should NOT appear as a domain.
        assert len(downloaded) == 1

    def test_download_network_error(self, tmp_dir):
        from urllib.error import URLError

        dest = str(tmp_dir / "fail.txt")
        with patch(
            "anora_core.network.blocklists.urlopen",
            side_effect=URLError("connection refused"),
        ):
            with pytest.raises(URLError):
                download_blocklist("https://example.com/list.txt", dest)


# ── Integration-style tests ──────────────────────────────────────────


class TestBlocklistIntegration:
    """End-to-end tests combining load + is_blocked."""

    def test_load_and_query(self, tmp_dir):
        ads = tmp_dir / "ads.txt"
        ads.write_text(
            "ads.doubleclick.net\n"
            "pagead2.googlesyndication.com\n",
            encoding="utf-8",
        )
        malware = tmp_dir / "malware.txt"
        malware.write_text(
            "malware.bad.org\n"
            "0.0.0.0 evil-c2.example.com\n",
            encoding="utf-8",
        )

        blocklists = {
            "ads": load_blocklist(str(ads)),
            "malware": load_blocklist(str(malware)),
        }

        assert is_blocked("ads.doubleclick.net", blocklists) is True
        assert is_blocked("evil-c2.example.com", blocklists) is True
        assert is_blocked("safe.example.com", blocklists) is False
        assert is_blocked("sub.ads.doubleclick.net", blocklists) is True

    def test_multiple_lists_merged(self, tmp_dir):
        list1 = tmp_dir / "a.txt"
        list1.write_text("a.com\n", encoding="utf-8")
        list2 = tmp_dir / "b.txt"
        list2.write_text("b.com\n", encoding="utf-8")

        blocklists = {
            "a": load_blocklist(str(list1)),
            "b": load_blocklist(str(list2)),
        }

        assert is_blocked("a.com", blocklists) is True
        assert is_blocked("b.com", blocklists) is True
        assert is_blocked("c.com", blocklists) is False


# ── Regex blocklist tests ────────────────────────────────────────────


class TestIsRegexBlocklist:
    """Tests for is_regex_blocklist() file detection."""

    def test_detects_regex_marker(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text("# regex-blocklist\nkbc-\\w+\\.com\n", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is True

    def test_detects_regex_marker_case_insensitive(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text("# Regex-Blocklist\nkbc-\\w+\\.com\n", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is True

    def test_skips_blank_lines_before_marker(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text("\n\n# regex-blocklist\nkbc-\\w+\\.com\n", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is True

    def test_plain_domain_file_not_detected(self, tmp_path):
        f = tmp_path / "plain.txt"
        f.write_text("# ad servers\nads.example.com\n", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is False

    def test_hosts_file_not_detected(self, tmp_path):
        f = tmp_path / "hosts.txt"
        f.write_text("0.0.0.0 ads.example.com\n", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is False

    def test_nonexistent_file(self, tmp_path):
        assert is_regex_blocklist(str(tmp_path / "nope.txt")) is False

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.txt"
        f.write_text("", encoding="utf-8")
        assert is_regex_blocklist(str(f)) is False


class TestLoadRegexBlocklist:
    """Tests for load_regex_blocklist()."""

    def test_load_basic_patterns(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text(
            "# regex-blocklist\n"
            "kbc-\\w+\\.com\n"
            "belfius\\w+\\.xyz\n",
            encoding="utf-8",
        )
        patterns = load_regex_blocklist(str(f))
        assert len(patterns) == 2

    def test_skips_comments_and_blanks(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text(
            "# regex-blocklist\n"
            "# KBC phishing\n"
            "\n"
            "kbc-\\w+\\.com\n"
            "\n"
            "# Belfius phishing\n"
            "belfius\\w+\\.xyz\n",
            encoding="utf-8",
        )
        patterns = load_regex_blocklist(str(f))
        assert len(patterns) == 2

    def test_missing_marker_raises(self, tmp_path):
        f = tmp_path / "bad.txt"
        f.write_text("kbc-\\w+\\.com\n", encoding="utf-8")
        with pytest.raises(ValueError, match="regex-blocklist"):
            load_regex_blocklist(str(f))

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_regex_blocklist("/nonexistent/regex.txt")

    def test_invalid_regex_skipped(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text(
            "# regex-blocklist\n"
            "kbc-\\w+\\.com\n"
            "[invalid-pattern\n"
            "belfius\\w+\\.xyz\n",
            encoding="utf-8",
        )
        patterns = load_regex_blocklist(str(f))
        assert len(patterns) == 2  # invalid line skipped

    def test_empty_regex_file(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text("# regex-blocklist\n", encoding="utf-8")
        patterns = load_regex_blocklist(str(f))
        assert patterns == []

    def test_patterns_are_compiled(self, tmp_path):
        import re

        f = tmp_path / "regex.txt"
        f.write_text("# regex-blocklist\nkbc-\\w+\\.com\n", encoding="utf-8")
        patterns = load_regex_blocklist(str(f))
        assert isinstance(patterns[0], re.Pattern)

    def test_patterns_are_case_insensitive(self, tmp_path):
        f = tmp_path / "regex.txt"
        f.write_text("# regex-blocklist\nkbc-\\w+\\.com\n", encoding="utf-8")
        patterns = load_regex_blocklist(str(f))
        assert patterns[0].fullmatch("KBC-SECURE.COM") is not None


class TestIsBlockedByRegex:
    """Tests for is_blocked_by_regex()."""

    @pytest.fixture()
    def belgian_regex(self, tmp_path):
        f = tmp_path / "belgian.txt"
        f.write_text(
            "# regex-blocklist\n"
            "kbc-\\w+\\.com\n"
            "belfius\\w+\\.xyz\n"
            "belfius-\\w+\\.com\n"
            "itsme-\\w+\\.com\n"
            "bpost-\\w+\\.com\n"
            "postnl-\\w+\\.com\n",
            encoding="utf-8",
        )
        return {"belgian_phishing": load_regex_blocklist(str(f))}

    # ── Belgian bank pattern matching ──

    def test_kbc_phishing_blocked(self, belgian_regex):
        assert is_blocked_by_regex("kbc-secure.com", belgian_regex) is True

    def test_kbc_phishing_variant(self, belgian_regex):
        assert is_blocked_by_regex("kbc-login2024.com", belgian_regex) is True

    def test_belfius_xyz_blocked(self, belgian_regex):
        assert is_blocked_by_regex("belfiuslogin.xyz", belgian_regex) is True

    def test_belfius_dash_blocked(self, belgian_regex):
        assert is_blocked_by_regex("belfius-secure.com", belgian_regex) is True

    def test_itsme_phishing_blocked(self, belgian_regex):
        assert is_blocked_by_regex("itsme-verify.com", belgian_regex) is True

    def test_bpost_phishing_blocked(self, belgian_regex):
        assert is_blocked_by_regex("bpost-tracking.com", belgian_regex) is True

    def test_postnl_phishing_blocked(self, belgian_regex):
        assert is_blocked_by_regex("postnl-deliver.com", belgian_regex) is True

    def test_case_insensitive_match(self, belgian_regex):
        assert is_blocked_by_regex("KBC-SECURE.COM", belgian_regex) is True

    # ── False positive avoidance (real bank domains) ──

    def test_real_kbc_not_blocked(self, belgian_regex):
        """kbc.be (the real KBC bank domain) must NOT be blocked."""
        assert is_blocked_by_regex("kbc.be", belgian_regex) is False

    def test_real_belfius_not_blocked(self, belgian_regex):
        """belfius.be (the real Belfius domain) must NOT be blocked."""
        assert is_blocked_by_regex("belfius.be", belgian_regex) is False

    def test_real_itsme_not_blocked(self, belgian_regex):
        """itsme.be (the real itsme domain) must NOT be blocked."""
        assert is_blocked_by_regex("itsme.be", belgian_regex) is False

    def test_real_bpost_not_blocked(self, belgian_regex):
        """bpost.be (the real bpost domain) must NOT be blocked."""
        assert is_blocked_by_regex("bpost.be", belgian_regex) is False

    def test_real_postnl_not_blocked(self, belgian_regex):
        """postnl.nl (the real PostNL domain) must NOT be blocked."""
        assert is_blocked_by_regex("postnl.nl", belgian_regex) is False

    def test_real_bnp_not_blocked(self, belgian_regex):
        """bnpparibasfortis.be must NOT be blocked."""
        assert is_blocked_by_regex("bnpparibasfortis.be", belgian_regex) is False

    def test_real_ing_not_blocked(self, belgian_regex):
        """ing.be must NOT be blocked."""
        assert is_blocked_by_regex("ing.be", belgian_regex) is False

    def test_real_argenta_not_blocked(self, belgian_regex):
        """argenta.be must NOT be blocked."""
        assert is_blocked_by_regex("argenta.be", belgian_regex) is False

    # ── Edge cases ──

    def test_empty_domain(self, belgian_regex):
        assert is_blocked_by_regex("", belgian_regex) is False

    def test_empty_regex_blocklists(self):
        assert is_blocked_by_regex("kbc-secure.com", {}) is False

    def test_trailing_dot_stripped(self, belgian_regex):
        assert is_blocked_by_regex("kbc-secure.com.", belgian_regex) is True

    def test_whitespace_stripped(self, belgian_regex):
        assert is_blocked_by_regex("  kbc-secure.com  ", belgian_regex) is True

    def test_partial_match_not_blocked(self, belgian_regex):
        """Regex uses fullmatch — partial matches must not trigger."""
        assert is_blocked_by_regex("notkbc-secure.com.evil.org", belgian_regex) is False


class TestIsBlockedWithRegex:
    """Tests for is_blocked() with regex_blocklists parameter."""

    @pytest.fixture()
    def mixed_blocklists(self, tmp_path):
        regex_f = tmp_path / "regex.txt"
        regex_f.write_text(
            "# regex-blocklist\n"
            "kbc-\\w+\\.com\n"
            "belfius\\w+\\.xyz\n",
            encoding="utf-8",
        )
        return {
            "plain": {"ads": {"ads.example.com", "tracker.evil.com"}},
            "regex": {"belgian_phishing": load_regex_blocklist(str(regex_f))},
        }

    def test_plain_blocklist_still_works(self, mixed_blocklists):
        assert is_blocked(
            "ads.example.com",
            mixed_blocklists["plain"],
            regex_blocklists=mixed_blocklists["regex"],
        ) is True

    def test_regex_blocklist_works(self, mixed_blocklists):
        assert is_blocked(
            "kbc-secure.com",
            mixed_blocklists["plain"],
            regex_blocklists=mixed_blocklists["regex"],
        ) is True

    def test_neither_blocked(self, mixed_blocklists):
        assert is_blocked(
            "safe.example.com",
            mixed_blocklists["plain"],
            regex_blocklists=mixed_blocklists["regex"],
        ) is False

    def test_regex_none_fallback(self):
        """is_blocked() works when regex_blocklists is None (backward compat)."""
        blocklists = {"ads": {"ads.example.com"}}
        assert is_blocked("ads.example.com", blocklists) is True
        assert is_blocked("safe.example.com", blocklists) is False


class TestBelgianPhishingFile:
    """Integration test loading the actual belgian_phishing.txt data file."""

    @pytest.fixture()
    def belgian_patterns(self):
        fpath = os.path.join(
            os.path.dirname(__file__),
            "..",
            "data",
            "runtime",
            "blocklists",
            "belgian_phishing.txt",
        )
        fpath = os.path.normpath(fpath)
        if not os.path.isfile(fpath):
            pytest.skip("belgian_phishing.txt not found")
        assert is_regex_blocklist(fpath)
        return {"belgian_phishing": load_regex_blocklist(fpath)}

    def test_file_loads_without_error(self, belgian_patterns):
        assert len(belgian_patterns["belgian_phishing"]) > 0

    def test_kbc_phishing_caught(self, belgian_patterns):
        assert is_blocked_by_regex("kbc-secure.com", belgian_patterns) is True
        assert is_blocked_by_regex("kbc-login.com", belgian_patterns) is True

    def test_belfius_phishing_caught(self, belgian_patterns):
        assert is_blocked_by_regex("belfiuslogin.xyz", belgian_patterns) is True
        assert is_blocked_by_regex("belfius-secure.com", belgian_patterns) is True

    def test_itsme_phishing_caught(self, belgian_patterns):
        assert is_blocked_by_regex("itsme-verify.com", belgian_patterns) is True
        assert is_blocked_by_regex("itsme-login.com", belgian_patterns) is True

    def test_bpost_phishing_caught(self, belgian_patterns):
        assert is_blocked_by_regex("bpost-tracking.com", belgian_patterns) is True

    def test_government_phishing_caught(self, belgian_patterns):
        assert is_blocked_by_regex("fod-finance.com", belgian_patterns) is True
        assert is_blocked_by_regex("minfin-login.com", belgian_patterns) is True

    def test_real_kbc_safe(self, belgian_patterns):
        assert is_blocked_by_regex("kbc.be", belgian_patterns) is False

    def test_real_belfius_safe(self, belgian_patterns):
        assert is_blocked_by_regex("belfius.be", belgian_patterns) is False

    def test_real_bnp_safe(self, belgian_patterns):
        assert is_blocked_by_regex("bnpparibasfortis.be", belgian_patterns) is False

    def test_real_ing_safe(self, belgian_patterns):
        assert is_blocked_by_regex("ing.be", belgian_patterns) is False

    def test_real_bpost_safe(self, belgian_patterns):
        assert is_blocked_by_regex("bpost.be", belgian_patterns) is False

    def test_real_itsme_safe(self, belgian_patterns):
        assert is_blocked_by_regex("itsme.be", belgian_patterns) is False

    def test_real_government_safe(self, belgian_patterns):
        assert is_blocked_by_regex("minfin.fgov.be", belgian_patterns) is False

    def test_unrelated_domain_safe(self, belgian_patterns):
        assert is_blocked_by_regex("google.com", belgian_patterns) is False
        assert is_blocked_by_regex("example.com", belgian_patterns) is False
