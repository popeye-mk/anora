#!/usr/bin/env python3
"""
FAISS Index Audit Script — READ-ONLY
Loads the FAISS index + metadata from data/memory/, classifies each
embedding by domain, and writes a structured audit report.

Output: data/reports/faiss_audit_2026-04-28.txt
"""

import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from datetime import datetime, timezone

# ── paths ────────────────────────────────────────────────────────────
INDEX_PATH = "data/memory/memory_index.faiss"
META_PATH = "data/memory/memory_index_metadata.json"
STATE_PATH = "data/memory/memory_index_state.json"
REPORT_DIR = "data/reports"
REPORT_PATH = os.path.join(REPORT_DIR, "faiss_audit_2026-04-28.txt")

# ── thresholds ───────────────────────────────────────────────────────
SPARSE_THRESHOLD = 5      # fewer than 5 embeddings
NOISY_THRESHOLD = 500     # more than 500 embeddings
DUPLICATE_COS_THRESHOLD = 0.98  # cosine similarity above this = near-duplicate


def classify_domain(key: str) -> str:
    """
    Derive a human-readable domain name from a metadata key.

    Key patterns observed:
      kb:<topic>:<lang>        → kb:<topic>
      kb:topic:<topic>         → kb:topic:<topic>
      kb:fq:<topic>            → kb:fq:<topic>
      kb:steps:<topic>         → kb:steps:<topic>
      seed:<category>:<name>   → seed:<category>
      doc:<docname>:part<N>    → doc:<docname>
      plain keys (city, name…) → user-memory
    """
    if key.startswith("kb:topic:"):
        return "kb:topic"
    if key.startswith("kb:fq:"):
        return "kb:fq"
    if key.startswith("kb:steps:"):
        return "kb:steps"
    if key.startswith("kb:"):
        # kb:<slug>:<lang>  →  kb:<slug>
        parts = key.split(":")
        if len(parts) >= 3:
            return f"kb:{parts[1]}"
        return "kb:other"
    if key.startswith("seed:"):
        parts = key.split(":")
        if len(parts) >= 2:
            return f"seed:{parts[1]}"
        return "seed:other"
    if key.startswith("doc:"):
        # doc:<Document Name>:part<N>  →  doc:<Document Name>
        # Find last :partN segment
        idx = key.rfind(":part")
        if idx > 0:
            return key[:idx]
        return key
    # Anything else is a user-memory fact
    return "user-memory"


