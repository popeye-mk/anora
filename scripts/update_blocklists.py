#!/usr/bin/env python3
"""Download and update DNS blocklists from community sources.

Manual-run script — invoke from the project root:

    python scripts/update_blocklists.py

Sources:
    * UT-Capitole / SquidGuard — large community-maintained collection.
      Archive contains categorised ``domains`` files (ads, malware,
      phishing, etc.).  Only the *ads* category is extracted by default;
      pass ``--all`` to extract every available category.

The script reuses :func:`anora_core.network.blocklists.download_blocklist`
which already knows how to parse the UT-Capitole tar.gz format.
"""

from __future__ import annotations

import argparse
import io
import logging
import os
import sys
import tarfile
import tempfile
from urllib.error import URLError
from urllib.request import urlopen

# ── Make sure the project root is on sys.path ────────────────────────
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_SCRIPT_DIR)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from anora_core.network.blocklists import _parse_line  # noqa: E402

logger = logging.getLogger(__name__)

# ── Configuration ────────────────────────────────────────────────────

BLOCKLIST_DIR = os.path.join(_PROJECT_ROOT, "data", "runtime", "blocklists")

UT_CAPITOLE_URL = (
    "https://dsi.ut-capitole.fr/blacklists/download/blacklists.tar.gz"
)

# Map archive category folders → local file names.
# Each key is a substring matched against the path inside the archive.
CATEGORY_MAP = {
    "publicite": "ads.txt",
    "ads": "ads.txt",
    "malware": "malware.txt",
    "phishing": "phishing.txt",
    "tracker": "trackers.txt",
    "cryptojacking": "crypto_scam.txt",
    "adult": "adult.txt",
}

# Default categories to extract (conservative — just ads).
DEFAULT_CATEGORIES = ["ads"]


# ── Helpers ──────────────────────────────────────────────────────────


def _download_archive(url: str, *, timeout: int = 120) -> bytes:
    """Download *url* and return the raw bytes."""
    logger.info("Downloading %s …", url)
    try:
        resp = urlopen(url, timeout=timeout)  # noqa: S310
        data = resp.read()
    except URLError as exc:
        logger.error("Download failed: %s", exc)
        raise
    logger.info("Downloaded %d bytes.", len(data))
    return data


def _extract_categories(
    data: bytes,
    categories: list[str],
    dest_dir: str,
) -> dict[str, int]:
    """Extract *categories* from a UT-Capitole tar.gz archive.

    Returns a mapping of ``{local_filename: domain_count}``.
    """
    os.makedirs(dest_dir, exist_ok=True)
    results: dict[str, int] = {}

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
                if os.path.basename(member.name) != "domains":
                    continue

                # Determine category from path (e.g. "blacklists/ads/domains").
                parts = member.name.replace("\\", "/").split("/")
                if len(parts) < 2:
                    continue
                archive_category = parts[-2].lower()

                # Match against requested categories.
                local_name = _match_category(archive_category, categories)
                if local_name is None:
                    continue

                # Parse domains from this file.
                fpath = os.path.join(tmpdir, member.name)
                domains: set[str] = set()
                with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        d = _parse_line(line)
                        if d:
                            domains.add(d)

                # Merge with any existing domains for this local file.
                dest = os.path.join(dest_dir, local_name)
                existing = _load_existing(dest)
                merged = existing | domains

                with open(dest, "w", encoding="utf-8") as fh:
                    for d in sorted(merged):
                        fh.write(d + "\n")

                results[local_name] = len(merged)
                logger.info(
                    "  %s → %s (%d domains)", archive_category, local_name, len(merged)
                )

    return results


def _match_category(archive_cat: str, requested: list[str]) -> str | None:
    """Return the local filename if *archive_cat* matches a requested category."""
    for req in requested:
        req_lower = req.lower()
        # Direct match against CATEGORY_MAP keys.
        for key, filename in CATEGORY_MAP.items():
            if req_lower in (key, filename.replace(".txt", "")):
                if archive_cat == key:
                    return filename
    return None


def _load_existing(filepath: str) -> set[str]:
    """Load existing domains from *filepath*, or empty set if missing."""
    if not os.path.isfile(filepath):
        return set()
    domains: set[str] = set()
    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            d = _parse_line(line)
            if d:
                domains.add(d)
    return domains


# ── CLI ──────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Download and update Anora DNS blocklists.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Extract ALL available categories (ads, malware, phishing, "
        "trackers, crypto_scam, adult). Default: ads only.",
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=list({v.replace(".txt", "") for v in CATEGORY_MAP.values()}),
        help="Specific categories to extract (e.g. ads malware phishing).",
    )
    parser.add_argument(
        "--url",
        default=UT_CAPITOLE_URL,
        help="Override the blocklist archive URL.",
    )
    parser.add_argument(
        "--dest",
        default=BLOCKLIST_DIR,
        help="Destination directory for blocklist files.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="Download timeout in seconds (default 120).",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    if args.all:
        categories = list({v.replace(".txt", "") for v in CATEGORY_MAP.values()})
    elif args.categories:
        categories = args.categories
    else:
        categories = DEFAULT_CATEGORIES

    logger.info("Categories to extract: %s", ", ".join(categories))
    logger.info("Destination: %s", args.dest)

    data = _download_archive(args.url, timeout=args.timeout)
    results = _extract_categories(data, categories, args.dest)

    if results:
        total = sum(results.values())
        logger.info(
            "Done — %d file(s) updated, %d total domains.",
            len(results),
            total,
        )
        for fname, count in sorted(results.items()):
            print(f"  {fname}: {count:,} domains")
    else:
        logger.warning("No matching categories found in the archive.")


if __name__ == "__main__":
    main()
