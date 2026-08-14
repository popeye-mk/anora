"""Blocklist management — load, download, parse and query domain blocklists.

Supports three common formats:

* **Hosts file** — lines like ``0.0.0.0 ads.example.com`` or
  ``127.0.0.1 ads.example.com``.
* **Domain list** — one domain per line (plain text).
* **Regex blocklist** — one regex pattern per line.  The file *must*
  start with a ``# regex-blocklist`` marker on the first non-empty line.

Comment lines (starting with ``#``) and blank lines are skipped in all
formats.
"""

from __future__ import annotations

import logging
import os
import re
import tarfile
import tempfile
from typing import Dict, List, Pattern, Set
from urllib.request import urlopen
from urllib.error import URLError

logger = logging.getLogger(__name__)

# Matches a hosts-file entry: an IP followed by whitespace and a domain.
_HOSTS_RE = re.compile(
    r"^\s*(?:0\.0\.0\.0|127\.0\.0\.1)\s+([A-Za-z0-9._-]+)"
)

# Very permissive domain pattern (at least one dot).
_DOMAIN_RE = re.compile(
    r"^([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+)$"
)


# ── Loading ──────────────────────────────────────────────────────────


def _parse_line(line: str) -> str | None:
    """Extract a domain from a single line (hosts-file or plain domain).

    Returns the lower-cased domain, or *None* if the line is not valid.
    """
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None

    # Try hosts-file format first.
    m = _HOSTS_RE.match(stripped)
    if m:
        domain = m.group(1).lower()
        # Skip loopback entries that map to themselves.
        if domain in ("localhost", "localhost.localdomain"):
            return None
        return domain

    # Fall back to plain domain-per-line format.
    # Strip inline comments.
    stripped = stripped.split("#", 1)[0].strip()
    m = _DOMAIN_RE.match(stripped)
    if m:
        return m.group(1).lower()

    return None


def load_blocklist(filepath: str) -> Set[str]:
    """Load a blocklist file and return a set of blocked domains.

    The file may be in *hosts-file* format or *domain-per-line* format.
    Blank lines and comment lines (starting with ``#``) are ignored.

    Args:
        filepath: Path to the blocklist text file.

    Returns:
        A set of lower-cased domain strings.

    Raises:
        FileNotFoundError: If *filepath* does not exist.
    """
    domains: Set[str] = set()
    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            domain = _parse_line(line)
            if domain:
                domains.add(domain)
    logger.info("Loaded %d domains from %s", len(domains), filepath)
    return domains


# ── Regex blocklists ─────────────────────────────────────────────────

_REGEX_MARKER = "# regex-blocklist"


def is_regex_blocklist(filepath: str) -> bool:
    """Return ``True`` if *filepath* is a regex-format blocklist.

    Detection is based on the first non-empty line being the marker
    ``# regex-blocklist``.
    """
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                return stripped.lower() == _REGEX_MARKER
    except (OSError, IOError):
        pass
    return False


def load_regex_blocklist(filepath: str) -> List[Pattern[str]]:
    """Load a regex blocklist file and return compiled patterns.

    Each non-comment, non-blank line is compiled as a case-insensitive
    regex.  The file **must** start with a ``# regex-blocklist`` marker
    (which is consumed and not returned as a pattern).

    Args:
        filepath: Path to the regex blocklist text file.

    Returns:
        A list of compiled :class:`re.Pattern` objects.

    Raises:
        FileNotFoundError: If *filepath* does not exist.
        ValueError: If the file does not start with the regex-blocklist
            marker.
    """
    patterns: List[Pattern[str]] = []
    marker_seen = False
    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            stripped = line.strip()
            if not stripped:
                continue
            # First non-empty line must be the marker.
            if not marker_seen:
                if stripped.lower() == _REGEX_MARKER:
                    marker_seen = True
                    continue
                raise ValueError(
                    f"{filepath}: first non-empty line must be "
                    f"'{_REGEX_MARKER}', got {stripped!r}"
                )
            if stripped.startswith("#"):
                continue
            try:
                patterns.append(re.compile(stripped, re.IGNORECASE))
            except re.error as exc:
                logger.warning(
                    "Skipping invalid regex on %s:%d: %s — %s",
                    filepath,
                    lineno,
                    stripped,
                    exc,
                )
    logger.info("Loaded %d regex patterns from %s", len(patterns), filepath)
    return patterns


