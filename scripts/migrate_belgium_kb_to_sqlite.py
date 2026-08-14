"""
One-time migration: populate knowledge_base.db with Belgium KB localized
content, keyword map, and official links from the current in-memory data.

Usage:
    python scripts/migrate_belgium_kb_to_sqlite.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DB_PATH = _PROJECT_ROOT / "data" / "knowledge_base.db"


def _create_belgium_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS belgium_kb_content (
            topic    TEXT NOT NULL,
            language TEXT NOT NULL,
            content  TEXT NOT NULL,
            PRIMARY KEY (topic, language)
        );

        CREATE TABLE IF NOT EXISTS belgium_kb_keywords (
            topic   TEXT NOT NULL,
            keyword TEXT NOT NULL,
            PRIMARY KEY (topic, keyword)
        );

        CREATE TABLE IF NOT EXISTS belgium_official_links (
            key   TEXT PRIMARY KEY,
            url   TEXT NOT NULL,
            label TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS belgium_official_link_keywords (
            link_key TEXT NOT NULL,
            keyword  TEXT NOT NULL,
            PRIMARY KEY (link_key, keyword),
            FOREIGN KEY (link_key) REFERENCES belgium_official_links(key) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_bkc_topic ON belgium_kb_content(topic);
        CREATE INDEX IF NOT EXISTS idx_bkk_keyword ON belgium_kb_keywords(keyword);
    """)
    conn.commit()


def migrate(db_path: Path = DB_PATH) -> None:
    # Import current in-memory data
    from anora_core.knowledge.belgium_kb import (
        BELGIUM_KB_LOCALIZED,
        BELGIUM_OFFICIAL_LINKS,
        _belgium_keyword_map,
    )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")

    _create_belgium_tables(conn)

    # --- Localized content ---
    existing = conn.execute("SELECT COUNT(*) FROM belgium_kb_content").fetchone()[0]
    if existing:
        print(f"belgium_kb_content already has {existing} rows — clearing for fresh seed.")
        conn.execute("DELETE FROM belgium_kb_content")

    rows = []
    for topic, langs in BELGIUM_KB_LOCALIZED.items():
        for lang, text in langs.items():
            rows.append((topic, lang, text))
    conn.executemany(
        "INSERT INTO belgium_kb_content (topic, language, content) VALUES (?, ?, ?)",
        rows,
    )
    print(f"Inserted {len(rows)} localized content rows ({len(BELGIUM_KB_LOCALIZED)} topics × 3 languages).")

    # --- Keyword map ---
    conn.execute("DELETE FROM belgium_kb_keywords")
    kw_rows = []
    for topic, keywords in _belgium_keyword_map.items():
        for kw in keywords:
            kw_rows.append((topic, kw))
    conn.executemany(
        "INSERT INTO belgium_kb_keywords (topic, keyword) VALUES (?, ?)",
        kw_rows,
    )
    print(f"Inserted {len(kw_rows)} keyword-map rows ({len(_belgium_keyword_map)} topics).")

    # --- Official links ---
    conn.execute("DELETE FROM belgium_official_link_keywords")
    conn.execute("DELETE FROM belgium_official_links")
    link_kw_rows = []
    for key, info in BELGIUM_OFFICIAL_LINKS.items():
        conn.execute(
            "INSERT INTO belgium_official_links (key, url, label) VALUES (?, ?, ?)",
            (key, info["url"], info["label"]),
        )
        for kw in info.get("keywords", []):
            link_kw_rows.append((key, kw))
    conn.executemany(
        "INSERT INTO belgium_official_link_keywords (link_key, keyword) VALUES (?, ?)",
        link_kw_rows,
    )
    print(f"Inserted {len(BELGIUM_OFFICIAL_LINKS)} official links with {len(link_kw_rows)} keywords.")

    conn.commit()
    conn.close()
    print(f"Migration complete → {db_path}")


if __name__ == "__main__":
    migrate()
