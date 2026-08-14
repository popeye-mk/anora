#!/usr/bin/env python3
"""Download the IEEE OUI database and convert to Anora's JSON format.

Usage:
    python scripts/update_oui_database.py [--output PATH]

Downloads the official IEEE MA-L (OUI) CSV and converts it to the
``data/runtime/oui_prefixes.json`` format used by device_inventory.

Source: https://standards-oui.ieee.org/oui/oui.csv
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

_IEEE_OUI_URL = "https://standards-oui.ieee.org/oui/oui.txt"

_DEFAULT_OUTPUT = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        "data",
        "runtime",
        "oui_prefixes.json",
    )
)


def download_oui_txt(url: str = _IEEE_OUI_URL) -> str:
    """Download the IEEE OUI text file and return its content."""
    try:
        import requests
    except ImportError:
        logger.error("'requests' library is required.  pip install requests")
        sys.exit(1)

    logger.info("Downloading IEEE OUI database from %s …", url)
    resp = requests.get(
        url,
        timeout=60,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    resp.raise_for_status()
    logger.info("Downloaded %d bytes.", len(resp.content))
    return resp.text


def parse_oui_txt(text: str) -> dict[str, str]:
    """Parse IEEE OUI txt into {\"AA:BB:CC\": \"Vendor Name\"} dict.

    The txt file has lines like::

        28-6F-B9   (hex)		Nokia Shanghai Bell Co., Ltd.
    """
    import re

    oui_map: dict[str, str] = {}

    for line in text.splitlines():
        if "(hex)" not in line:
            continue
        m = re.match(
            r"([0-9A-Fa-f]{2}-[0-9A-Fa-f]{2}-[0-9A-Fa-f]{2})"
            r"\s+\(hex\)\s+(.*)",
            line.strip(),
        )
        if m:
            prefix = m.group(1).upper().replace("-", ":")
            vendor = m.group(2).strip()
            if vendor:
                oui_map[prefix] = vendor

    return oui_map


def save_oui_json(oui_map: dict[str, str], output_path: str) -> None:
    """Save the OUI map to JSON with atomic write."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    tmp = output_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(oui_map, fh, indent=2, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, output_path)
    logger.info(
        "Saved %d OUI entries to %s",
        len(oui_map),
        output_path,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download IEEE OUI database and convert to JSON."
    )
    parser.add_argument(
        "--output",
        default=_DEFAULT_OUTPUT,
        help="Output path for oui_prefixes.json",
    )
    parser.add_argument(
        "--url",
        default=_IEEE_OUI_URL,
        help="URL to download the OUI CSV from",
    )
    args = parser.parse_args()

    csv_text = download_oui_txt(args.url)
    oui_map = parse_oui_txt(csv_text)

    if not oui_map:
        logger.error("No OUI entries parsed. Aborting.")
        sys.exit(1)

    save_oui_json(oui_map, args.output)
    logger.info("Done. %d vendors in database.", len(oui_map))


if __name__ == "__main__":
    main()