def is_blocked_by_regex(
    domain: str,
    regex_blocklists: Dict[str, List[Pattern[str]]],
) -> bool:
    """Check whether *domain* matches any pattern in *regex_blocklists*.

    Each pattern is tested with :func:`re.fullmatch` so the pattern
    must match the **entire** domain string.

    Args:
        domain: The domain name to check.
        regex_blocklists: Mapping of *list-name → list-of-patterns*.

    Returns:
        ``True`` if any pattern matches the domain.
    """
    domain = domain.lower().strip().rstrip(".")
    if not domain:
        return False
    for patterns in regex_blocklists.values():
        for pat in patterns:
            if pat.fullmatch(domain):
                return True
    return False


# ── Downloading ──────────────────────────────────────────────────────


def download_blocklist(url: str, dest: str, *, timeout: int = 60) -> str:
    """Download a blocklist from *url* and save the parsed result to *dest*.

    If the URL points to a ``.tar.gz`` archive (e.g. the UT-Capitole /
    Toulouse blocklist collection), the archive is extracted to a
    temporary directory and all ``domains`` files found inside are
    merged into a single plain domain list written to *dest*.

    For plain text URLs the content is downloaded and parsed in place;
    the resulting clean domain list is written to *dest*.

    Args:
        url: HTTP, HTTPS, or FTP URL of the blocklist.
        dest: Local file path where the resulting domain list will be
            saved.
        timeout: Download timeout in seconds (default 60).

    Returns:
        The *dest* path (for convenience).

    Raises:
        URLError: On network / download errors.
        OSError: If writing *dest* fails.
    """
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)

    is_tar = url.endswith(".tar.gz") or url.endswith(".tgz")

    try:
        response = urlopen(url, timeout=timeout)  # noqa: S310 — user-provided URL
        data = response.read()
    except URLError:
        logger.error("Failed to download blocklist from %s", url)
        raise

    if is_tar:
        domains = _extract_tar_domains(data)
    else:
        text = data.decode("utf-8", errors="replace")
        domains = set()
        for line in text.splitlines():
            d = _parse_line(line)
            if d:
                domains.add(d)

    # Write clean domain-per-line output.
    with open(dest, "w", encoding="utf-8") as fh:
        for d in sorted(domains):
            fh.write(d + "\n")

    logger.info(
        "Downloaded blocklist from %s → %d domains → %s",
        url,
        len(domains),
        dest,
    )
    return dest


def _extract_tar_domains(data: bytes) -> Set[str]:
    """Extract domains from a tar.gz blocklist archive.

    Looks for files named ``domains`` inside the archive (the convention
    used by UT-Capitole / SquidGuard blocklist collections).
    """
    domains: Set[str] = set()
    with tempfile.TemporaryDirectory() as tmpdir:
        tar_path = os.path.join(tmpdir, "archive.tar.gz")
        with open(tar_path, "wb") as fh:
            fh.write(data)

        with tarfile.open(tar_path, "r:gz") as tf:
            # Security: only extract regular files with safe names.
            safe_members = [
                m
                for m in tf.getmembers()
                if m.isfile()
                and not m.name.startswith(("/", ".."))
                and ".." not in m.name
            ]
            tf.extractall(tmpdir, members=safe_members, filter="data")

            for member in safe_members:
                if os.path.basename(member.name) == "domains":
                    fpath = os.path.join(tmpdir, member.name)
                    with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                        for line in f:
                            d = _parse_line(line)
                            if d:
                                domains.add(d)
    return domains


# ── Querying ─────────────────────────────────────────────────────────


def is_blocked(
    domain: str,
    blocklists: Dict[str, Set[str]],
    regex_blocklists: Dict[str, List[Pattern[str]]] | None = None,
) -> bool:
    """Check whether *domain* appears in any of the loaded *blocklists*.

    Sub-domain matching is included: if ``ads.example.com`` is queried
    and ``example.com`` is in a blocklist, the domain is considered
    blocked.

    If *regex_blocklists* is provided, the domain is also checked
    against all compiled regex patterns (full-match).

    Args:
        domain: The domain name to check (e.g. ``"ads.example.com"``).
        blocklists: Mapping of *list-name → set-of-domains* as returned
            by :func:`load_blocklist`.
        regex_blocklists: Optional mapping of *list-name →
            list-of-patterns* as returned by :func:`load_regex_blocklist`.

    Returns:
        ``True`` if the domain (or any of its parent domains) is
        blocked.
    """
    domain = domain.lower().strip().rstrip(".")
    if not domain:
        return False

    all_blocked: Set[str] = set()
    for bl in blocklists.values():
        all_blocked.update(bl)

    # Check the exact domain and all parent domains.
    parts = domain.split(".")
    for i in range(len(parts)):
        candidate = ".".join(parts[i:])
        if candidate in all_blocked:
            return True

    # Check regex patterns if provided.
    if regex_blocklists and is_blocked_by_regex(domain, regex_blocklists):
        return True

    return False