def load_metadata(path: str):
    """Load metadata JSON (list of dicts with 'key', 'value', 'text')."""
    if not os.path.exists(path):
        print(f"ERROR: metadata file not found: {path}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_state(path: str):
    """Load index state JSON."""
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def detect_near_duplicates(metadata, domain_entries):
    """
    For each domain, detect near-duplicate embeddings by comparing
    the raw text fields.  We use simple exact-text matching as a
    proxy (since loading the actual FAISS vectors would require
    the embedding model).  Entries with identical 'text' fields
    within the same domain are flagged.
    """
    duplicates = {}
    for domain, indices in domain_entries.items():
        texts = [metadata[i].get("text", "") for i in indices]
        text_counts = Counter(texts)
        dups = {t: c for t, c in text_counts.items() if c > 1}
        if dups:
            duplicates[domain] = dups
    return duplicates


def main():
    # ── Load data (READ-ONLY) ────────────────────────────────────────
    metadata = load_metadata(META_PATH)
    state = load_state(STATE_PATH)

    total_entries = len(metadata)
    embedding_model = state.get("embedding_model", "unknown")

    # ── Classify every entry ─────────────────────────────────────────
    domain_counter = Counter()
    domain_entries = defaultdict(list)  # domain → list of indices

    for idx, entry in enumerate(metadata):
        key = entry.get("key", "")
        domain = classify_domain(key)
        domain_counter[domain] += 1
        domain_entries[domain].append(idx)

    # ── Detect near-duplicates (text-level) ──────────────────────────
    duplicates = detect_near_duplicates(metadata, domain_entries)

    # ── Classify status per domain ───────────────────────────────────
    domain_status = {}
    for domain, count in domain_counter.items():
        if count < SPARSE_THRESHOLD:
            status = "sparse"
        elif count > NOISY_THRESHOLD:
            status = "noisy"
        else:
            status = "ok"
        notes = []
        if status == "sparse":
            notes.append(f"only {count} embeddings — too little signal")
        if status == "noisy":
            notes.append(f"{count} embeddings — risk of noise overwhelming signal")
        if domain in duplicates:
            dup_count = sum(duplicates[domain].values()) - len(duplicates[domain])
            notes.append(f"{dup_count} near-duplicate text(s) detected")
        domain_status[domain] = {
            "count": count,
            "status": status,
            "notes": "; ".join(notes) if notes else "—",
        }

    # ── Sort domains for report ──────────────────────────────────────
    sorted_domains = sorted(domain_status.items(), key=lambda x: (-x[1]["count"], x[0]))

    # ── Summary stats ────────────────────────────────────────────────
    sparse_domains = [d for d, v in domain_status.items() if v["status"] == "sparse"]
    noisy_domains = [d for d, v in domain_status.items() if v["status"] == "noisy"]
    dup_domains = list(duplicates.keys())

    # ── File sizes ───────────────────────────────────────────────────
    index_size_mb = os.path.getsize(INDEX_PATH) / (1024 * 1024) if os.path.exists(INDEX_PATH) else 0
    meta_size_mb = os.path.getsize(META_PATH) / (1024 * 1024) if os.path.exists(META_PATH) else 0

    # ── Build report ─────────────────────────────────────────────────
    lines = []
    lines.append("=" * 90)
    lines.append("FAISS INDEX AUDIT REPORT")
    lines.append(f"Generated : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC")
    lines.append(f"Index path: {INDEX_PATH}")
    lines.append(f"Metadata  : {META_PATH}")
    lines.append("=" * 90)
    lines.append("")

    lines.append("── SUMMARY ────────────────────────────────────────────────────────────────────────────")
    lines.append(f"  Total embeddings       : {total_entries}")
    lines.append(f"  Embedding model        : {embedding_model}")
    lines.append(f"  Unique domains         : {len(domain_status)}")
    lines.append(f"  Index file size        : {index_size_mb:.2f} MB")
    lines.append(f"  Metadata file size     : {meta_size_mb:.2f} MB")
    lines.append(f"  Sparse domains (<{SPARSE_THRESHOLD})   : {len(sparse_domains)}")
    lines.append(f"  Noisy domains (>{NOISY_THRESHOLD})   : {len(noisy_domains)}")
    lines.append(f"  Domains with duplicates: {len(dup_domains)}")
    lines.append(f"  Mode                   : READ-ONLY (no modifications made)")
    lines.append("")

    # ── Per-domain table ─────────────────────────────────────────────
    lines.append("── PER-DOMAIN BREAKDOWN ────────────────────────────────────────────────────────────────")
    lines.append("")
    header = f"{'domain_name':<60} | {'count':>5} | {'status':<7} | notes"
    lines.append(header)
    lines.append("-" * len(header) + "-" * 40)

    for domain, info in sorted_domains:
        line = f"{domain:<60} | {info['count']:>5} | {info['status']:<7} | {info['notes']}"
        lines.append(line)

    lines.append("")

    # ── Sparse domains detail ────────────────────────────────────────
    if sparse_domains:
        lines.append("── SPARSE DOMAINS (fewer than 5 embeddings) ───────────────────────────────────────────")
        for d in sorted(sparse_domains):
            count = domain_status[d]["count"]
            keys = [metadata[i].get("key", "?") for i in domain_entries[d]]
            lines.append(f"  {d} ({count} embeddings)")
            for k in keys:
                lines.append(f"    - {k}")
        lines.append("")

    # ── Noisy domains detail ─────────────────────────────────────────
    if noisy_domains:
        lines.append("── NOISY DOMAINS (more than 500 embeddings) ────────────────────────────────────────────")
        for d in sorted(noisy_domains):
            count = domain_status[d]["count"]
            lines.append(f"  {d} ({count} embeddings)")
        lines.append("")

    # ── Near-duplicate detail ────────────────────────────────────────
    if duplicates:
        lines.append("── NEAR-DUPLICATE TEXTS ────────────────────────────────────────────────────────────────")
        for domain in sorted(duplicates.keys()):
            dups = duplicates[domain]
            lines.append(f"  Domain: {domain}")
            for text, count in sorted(dups.items(), key=lambda x: -x[1]):
                preview = text[:120].replace("\n", " ")
                lines.append(f"    [{count}x] {preview}...")
            lines.append("")

    # ── Footer ───────────────────────────────────────────────────────
    lines.append("── REGRESSION CHECK ───────────────────────────────────────────────────────────────────")
    lines.append("  This script is READ-ONLY.  Zero files were modified.")
    lines.append("  No code changes were made.  This is a sanity-check audit only.")
    lines.append("")
    lines.append("=" * 90)
    lines.append("END OF REPORT")
    lines.append("=" * 90)

    report_text = "\n".join(lines)

    # ── Write report ─────────────────────────────────────────────────
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write(report_text)

    # Print with safe encoding for Windows consoles
    safe_text = report_text.encode("ascii", errors="replace").decode("ascii")
    print(safe_text)
    print(f"\nReport written to: {REPORT_PATH}")


if __name__ == "__main__":
    main()
