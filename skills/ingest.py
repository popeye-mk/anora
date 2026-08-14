"""Download knowledge ingestion skill: ingest."""


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_ingest_downloads(args, speaker):
    from anora_core.memory.ingest import scan_and_ingest, list_ingested
    from anora_core.knowledge.web import CommandResult

    rt = _rt()
    command = (args or "").strip().lower()
    folder = str(rt.CFG.get("download_ingest_folder", "downloads"))

    if command in ("status", "list"):
        entries = list_ingested(str(rt.CFG.get("download_tracker_file", "data/runtime/download_ingested.json")))
        if not entries:
            return CommandResult(True, "No documents ingested yet.")
        lines = [
            f"{e['filename']} ({e.get('chunks', '?')} chunks, {e.get('ingested_at', '?')})"
            for e in entries[-10:]
        ]
        return CommandResult(True, f"Ingested {len(entries)} documents (last 10):\n" + "\n".join(lines))

    result = scan_and_ingest(folder, rt.CFG, audit_cb=rt.audit)
    if result["ingested"] == 0 and result["scanned"] == 0:
        return CommandResult(False, f"No supported files found in {folder}.")
    if result["ingested"] == 0:
        return CommandResult(True, f"Scanned {result['scanned']} files — all already ingested.")
    return CommandResult(
        True,
        f"Ingested {result['ingested']} new documents "
        f"({result['scanned']} scanned, {result['skipped']} skipped). "
        f"Knowledge is now searchable.",
    )


SKILLS = [
    {
        "name": "ingest",
        "fn": skill_ingest_downloads,
        "aliases": [
            "scan downloads", "ingest downloads", "learn downloads",
            "scan download folder", "check downloads", "import downloads",
            "download knowledge", "ingest files",
        ],
    },
]
